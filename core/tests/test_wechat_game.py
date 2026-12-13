"""Exercise the bundled game, the project preview and the QA gate without a WeChat account."""
import asyncio
import json
import shutil
import subprocess
import zipfile
from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image

from conftest import creator_client
from ruojing import run_staging
from ruojing.acceptance import normalize_contract
from ruojing.engines import wechat
from ruojing.runtime.tools import ToolContext, registry
from ruojing.skillpacks import pack_skills, read_reference


def materialize_starter(root):
    skill = next(item for item in pack_skills() if item["id"] == "craft-wechat-mini-game")
    root.mkdir()
    for name in ("project.config.json", "game.json", "game.js"):
        (root / name).write_text(read_reference(skill, "assets/" + name), encoding="utf-8")


@pytest.fixture
def game(tmp_path, monkeypatch):
    root = tmp_path / "converted"
    materialize_starter(root)
    monkeypatch.setenv("RUOJING_HOME", str(tmp_path / "profile"))
    with creator_client(monkeypatch) as http:
        opened = http.post("/api/projects/open", json=dict(name="灯", engine="wechat", dimension="2d", directory=str(root)))
        assert opened.status_code == 200, opened.text
        pid = opened.json()["id"]
        svc = http.app.state.services
        adapter = svc.engines["wechat"]
        monkeypatch.setattr(adapter, "executable", lambda: "wechat-test-cli")
        monkeypatch.setattr(adapter, "node", lambda: "test-node")
        image = BytesIO()
        Image.new("1", (21, 21)).save(image, format="PNG")
        async def process(args, *, cwd, **kwargs):
            if args[0] == "test-node":
                assert args[1] == "--check" and Path(args[2]).is_file()
            else:
                assert args[:2] == ["wechat-test-cli", "preview"] and Path(args[args.index("--project") + 1]) == cwd
                Path(args[args.index("--qr-output") + 1]).write_bytes(image.getvalue())
            return 0, "controlled CLI"
        monkeypatch.setattr(wechat, "run_process", process)
        yield http, svc, pid, root


def build(http, pid, action, target=None):
    response = http.post(f"/api/projects/{pid}/build", json=dict(action=action, target=target))
    assert response.status_code == 200, response.text
    return response.json()


def preview(http, pid):
    result = build(http, pid, "export", "preview")
    assert result["ok"] and result["details"]["verification"] == "compiled", result
    return result["details"]["wechat_preview"]


def verdict(record, passed):
    return dict(preview_id=record["preview_id"], revision=record["revision"], passed=passed, device="测试机型",
                steps="三次点击分别亮灯，结算后重来恢复零分。" if passed else "点亮第三盏灯后未出现结算。")


def test_review_is_creator_recorded_revision_bound_and_read_by_qa(game, monkeypatch):
    http, svc, pid, root = game
    base = f"/api/projects/{pid}/wechat-preview"
    contract = normalize_contract(dict(goal="首局点亮三盏灯后可以重新游玩", scope="game", criteria=[
        dict(id="phone", description="真机首局和重来", method="engine_run", procedure="在设备上完成首局，再玩一次")]), "wechat")
    ctx = ToolContext(svc, pid, role="qa", permission_mode="full", state={"acceptance": contract})
    def tool(name, **args):
        return asyncio.run(registry.call(ctx, name, args, [name]))
    def report(passed):
        ok, output = tool("report_qa", passed=passed, summary="按真机记录核对首局")
        return ok, output.text

    assert http.get(base).json() is None
    assert tool("engine_validate")[0]
    assert tool("engine_run")[1].error_code == "DEVICE_REVIEW_REQUIRED"
    assert report(False)[0] and ctx.state["qa"]["issues"][0]["owner"] == "engine_engineer"

    first = preview(http, pid)
    assert http.get(base).json() == first and first["review"] is None
    assert http.get(first["qr_url"]).headers["Content-Type"] == "image/png"
    assert not tool("engine_run")[0] and not report(True)[0]
    assert report(False)[0] and ctx.state["qa"]["issues"][0]["owner"] == "human"
    assert ctx.state["qa"]["acceptance_results"][0]["status"] == "unverified"

    url = base + "/review"
    failed = verdict(first, False)
    assert http.post(url, json=failed, headers={"Authorization": ""}).status_code == 401
    assert http.post(url, json={**failed, "device": "  "}).status_code == 422
    assert http.post(url, json={**failed, "revision": "0" * 64}).status_code == 409
    saved = http.post(url, json=failed)
    assert saved.status_code == 200 and saved.json()["review"]["passed"] is False
    assert http.post(url, json=failed).json() == saved.json()
    assert http.post(url, json=verdict(first, True)).status_code == 409
    ok, failure = tool("engine_run")
    assert not ok and failure.error_code == "DEVICE_REVIEW_FAILED" and failed["steps"] in failure.text
    assert report(False)[0] and ctx.state["qa"]["acceptance_results"][0]["status"] == "failed"

    second = preview(http, pid)
    assert second["revision"] == first["revision"] and second["preview_id"] != first["preview_id"]
    assert http.post(url, json=failed).status_code == 409
    assert tool("engine_run")[1].error_code == "DEVICE_REVIEW_REQUIRED"
    passed = http.post(url, json=verdict(second, True)).json()
    assert passed == http.get(base).json() and passed["review"]["passed"]
    # The current receipt and installed Node are sufficient to read a completed manual check.
    with monkeypatch.context() as patch:
        patch.setattr(svc.engines["wechat"], "executable", lambda: None)
        patch.setattr(svc.engines["wechat"], "automator", lambda: None)
        assert tool("engine_run")[0]
    assert ctx.state["engine_checks"]["run"]["details"]["verification"] == "device_review_passed"
    assert report(True)[0]
    row, = ctx.state["qa"]["acceptance_results"]
    assert row["status"] == "passed" and second["qr_url"] in row["evidence"]
    run = dict(id="run_wechat_test", project_id=pid, mode="team", status="completed", final_qa_id="qa",
               acceptance=contract, tasks=[dict(id="qa", role="qa", status="completed", qa=ctx.state["qa"])])
    team = http.app.state.team
    assert team._delivery_state(run)[0] == "completed"
    history = svc.storage.history
    version = history.capture(pid, kind="run_end", label="首次验收", run=run)
    assert version["accepted"]

    third = preview(http, pid)
    assert not report(True)[0]
    assert team._delivery_state(run)[0] == "incomplete"
    assert not history._evidence(run, svc.storage.game_revision(pid))["accepted"]
    assert history.get(pid, version["id"])["accepted"]
    asset = normalize_contract(dict(goal="检查脚本", scope="asset", criteria=[
        dict(id="syntax", description="脚本语法正确", method="engine_validate", procedure="校验入口脚本")]), "wechat")
    ctx.state["acceptance"] = asset
    assert report(True)[0]
    ctx.state["acceptance"] = contract
    with (root / "game.js").open("a", encoding="utf-8") as stream:
        stream.write("\n// updated gameplay\n")
    assert http.get(base).json() is None and http.post(url, json=verdict(third, True)).status_code == 409
    assert tool("engine_run")[1].error_code == "DEVICE_REVIEW_REQUIRED"


def test_staged_game_can_be_reviewed_before_publication(game):
    http, svc, pid, _ = game
    store = svc.storage
    candidate = run_staging.begin(store, pid, "run_wechat_test")
    with store.use_game_dir(pid, candidate):
        store.write_game_file(pid, "change.js", "// candidate")
        result = asyncio.run(svc.build(pid, "export", "preview"))
    assert result["ok"]
    record = result["details"]["wechat_preview"]
    base = f"/api/projects/{pid}/wechat-preview"
    assert http.get(base).json() == record and http.get(record["qr_url"]).is_success
    assert http.post(base + "/review", json=verdict(record, True)).is_success
    assert build(http, pid, "run")["error_code"] == "DEVICE_REVIEW_REQUIRED"
    with store.use_game_dir(pid, candidate):
        assert asyncio.run(svc.build(pid, "run"))["ok"]
    run_staging.publish(store, pid, "run_wechat_test", expected_revision=run_staging.revision(store, pid, "run_wechat_test"))
    run_staging.clear_candidate(store, pid, "run_wechat_test")
    assert build(http, pid, "run")["ok"]


def test_new_previews_require_stable_inputs_and_intact_cli_output(game, monkeypatch):
    http, svc, pid, root = game
    record = preview(http, pid)
    directory = svc.storage.project_dir(pid) / "runtime/wechat-previews"
    (directory / (record["preview_id"] + ".png")).write_bytes(b"changed")
    url = f"/api/projects/{pid}/wechat-preview"
    assert http.post(url + "/review", json=verdict(record, True)).status_code == 409
    assert http.get(url).json() is None and not build(http, pid, "run")["ok"]

    process = wechat.run_process
    async def edit_during_build(args, **kwargs):
        result = await process(args, **kwargs)
        if args[0] == "wechat-test-cli":
            (root / "game.js").write_text("wx.createCanvas()", "utf-8")
        return result
    monkeypatch.setattr(wechat, "run_process", edit_during_build)
    assert build(http, pid, "export", "preview")["error_code"] == "PREVIEW_UNCONFIRMED"

    async def truncated(args, **kwargs):
        result = await process(args, **kwargs)
        if args[0] == "wechat-test-cli":
            Path(args[args.index("--qr-output") + 1]).write_bytes(bytes.fromhex("89504e470d0a1a0a"))
        return result
    monkeypatch.setattr(wechat, "run_process", truncated)
    assert not build(http, pid, "export", "preview")["ok"] and http.get(url).json() is None


def test_converted_game_root_tracks_exported_files(game):
    http, svc, pid, root = game
    directory = root / "build" / "wx"
    directory.mkdir(parents=True)
    for name in ("game.json", "game.js"):
        (root / name).rename(directory / name)
    config = root / "project.config.json"
    config.write_text(json.dumps(dict(compileType="game", miniprogramRoot="./build/wx")), "utf-8")
    svc.engines["wechat"].scaffold(root, {"name": "existing"})
    assert not (root / "app.json").exists() and not (root / "pages").exists()
    (root / "build" / "unrelated.js").write_text("other output", "utf-8")
    source = build(http, pid, "export", "source")
    with zipfile.ZipFile(root / source["artifacts"][0]) as archive:
        assert set(archive.namelist()) == {"project.config.json", "build/wx/game.js", "build/wx/game.json"}
    first = preview(http, pid)
    url = f"/api/projects/{pid}/wechat-preview"
    assert http.post(url + "/review", json=verdict(first, True)).is_success and build(http, pid, "run")["ok"]
    (directory / "game.js").write_text("wx.createCanvas()", "utf-8")
    assert http.get(url).json() is None and build(http, pid, "run")["error_code"] == "DEVICE_REVIEW_REQUIRED"
    assert preview(http, pid)["revision"] != first["revision"]


def test_malformed_wechat_configuration_reports_an_invalid_project(game):
    http, _, pid, root = game
    (root / "project.config.json").write_text('{"compileType":[]}', "utf-8")
    for action in ("run", "export"):
        assert build(http, pid, action, "preview" if action == "export" else None)["error_code"] == "INVALID_PROJECT"


@pytest.mark.parametrize("platform", ["cocos", "unity", "web"])
def test_only_wechat_engine_can_compile_wechat_preview(game, platform, monkeypatch):
    http, svc, _, _ = game
    pid = svc.storage.create_project("Source", platform, "2d")["id"]
    async def unexpected(*args, **kwargs):
        pytest.fail("a WeChat preview request must not start a source-engine build")
    monkeypatch.setattr(svc.engines[platform], "export", unexpected)
    assert build(http, pid, "export", "preview")["error_code"] == "UNSUPPORTED_TARGET"


@pytest.mark.skipif(not shutil.which("node"), reason="Node.js not installed")
def test_starter_touch_win_resize_and_replay(tmp_path):
    from ruojing.config import Settings
    root = tmp_path / "game"
    materialize_starter(root)
    adapter = wechat.WechatEngine(Settings(tmp_path / "settings.json"))
    assert asyncio.run(adapter.validate(root)).details == {"verification": "source_checked", "compile_type": "game"}
    assert asyncio.run(adapter.detect(root)).details["environment"]["ready"]["run"]
    fixture = Path(__file__).parent / "fixtures" / "wechat_touch.cjs"
    subprocess.run([shutil.which("node"), str(fixture), str(root / "game.js")], check=True, timeout=15)
