"""A DSL project publishes the same Web build its players actually verified."""
import asyncio
import io
import json
import zipfile
from urllib.parse import urljoin

import httpx
import pytest

from conftest import FakeModel, call, creator_client, reply, role_of, tool_results
from ruojing.dsl_benchmark import CASES, evaluate, reference_dsl, scenarios
from ruojing.engines.base import BuildResult
from ruojing.engines.dsl import DslEngine
from ruojing.web_artifact import DSL_WEB
from test_verification import contract, qa_model


def open_existing(http, folder, case):
    folder.mkdir()
    (folder / "level.rj").write_text(reference_dsl(case), encoding="utf-8")
    response = http.post("/api/projects/open", json=dict(name="Coins", engine="dsl", dimension="2d", directory=str(folder)))
    assert response.status_code == 200, response.text
    return response.json()["id"]


def prepare(http, pid):
    response = http.post(f"/api/projects/{pid}/build", json={"action": "validate"})
    assert response.status_code == 200 and response.json()["ok"], response.text
    info = http.get(f"/api/projects/{pid}/publication").json()
    assert info["issues"] == [] and not info["trial"]
    return info["current_revision"]


def verification(http, pid, revision, request_id):
    return http.post(f"/api/projects/{pid}/verifications", json=dict(
        expected_revision=revision, request_id=request_id, acceptance=contract()))


def verify(http, pid, revision, request_id):
    response = verification(http, pid, revision, request_id)
    assert response.status_code == 201, response.text
    identity = response.json()["id"]
    team = http.app.state.team

    async def wait():
        if task := team.active.get(identity):
            await asyncio.wait_for(asyncio.shield(task), 180)

    http.portal.call(wait)
    run = team.services.storage.find_run(identity, include_events=False)
    assert run["status"] == "completed", (run.get("error"), [(task["role"], task.get("error")) for task in run["tasks"]])
    assert not run.get("history_error"), run.get("history_error")
    verdict = http.get(f"/api/projects/{pid}/delivery").json()
    assert verdict["accepted"] and verdict["target"] == "web" and verdict["checked_revision"] == revision, verdict
    return run


def download(http, pid, revision, *, gallery=False, scope="full"):
    body = dict(expected_revision=revision, scope=scope)
    if gallery:
        return http.post("/api/publications/gallery/download", json=dict(title="Gallery", public_content_confirmed=True,
            games=[dict(project_id=pid, **body)]))
    return http.post(f"/api/projects/{pid}/publication/download", json=dict(public_content_confirmed=True, **body))


def test_only_verified_web_files_are_served_and_exported(tmp_path, monkeypatch, scripted_playtesting):
    monkeypatch.setenv("RUOJING_HOME", str(tmp_path / "home"))
    monkeypatch.setattr("ruojing.services.OpenAICompatible", lambda _: FakeModel(qa_model))
    folder = tmp_path / "source"
    with creator_client(monkeypatch) as http:
        pid = open_existing(http, folder, CASES[0])
        svc = http.app.state.services
        out = folder / DSL_WEB
        out.mkdir(parents=True)
        (out / "notes.js").write_text("import './not-for-players.js'", encoding="utf-8")
        (folder / "index.html").write_text("author's private index", encoding="utf-8")
        engine = svc.engines["dsl"]
        builds = []
        files = {"index.html": '<script src="src/game.js"></script>', "src/game.js": "void 0", "assets/build/icon.txt": "coin"}

        async def compile_fixture(game_dir, args):
            builds.append(args[0])
            if args[0] == "build":
                for name, content in files.items():
                    path = out / name
                    path.parent.mkdir(exist_ok=True, parents=True)
                    path.write_text(content, encoding="utf-8")
            return 0, dict(ok=True, diagnostics=[], dimension="2d", outputs=list(files)), ""

        async def smoke(url):
            with httpx.Client(trust_env=False) as browser:
                assert browser.get(url).status_code == 200
                assert browser.get(urljoin(url, "notes.js")).status_code == 404
            return BuildResult(True, "run", "fixture smoke")

        monkeypatch.setattr(engine, "_rjc", compile_fixture)
        monkeypatch.setattr(engine, "smoke", smoke)
        initial = http.get(f"/api/projects/{pid}/delivery").json()
        assert initial["build_issue"] and not initial["accepted"]
        assert verification(http, pid, initial["current_revision"], "missing").status_code == 409
        revision = prepare(http, pid)
        assert not http.get(f"/api/projects/{pid}/delivery").json()["accepted"]
        run = verify(http, pid, revision, "first")
        assert builds == ["check", "build"]
        version = svc.storage.history.get(pid, run["version_id"])
        assert version["revision"] == svc.storage.source_revision(pid) and version["evidence_revision"] == revision
        assert set(version["files"]) == {"level.rj", "index.html"}
        other = folder / "export/godot/project.godot"
        other.parent.mkdir()
        other.write_text("unverified native output", encoding="utf-8")
        assert svc.storage.game_revision(pid) == revision
        preview = http.get(f"/api/projects/{pid}/preview?snapshot=true").json()
        assert preview["revision"] == revision and preview["accepted"]
        standalone = f"/play/{pid}/export/web/index.html"
        assert http.get(standalone, follow_redirects=False).headers["location"] == preview["url"]
        assert http.get(f"/api/projects/{pid}/preview").json()["snapshot"]
        assert http.get(f"/play/{pid}/index.html").status_code == 404
        with httpx.Client(trust_env=False) as browser:
            assert browser.get(urljoin(preview["url"], "src/game.js")).text == files["src/game.js"]
            assert browser.get(urljoin(preview["url"], "../../index.html")).status_code == 404
        for gallery in (False, True):
            assert download(http, pid, revision, gallery=gallery, scope="trial").status_code == 400
            response = download(http, pid, revision, gallery=gallery)
            assert response.status_code == 200, response.text
            with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
                manifest = json.loads(archive.read("release.json"))
                game = manifest["games"][0] if gallery else manifest
                prefix = "site/" + game.get("entry", "") + "play/"
                assert {name.removeprefix(prefix) for name in archive.namelist() if name.startswith(prefix)} == files.keys()
                assert archive.read(prefix + "index.html").decode() == files["index.html"]
                assert game["delivery"]["accepted"] and game["delivery"]["target"] == "web"
                assert game["delivery"]["checked_revision"] == game["revision"] == revision

        for index, changed in enumerate([folder / "level.rj", out / "assets/build/icon.txt"]):
            old = revision
            changed.write_text(changed.read_text("utf-8") + "\n", encoding="utf-8")
            stale = http.get(f"/api/projects/{pid}/delivery").json()
            assert stale["state"] == "stale" and stale["build_issue"] and not stale["accepted"]
            for token in (old, stale["current_revision"]):
                assert verification(http, pid, token, f"stale-{index}-{token}").status_code == 409
                assert download(http, pid, token).status_code == 409
                assert download(http, pid, token, gallery=True).status_code == 409
            assert http.get(f"/api/projects/{pid}/preview?snapshot=true").status_code == 409
            assert http.get(standalone, follow_redirects=False).status_code == 409
            revision = prepare(http, pid)
            verify(http, pid, revision, f"rebuilt-{index}")

        receipt = svc.storage.project_dir(pid) / "runtime/dsl-web-build.json"
        original = json.loads(receipt.read_bytes())
        receipt.unlink()
        for invalid in (None, b"{", b"null", json.dumps({**original, "files": ["index.html"]}).encode()):
            if invalid is not None:
                receipt.write_bytes(invalid)
            verdict = http.get(f"/api/projects/{pid}/delivery").json()
            assert verdict["build_issue"] and not verdict["accepted"]
            assert download(http, pid, revision).status_code == 409
            assert http.get(f"/api/projects/{pid}/preview?snapshot=true").status_code == 409


def test_real_browser_plays_edited_game_after_core_stops(tmp_path, monkeypatch):
    engine = DslEngine({})
    browser = engine.browser()
    if not browser or not engine.compiler_cmd():
        pytest.skip("Local Chromium and the DSL compiler are required")
    monkeypatch.setenv("RUOJING_HOME", str(tmp_path / "home"))
    original = CASES[0]
    edited = dict(original, values=[3, 1, 1], goal=5)

    def scripted_model(messages, tools):
        if isinstance(messages[0]["content"], list):
            return reply(json.dumps(dict(observations="Fixture review only", issues=[], limitations="No visual-quality claim")))
        if not role_of(messages).startswith("游戏体验"):
            return qa_model(messages, tools)
        done = tool_results(messages)
        if len(done) < 2:
            scenario = scenarios(edited, "mobile" if done else "desktop")[0]
            scenario.steps[2].expect.area = "controls"
            return reply("", call("play_game", **scenario.model_dump(exclude_defaults=True)))
        records = [json.loads(text) for text in done[:2]]
        assert all(record["ok"] for record in records), records
        if len(done) < 4:
            return reply("", call("review_playtest", evidence_id=records[len(done) - 2]["id"], focus="Fixture captures"))
        return reply("", call("report_experience", passed=True, summary="两种设备均可计分、结算并重开", evidence_ids=[record["id"] for record in records]))

    monkeypatch.setattr("ruojing.services.OpenAICompatible", lambda _: FakeModel(scripted_model))
    with creator_client(monkeypatch) as http:
        pid = open_existing(http, tmp_path / "game", original)
        previous = prepare(http, pid)
        endpoint = f"/api/projects/{pid}/file?path=level.rj"
        source = http.get(endpoint).json()
        update = http.put(endpoint, json=dict(content=reference_dsl(edited), expected_revision=source["revision"]))
        assert update.status_code == 200, update.text
        assert download(http, pid, previous).status_code == 409
        revision = prepare(http, pid)
        assert revision != previous
        run = verify(http, pid, revision, "play-coins")
        experience = next(task["experience"] for task in run["tasks"] if task["role"] == "playtester")
        for record in experience["evidence"]:
            assert record["ok"] and record["revision"] == revision and len(record["checks"]) == 9
        response = download(http, pid, revision)
        assert response.status_code == 200
        with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
            assert json.loads(archive.read("release.json"))["delivery"]["accepted"]
            archive.extractall(tmp_path / "published")

    result = asyncio.run(evaluate(browser, tmp_path / "published/site", tmp_path / "offline", edited, entry="play/index.html"))
    assert result["passed"], result["scenarios"]
    assert [len(row["checks"]) for row in result["scenarios"]] == [9, 9]
