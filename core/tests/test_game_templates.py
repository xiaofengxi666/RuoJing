"""Template round trips use isolated, explicitly synthetic acceptance records and models."""
import asyncio
import io
import json
import shutil
import urllib.parse
import urllib.request
import zipfile

import pytest

from conftest import FakeModel, creator_client, reply
from ruojing import template_catalog
from ruojing.events import now
from ruojing.game_templates import MEADOW_TEMPLATE_ID, MEADOW_VENDOR_FILES
from ruojing.playtesting import KEYS, check_expectation, probe_page
from ruojing.postbox_template import POSTBOX_TEMPLATE_ID, RULES_FILE
from ruojing.runtime.tools import ToolContext
from ruojing.storage import new_id
from ruojing.tools.builtin import NoArgs, ReadFileArgs, read_file, read_project
from ruojing.usage import UsageLedger
from ruojing.workspaces import WorkspaceSkillInput


def test_catalog_selects_before_reading_unrelated_manifests(tmp_path, monkeypatch):
    starters = tmp_path / "starters"
    starters.mkdir()
    (starters / "tpl_000000000000").mkdir()
    selected = template_catalog.BUNDLED_STARTERS / MEADOW_TEMPLATE_ID
    shutil.copytree(selected, starters / selected.name)
    examples = tmp_path / "examples"
    examples.mkdir()
    monkeypatch.setattr(template_catalog, "BUNDLED_EXAMPLES", examples)
    monkeypatch.setattr(template_catalog, "BUNDLED_STARTERS", starters)

    assert [record.id for record, _, _ in template_catalog.catalog((selected.name,))] == [selected.name]
    with pytest.raises(ValueError, match="tpl_000000000000"):
        list(template_catalog.catalog())


def test_fog_tide_checks_the_initial_squad_on_restart_before_the_first_gate():
    # A slow renderer can pass the first doubling gate between the input and the next inspection.
    restarted = {"state": {"phase": "run", "squad": 6}}
    past_gate = {"state": {"phase": "run", "squad": 12}}
    ids = {"fog-tide", "tpl_00000000cb01"}
    routes = {(record.id, route.device): route for record, _, scenarios in template_catalog.catalog(ids)
              for route in scenarios}
    assert set(routes) == {(key, device) for key in ids for device in ("desktop", "mobile")}
    for route in routes.values():
        restart, running = route.steps[-2:]
        assert restart.selector == "#restart"
        assert check_expectation(restart.expect, {}, restarted)["passed"]
        assert not check_expectation(restart.expect, {}, past_gate)["passed"]
        assert check_expectation(running.expect, restarted, past_gate)["passed"]
        assert not check_expectation(running.expect, restarted, {"state": {"phase": "lost"}})["passed"]


@pytest.fixture
def creator(tmp_path, monkeypatch):
    monkeypatch.setenv("RUOJING_HOME", str(tmp_path / "isolated-template-fixture"))
    with creator_client(monkeypatch) as client:
        yield client


def accepted_source(creator, engine="web"):
    """Synthetic acceptance only inside a temporary test workspace; no real run is relabeled."""
    store = creator.app.state.services.storage
    project = store.create_project("合成模板夹具", engine, "2d")
    pid = project["id"]
    store.write_game_file(pid, "index.html" if engine == "web" else "project.godot",
                          "<!doctype html><title>fixture</title><button>start</button>" if engine == "web" else "config_version=5\n")
    store.write_game_file(pid, "src/config.js", "export const THEME = 'forest';\n")
    store.write_game_bytes(pid, "assets/pixel.bin", b"\0\xff\x01")
    revision = store.game_revision(pid)
    run = dict(id=new_id("run"), project_id=pid, status="completed", mode="team", prompt="隔离合成测试需求",
        created_at=now(), updated_at=now(), summary="合成夹具，不代表真实游戏验收", events=[], usage={},
        final_qa_id="qa", final_playtest_id="play", tasks=[
            dict(id="qa", role="qa", title="合成 QA", status="completed", qa=dict(passed=True,
                summary="合成结果", checks={action: dict(ok=True, revision=revision) for action in ("validate", "run")})),
            dict(id="play", role="playtester", title="合成体验", status="completed",
                experience=dict(passed=True, revision=revision, summary="合成结果"))])
    store.save_run(run)
    version = store.history.capture(pid, kind="run_end", label="隔离合成验收版本", run=run)
    assert version["accepted"]
    return project, version, run


def template_body(version, **overrides):
    return dict(source_version_id=version["id"], expected_revision=version["revision"], name="森林跑酷模板",
        description="复用现有玩法，替换主题", instructions="保留控制与重开流程，改造后重新试玩。", tags=["跑酷"],
        customizations=[dict(key="theme", label="主题", description="替换游戏视觉主题", default_value="森林")], **overrides)


def save_template(creator, project, version, **fields):
    response = creator.post(f"/api/projects/{project['id']}/templates", json=template_body(version, **fields))
    assert response.status_code == 201, response.text
    return response.json()


def user_templates(creator):
    return [item for item in creator.get("/api/templates").json() if not item["is_builtin"]]


def test_builtin_godot_template_is_listed_and_copied_as_an_independent_project(creator):
    services = creator.app.state.services
    templates = creator.get("/api/templates").json()
    template = next(item for item in templates if item["id"] == "tpl_00000000a11a")
    assert template["is_builtin"] and template["source"]["kind"] == "builtin"
    assert not template["source"]["accepted"]
    assert template["engine"] == "godot" and template["dimension"] == "3d"
    assert creator.delete(f"/api/templates/{template['id']}").status_code == 422

    response = creator.post(f"/api/templates/{template['id']}/remix", json={
        "name": "港区演练副本", "values": {"harbor_theme": "冬季研究站"}})
    assert response.status_code == 201, response.text
    assert "内置模板只提供起始工程" in response.json()["prompt"]
    assert "来源版本的验收" not in response.json()["prompt"]
    project = response.json()["project"]
    assert project["engine"] == "godot" and project["dimension"] == "3d"
    assert project["template_source"]["source_kind"] == "builtin"
    copied = services.storage.game_dir(project["id"])
    assert (copied / "project.godot").is_file()
    assert (copied / "scenes/main.tscn").is_file()
    assert (copied / "scripts/main.gd").is_file()


def test_builtin_meadow_serves_and_copies_its_shared_runtime(creator, tmp_path, monkeypatch):
    services = creator.app.state.services
    templates = services.templates
    record = templates.get(MEADOW_TEMPLATE_ID)
    bundle = tmp_path / "builtins" / MEADOW_TEMPLATE_ID
    shutil.copytree(templates.builtin_root / MEADOW_TEMPLATE_ID, bundle)
    index = bundle / "game/index.html"
    lf = index.read_bytes().replace(b"\r\n", b"\n")
    entry = record.files["index.html"]
    changed = lf.replace(b"\n", b"\r\n") if len(lf) == entry.size else lf
    assert len(changed) != entry.size
    index.write_bytes(changed)
    monkeypatch.setattr(templates, "builtin_root", bundle.parent)
    endpoint = f"/api/templates/{MEADOW_TEMPLATE_ID}"
    item = next(item for item in creator.get("/api/templates").json() if item["id"] == MEADOW_TEMPLATE_ID)
    assert item["is_builtin"] and (item["engine"], item["dimension"]) == ("web", "3d")

    result = creator.get(endpoint + "/preview")
    assert result.status_code == 200, result.text
    url = result.json()["url"]
    for path in ("index.html", "assets/opening.webp", *sorted(MEADOW_VENDOR_FILES)):
        with urllib.request.urlopen(urllib.parse.urljoin(url, path), timeout=5) as response:
            assert response.read(1)

    result = creator.post(endpoint + "/remix", json={"name": "草甸副本"})
    assert result.status_code == 201, result.text
    pid = result.json()["project"]["id"]
    assert not result.json()["prompt"]
    paths = services.storage.list_game_files(pid)
    assert MEADOW_VENDOR_FILES <= set(paths)
    assert services.storage.read_game_bytes_snapshot(pid, "index.html")[1] == entry.hash
    assert services.storage.history.list(pid)[0]["revision"] == item["source"]["revision"]
    exported = creator.post(f"/api/projects/{pid}/publication/download", json={
        "scope": "full", "expected_revision": item["source"]["revision"], "public_content_confirmed": True,
    })
    assert exported.status_code == 200, exported.text
    with zipfile.ZipFile(io.BytesIO(exported.content)) as archive:
        assert b"MIT License" in archive.read("site/play/vendor/three/LICENSE")


@pytest.mark.parametrize(("identity", "shortcut", "progress"), [
    ("tpl_000000001004", "Space", "falling"), ("tpl_000000001008", "Enter", "crossings"),
])
def test_starter_buttons_and_game_area_share_the_keyboard(creator, identity, shortcut, progress):
    browser = creator.app.state.services.engines["web"].browser()
    if not browser:
        pytest.skip("Chromium unavailable")
    response = creator.get(f"/api/templates/{identity}/preview")
    assert response.status_code == 200, response.text

    async def play():
        async with probe_page(browser, response.json()["url"], local_only=True) as cdp:
            async def press(code, *, shift=False):
                key, vk = ("Tab", 9) if code == "Tab" else KEYS[code]
                event = dict(code=code, key=key, windowsVirtualKeyCode=vk, modifiers=8 if shift else 0)
                text = {"Space": " ", "Enter": "\r"}.get(code, "")
                await cdp.send("Input.dispatchKeyEvent", dict(type="keyDown", text=text, **event))
                await cdp.send("Input.dispatchKeyEvent", dict(type="keyUp", **event))

            async with asyncio.timeout(10):
                while not await cdp.evaluate("window.__ruojingReady === true"):
                    await asyncio.sleep(.05)
            focus = "document.activeElement.id"
            state = "window.__ruojingInspect()"
            assert await cdp.evaluate(focus) == "start"
            await press("Enter")
            assert await cdp.evaluate(focus) == "stage"
            initial = await cdp.evaluate(state)
            assert initial["phase"] == "playing"

            tabs = 1 + await cdp.evaluate("document.querySelectorAll('#toolbar button:enabled').length")
            for _ in range(tabs):
                await press("Tab")
            assert await cdp.evaluate(focus) == "mute"
            await press(shortcut)
            assert await cdp.evaluate("document.querySelector('#mute').getAttribute('aria-pressed')") == "true"
            assert await cdp.evaluate(state) == initial

            for _ in range(tabs):
                await press("Tab", shift=True)
            assert await cdp.evaluate(focus) == "stage"
            assert await cdp.evaluate("getComputedStyle(document.activeElement).outlineStyle") != "none"
            await press(shortcut)
            assert (await cdp.evaluate(state))[progress] != initial[progress]
            assert not cdp.errors

    asyncio.run(play())


@pytest.mark.parametrize("requires_gesture", [False, True])
def test_starter_prepares_silently_and_can_retry_on_start(creator, requires_gesture):
    browser = creator.app.state.services.engines["web"].browser()
    if not browser:
        pytest.skip("Chromium unavailable")
    response = creator.get("/api/templates/tpl_000000001008/preview")
    assert response.status_code == 200, response.text

    async def observe(cdp):
        await cdp.send("Page.addScriptToEvaluateOnNewDocument", {"source": """
            window.attempts = 0;
            window.AudioContext = class extends AudioContext {
                constructor(...args) {
                    window.attempts++;
                    if (REQUIRES_GESTURE && !navigator.userActivation.hasBeenActive) throw Error('gesture required');
                    super(...args);
                    window.contextState = () => this.state;
                }
            };
        """.replace("REQUIRES_GESTURE", json.dumps(requires_gesture))})

    async def play():
        async with probe_page(browser, response.json()["url"], local_only=True, prepare=observe) as cdp:
            async with asyncio.timeout(10):
                while not await cdp.evaluate("window.__ruojingReady === true"):
                    await asyncio.sleep(.05)
            assert await cdp.evaluate("window.attempts") == 1
            assert await cdp.evaluate("window.contextState?.() ?? null") == (None if requires_gesture else "suspended")
            for kind in ("keyDown", "keyUp"):
                await cdp.send("Input.dispatchKeyEvent", dict(type=kind, code="Enter", key="Enter",
                                                              windowsVirtualKeyCode=13, text="\r" if kind == "keyDown" else ""))
            async with asyncio.timeout(5):
                while not await cdp.evaluate("window.contextState?.() === 'running'"):
                    await asyncio.sleep(.05)
            assert await cdp.evaluate("window.attempts") == (2 if requires_gesture else 1)
            assert not cdp.errors

    asyncio.run(play())


def test_starter_feedback_tracks_real_actions_without_throttling_play(creator):
    browser = creator.app.state.services.engines["web"].browser()
    if not browser:
        pytest.skip("Chromium unavailable")
    response = creator.get("/api/templates/tpl_000000001007/preview")
    assert response.status_code == 200, response.text

    async def play():
        async with probe_page(browser, response.json()["url"], local_only=True) as cdp:
            async with asyncio.timeout(10):
                while not await cdp.evaluate("window.__ruojingReady === true"):
                    await asyncio.sleep(.05)
            point = await cdp.evaluate("""(() => {
                const start = document.getElementById('start');
                start.scrollIntoView({block: 'center'});
                const rect = start.getBoundingClientRect();
                return {x: rect.left + rect.width / 2, y: rect.top + rect.height / 2};
            })()""")
            mouse = dict(**point, button="left", clickCount=1)
            assert await cdp.evaluate(f"document.elementFromPoint({point['x']}, {point['y']}).id") == "start"
            await cdp.send("Input.dispatchMouseEvent", dict(type="mouseMoved", **point))
            await cdp.send("Input.dispatchMouseEvent", dict(type="mousePressed", buttons=1, **mouse))
            assert "inset" in await cdp.evaluate("getComputedStyle(document.getElementById('start')).boxShadow")
            assert await cdp.evaluate("window.__ruojingInspect().phase") == "menu"
            await cdp.send("Input.dispatchMouseEvent", dict(type="mouseReleased", **mouse))
            for preference in ("no-preference", "reduce"):
                await cdp.send("Emulation.setEmulatedMedia", dict(features=[
                    dict(name="prefers-reduced-motion", value=preference)]))
                result = await cdp.evaluate("""(() => {
                    const click = id => document.getElementById(id).click();
                    const cues = () => document.getAnimations().filter(item => item.id.startsWith('rj-'));
                    const sample = () => cues().map(item => [item.id, item.effect.target.id]);
                    click('lamp-0');
                    const tap = sample();
                    const frames = cues()[0].effect.getKeyframes();
                    const steady = frames[0].boxShadow === frames[1].boxShadow;
                    click('lamp-5');
                    click('lamp-6');
                    const hit = sample();
                    click('next-panel');
                    for (const index of [1, 6, 8, 14]) click('lamp-' + index);
                    const finish = sample();
                    const state = window.__ruojingInspect();
                    click('restart');
                    return {tap, steady, hit, finish, state, reset: sample()};
                })()""")
                assert result["tap"] == [["rj-tap", "lamp-0"]]
                assert result["steady"] == (preference == "reduce")
                assert result["hit"] == [["rj-hit", "status"]]
                assert result["finish"] == [["rj-finish", "status"]]
                assert result["state"]["phase"] == "won" and result["state"]["touches"] == 7
                assert not result["reset"] and not cdp.errors

    asyncio.run(play())


def test_expanded_catalog_remixes_a_3d_template_without_model_calls_or_acceptance(creator):
    services = creator.app.state.services
    store = services.storage
    model = FakeModel(lambda _messages, _tools: pytest.fail("Copying a bundled template called the model"))
    services.model = model

    catalog = creator.get("/api/templates")
    assert catalog.status_code == 200, catalog.text
    builtins = [item for item in catalog.json() if item["is_builtin"]]
    assert len(builtins) >= 20
    assert all(item["controls"] and item["cover_url"] and item["translations"]["en"]["controls"] for item in builtins)
    template = next(item for item in builtins if item["id"] == "tpl_00000000100f")
    assert (template["engine"], template["dimension"]) == ("web", "3d")

    copied = creator.post(f"/api/templates/{template['id']}/remix", json={"name": "Blue Bay copy"})
    assert copied.status_code == 201, copied.text
    assert copied.json()["prompt"] == ""
    project = copied.json()["project"]
    pid = project["id"]
    assert (project["engine"], project["dimension"]) == ("web", "3d")
    files = services.templates.files(services.templates.get(template["id"]))
    assert {"vendor/ruojing-starters/scene.js", "vendor/three/three.module.js",
            "vendor/three/three.core.js", "vendor/three/LICENSE"} <= files.keys()
    assert set(store.list_game_files(pid)) == files.keys()
    for name, expected in files.items():
        assert store.read_game_bytes_snapshot(pid, name)[0] == expected

    initial, = store.history.list(pid)
    assert initial["kind"] == "template" and not initial["accepted"]
    assert initial["revision"] == template["source"]["revision"]
    regression = creator.get(f"/api/projects/{pid}/playtest-regression").json()
    assert regression["report"] is None and regression["current_revision"] == initial["revision"]
    assert {row["scenario"]["device"] for row in regression["items"]} == {"desktop", "mobile"}
    for row in regression["items"]:
        assert row["source"] == "template" and row["evidence_id"] is None
        assert row["version_id"] == initial["id"] and row["source_revision"] == initial["revision"]
    assert store.list_runs(pid) == [] and model.requests == []


def test_postbox_remix_applies_choices_and_installs_current_project_baselines(creator):
    services = creator.app.state.services
    store = services.storage
    endpoint = f"/api/templates/{POSTBOX_TEMPLATE_ID}"
    template = creator.get(endpoint).json()
    assert template["is_builtin"] and template["dimension"] == "2d"
    assert template["playable_options"] == {"delivery_goal": ["3", "5"], "time_limit": ["45", "60"]}
    source = services.templates.files(services.templates.get(POSTBOX_TEMPLATE_ID))
    assert creator.post(endpoint + "/remix", json={"name": "Invalid", "values": {"delivery_goal": "4"}}).status_code == 422
    assert store.list_projects() == []

    projects = []
    for goal, limit in ((3, 45), (5, 60)):
        response = creator.post(endpoint + "/remix", json={
            "name": f"Postbox {goal}", "values": {"delivery_goal": str(goal), "time_limit": str(limit)}})
        assert response.status_code == 201, response.text
        assert response.json()["prompt"] == ""
        pid = response.json()["project"]["id"]
        projects.append(pid)
        raw_rules, _ = store.read_game_bytes_snapshot(pid, RULES_FILE)
        assert json.loads(raw_rules) == {**json.loads(source[RULES_FILE]), "delivery_goal": goal, "time_limit": limit}
        version = store.history.list(pid)[0]
        assert version["kind"] == "template" and not version["accepted"]
        assert store.list_runs(pid) == []
        regression = creator.get(f"/api/projects/{pid}/playtest-regression").json()
        assert regression["report"] is None and regression["current_revision"] == version["revision"]
        assert {row["scenario"]["device"] for row in regression["items"]} == {"desktop", "mobile"}
        for row in regression["items"]:
            assert row["source"] == "template" and row["evidence_id"] is None
            assert row["version_id"] == version["id"]
            assert any(step["expect"]["value"] == goal for step in row["scenario"]["steps"]
                       if step["expect"] and step["expect"]["path"] == "goal")
    assert len(set(projects)) == 2
    assert json.loads(store.read_game_bytes_snapshot(projects[0], RULES_FILE)[0])["delivery_goal"] == 3
    assert services.templates.files(services.templates.get(POSTBOX_TEMPLATE_ID)) == source


def test_postbox_remix_keeps_other_changes_and_cross_engine_requests(creator):
    endpoint = f"/api/templates/{POSTBOX_TEMPLATE_ID}/remix"
    services = creator.app.state.services
    values = {"delivery_goal": "5", "time_limit": "60"}
    local = creator.post(endpoint, json={"name": "More changes", "values": values, "changes": "把邮局改成驿站"})
    assert local.status_code == 201, local.text
    assert "把邮局改成驿站" in local.json()["prompt"]
    assert json.loads(services.storage.read_game_bytes_snapshot(local.json()["project"]["id"], RULES_FILE)[0])["delivery_goal"] == 5

    port = creator.post(endpoint, json={"name": "Cocos copy", "values": values, "target_engine": "cocos"})
    assert port.status_code == 201, port.text
    assert "送信目标（封）：5" in port.json()["prompt"]
    pid = port.json()["project"]["id"]
    assert not services.storage.baselines.list(pid)
    with zipfile.ZipFile(services.storage.project_dir(pid) / "template-source.zip") as archive:
        assert json.loads(archive.read(RULES_FILE))["delivery_goal"] == 3


def test_port_uses_target_scaffold_and_independent_source_reference(creator):
    services = creator.app.state.services
    store = services.storage
    source, version, _ = accepted_source(creator)
    template = save_template(creator, source, version)
    response = creator.post(f"/api/templates/{template['id']}/remix", json={
        "name": "港口改编", "target_engine": "cocos", "values": {"theme": "港口"}, "changes": "加入第二关"})
    assert response.status_code == 201, response.text
    project, prompt = response.json()["project"], response.json()["prompt"]
    pid = project["id"]
    assert (project["engine"], project["dimension"]) == ("cocos", "2d")
    assert all(text in prompt for text in ("Cocos Creator", "港口", "加入第二关"))
    assert project["template_source"]["source_revision"] == version["revision"]
    assert "assets/scripts/GameRoot.ts" in store.list_game_files(pid)
    assert "index.html" not in store.list_game_files(pid)
    assert store.list_runs(pid) == [] and not store.history.list(pid)[0]["accepted"]

    store.delete_project(source["id"])
    assert creator.delete(f"/api/templates/{template['id']}").status_code == 204
    context = ToolContext(services, pid, role="producer")
    reference = asyncio.run(read_project(context, NoArgs()))["template_reference"]
    assert reference["engine"] == "web" and reference["instructions"] == template["instructions"]
    def read_source(path, **options):
        return asyncio.run(read_file(context, ReadFileArgs(path=path, source="template", **options)))
    assert "src/config.js" in read_source(".")
    assert "forest" in read_source("src/config.js", limit=1)
    assert read_source("assets/pixel.bin")["size"] == 3
    assert not context.state.get("file_revisions")


def test_port_checks_target_dimension_before_creation_and_supports_explicit_2d_adaptation(creator):
    url = "/api/templates/tpl_00000000a11a/remix"
    for body in ({"target_engine": "missing"}, {"target_engine": "aot"}):
        assert creator.post(url, json={"name": "校验目标", **body}).status_code == 422
    assert creator.get("/api/projects").json() == []
    result = creator.post(url, json={"name": "港区平面版", "target_engine": "aot", "target_dimension": "2d"})
    assert result.status_code == 201, result.text
    project = result.json()["project"]
    assert project["dimension"] == "2d" and project["engine"] == "aot"
    assert "Godot 4 3D" in result.json()["prompt"] and "2D 游戏" in result.json()["prompt"]
    files = creator.app.state.services.storage.list_game_files(project["id"])
    assert "Cargo.toml" in files and "project.godot" not in files


def test_template_survives_source_changes_and_deletion_and_copies_exact_bytes(creator):
    project, version, _ = accepted_source(creator)
    services = creator.app.state.services
    template = save_template(creator, project, version)
    services.storage.write_game_file(project["id"], "src/config.js", "changed later")
    services.storage.delete_project(project["id"])
    assert any(item["id"] == template["id"] for item in creator.get("/api/templates").json())
    response = creator.post(f"/api/templates/{template['id']}/remix", json={"name": "第二个游戏"})
    assert response.status_code == 201, response.text
    copied = response.json()["project"]
    assert not response.json()["prompt"]
    assert copied["id"] != project["id"] and copied["template_source"]["id"] == template["id"]
    assert services.storage.read_game_file(copied["id"], "src/config.js") == "export const THEME = 'forest';\n"
    assert services.storage.read_game_bytes_snapshot(copied["id"], "assets/pixel.bin")[0] == b"\0\xff\x01"
    history = services.storage.history.list(copied["id"])
    assert len(history) == 1 and history[0]["kind"] == "template" and not history[0]["accepted"]
    assert services.storage.list_runs(copied["id"]) == []
    assert not any(services.workspaces.get(copied["id"])["policy"].values())
    assert not (services.storage.project_dir(copied["id"]) / "commerce.json").exists()
    assert not (services.storage.project_dir(copied["id"]) / "memory.json").exists()


def test_skill_binding_freezes_content_and_uses_new_project_owned_identity(creator):
    project, version, run = accepted_source(creator)
    services = creator.app.state.services
    skill = services.workspaces.save_skill(project["id"], WorkspaceSkillInput(name="双端输入",
        description="改造时检查输入", instructions="检查键盘和触屏释放", activation="always", source_run_id=run["id"]))
    template = save_template(creator, project, version, skills=[dict(id=skill["id"], version=skill["version"])])
    services.workspaces.save_skill(project["id"], WorkspaceSkillInput(name="新版本", description="later",
        instructions="后来修改的方法", expected_version=skill["version"]), skill["id"])
    response = creator.post(f"/api/templates/{template['id']}/remix", json={"name": "复用方法"})
    assert response.status_code == 201, response.text
    pid = response.json()["project"]["id"]
    copied = services.workspaces.get(pid)["skills"][0]
    assert copied["instructions"] == "检查键盘和触屏释放" and copied["activation"] == "on_demand"
    assert copied["id"] != skill["id"] and copied["project_id"] == pid
    assert "source_run_id" not in copied and "evaluation_id" not in copied["origin"]
    assert copied["origin"]["template_id"] == template["id"]
    other = creator.post(f"/api/templates/{template['id']}/remix", json={"name": "只复制游戏", "include_skills": False}).json()["project"]
    assert services.workspaces.get(other["id"])["skills"] == []


@pytest.mark.parametrize("accepted", [False, True])
def test_history_fork_starts_independent_and_unaccepted(creator, accepted):
    from ruojing.runtime.rollout import SessionJournal, rollout_dir

    store = creator.app.state.services.storage
    source, verified, run = accepted_source(creator)
    pid = source["id"]
    path = "src/config.js"
    old = store.read_game_file(pid, path)
    version = verified
    if not accepted:
        old = "speed = 8"
        store.write_game_file(pid, path, old)
        version = store.history.capture(pid, kind="manual", label="速度 8")
    journal = SessionJournal(rollout_dir(store, pid, run["id"]),
                             dict(project_id=pid, run_id=run["id"], session_id="paid", role="worker"))
    journal.append("checkpoint", {"messages": [], "execution": {"background_jobs": {"one": {"id": "pending-image"}}}})
    store.write_game_file(pid, path, "speed = 10")
    route = f"/api/projects/{pid}/versions/{version['id']}/fork"
    assert creator.post(route, headers={"Authorization": ""}).status_code == 401
    response = creator.post(route)
    assert response.status_code == 201, response.text
    child = response.json()
    cid = child["id"]
    assert cid != pid and child["history_source"] == dict(project_id=pid, project_name=source["name"],
        version_id=version["id"], revision=version["revision"], label=version["label"])
    assert store.read_game_file(cid, path) == old and store.read_game_file(pid, path) == "speed = 10"
    assert store.read_game_bytes_snapshot(cid, "assets/pixel.bin")[0] == b"\0\xff\x01"
    [initial] = store.history.list(cid)
    assert initial["revision"] == version["revision"] and not initial["accepted"] and initial["parent_id"] is None
    assert store.list_runs(cid) == [] and not (store.project_dir(cid) / "runtime").exists()
    assert creator.get(f"/api/projects/{cid}/template-sources").json()["versions"] == []
    store.write_game_file(cid, path, "child edit")
    assert store.read_game_file(pid, path) == "speed = 10"
    assert creator.delete(f"/api/projects/{cid}").is_success
    store.write_game_file(pid, path, "speed = 12")
    assert store.read_game_file(pid, path) == "speed = 12" and journal.snapshot()["execution"]["background_jobs"]


def test_failed_history_fork_cleans_only_new_project_and_workspace(creator, tmp_path, monkeypatch):
    services = creator.app.state.services
    store = services.storage
    source, version, _ = accepted_source(creator)
    parent = tmp_path / "games"
    parent.mkdir()
    (parent / "existing").mkdir()
    services.settings.update({"creation": {"project_directory": str(parent)}})
    def fail(pid, name, data):
        raise OSError("fixture: copy interrupted")
    monkeypatch.setattr(store, "write_game_bytes", fail)
    response = creator.post(f"/api/projects/{source['id']}/versions/{version['id']}/fork")
    assert response.status_code == 409
    assert [p["id"] for p in store.list_projects()] == [source["id"]]
    assert [p.name for p in parent.iterdir()] == ["existing"]


def test_only_accepted_versions_are_listed_and_saved(creator):
    project, version, _ = accepted_source(creator)
    store = creator.app.state.services.storage
    draft = store.history.capture(project["id"], kind="manual", label="未验收草稿")
    sources = creator.get(f"/api/projects/{project['id']}/template-sources").json()
    assert [item["id"] for item in sources["versions"]] == [version["id"]]
    response = creator.post(f"/api/projects/{project['id']}/templates", json=template_body(draft))
    assert response.status_code == 422 and "验收" in response.json()["detail"]
    assert user_templates(creator) == []


def test_source_revision_and_skill_versions_are_checked_before_save(creator):
    project, version, _ = accepted_source(creator)
    body = template_body(version)
    body["expected_revision"] = "0" * 64
    assert creator.post(f"/api/projects/{project['id']}/templates", json=body).status_code == 409
    body = template_body(version, skills=[dict(id="wsk_missing", version=1)])
    assert creator.post(f"/api/projects/{project['id']}/templates", json=body).status_code == 409
    assert user_templates(creator) == []
    assert not list(creator.app.state.services.templates.root.glob(".template-*"))


def test_customizations_only_prepare_a_request_and_do_not_change_the_copied_code(creator):
    project, version, _ = accepted_source(creator)
    template = save_template(creator, project, version)
    response = creator.post(f"/api/templates/{template['id']}/remix", json=dict(
        name="太空跑酷", values={"theme": "太空"}, changes="保留键盘和触屏操作"))
    assert response.status_code == 201, response.text
    data = response.json()
    assert "主题：太空" in data["prompt"] and "保留键盘和触屏操作" in data["prompt"]
    store = creator.app.state.services.storage
    assert store.game_revision(data["project"]["id"]) == version["revision"]
    assert store.list_runs(data["project"]["id"]) == []


@pytest.mark.parametrize("persistent", [False, True])
def test_template_publication_retries_windows_lock_without_partial_or_duplicate_template(creator, monkeypatch, persistent):
    from pathlib import Path

    project, version, _ = accepted_source(creator)
    service = creator.app.state.services
    rename = Path.rename
    attempts = []

    def temporarily_locked(stage, target):
        if stage.name.startswith(".template-"):
            attempts.append((stage, target))
            if persistent or len(attempts) == 1:
                error = PermissionError("Controlled Windows rename lock")
                error.winerror = 5
                raise error
        return rename(stage, target)

    monkeypatch.setattr(Path, "rename", temporarily_locked)
    result = creator.post(f"/api/projects/{project['id']}/templates", json=template_body(version))
    assert len(set(attempts)) == 1  # Retrying publishes the same reserved identity.
    assert not list(service.templates.root.glob(".template-*"))
    if persistent:
        assert result.status_code == 409 and len(attempts) == 5
        assert user_templates(creator) == []
    else:
        assert result.status_code == 201 and len(attempts) == 2
        assert len(user_templates(creator)) == 1
        saved = service.templates.get(result.json()["id"])
        assert service.templates.files(saved)["src/config.js"] == b"export const THEME = 'forest';\n"
    assert service.storage.source_revision(project["id"]) == version["revision"]


def test_web_template_preview_uses_frozen_files_without_creating_a_project(creator):
    project, version, _ = accepted_source(creator)
    template = save_template(creator, project, version)
    services = creator.app.state.services
    services.storage.write_game_file(project["id"], "index.html", "later edition")
    response = creator.get(f"/api/templates/{template['id']}/preview")
    assert response.status_code == 200, response.text
    with urllib.request.urlopen(response.json()["url"], timeout=5) as result:
        assert b"<title>fixture</title>" in result.read()
    assert len(services.storage.list_projects()) == 1


def test_non_web_engine_is_preserved_and_browser_preview_is_not_claimed(creator):
    project, version, _ = accepted_source(creator, "godot")
    template = save_template(creator, project, version)
    assert creator.get(f"/api/templates/{template['id']}/preview").status_code == 422
    response = creator.post(f"/api/templates/{template['id']}/remix", json={"name": "Godot 副本"})
    assert response.status_code == 201, response.text
    assert response.json()["project"]["engine"] == "godot"


def test_ai_authoring_returns_reviewable_draft_and_records_usage_only(creator):
    project, version, _ = accepted_source(creator)
    services = creator.app.state.services
    fields = {key: value for key, value in template_body(version).items() if key not in {"source_version_id", "expected_revision"}}
    model = FakeModel(lambda messages, tools: reply(json.dumps(fields, ensure_ascii=False)))
    services.model = model
    response = creator.post(f"/api/projects/{project['id']}/templates/draft", json=dict(
        source_version_id=version["id"], expected_revision=version["revision"]))
    assert response.status_code == 200, response.text
    assert response.json()["draft"]["name"] == fields["name"]
    assert "src/config.js" in response.json()["coverage"]["files_read"]
    assert len(model.requests) == 1 and "forest" in model.requests[0]["messages"][0]["content"]
    assert user_templates(creator) == []
    assert services.storage.game_revision(project["id"]) == version["revision"]
    receipt = UsageLedger(services.storage).list(project["id"])[0]
    assert receipt["purpose"] == "template_draft" and receipt["status"] == "completed"
    assert receipt["source_version_id"] == version["id"] and receipt["prompt_tokens"] == 10


def test_invalid_ai_draft_does_not_save_a_template_or_hide_the_call(creator):
    project, version, _ = accepted_source(creator)
    services = creator.app.state.services
    services.model = FakeModel(lambda messages, tools: reply('{"name":"缺少用途"}'))
    response = creator.post(f"/api/projects/{project['id']}/templates/draft", json=dict(
        source_version_id=version["id"], expected_revision=version["revision"]))
    assert response.status_code == 422
    assert user_templates(creator) == []
    assert UsageLedger(services.storage).list(project["id"])[0]["status"] == "failed"


def test_removing_a_template_keeps_source_and_previously_created_projects(creator):
    project, version, _ = accepted_source(creator)
    template = save_template(creator, project, version)
    copied = creator.post(f"/api/templates/{template['id']}/remix", json={"name": "独立副本"}).json()["project"]
    assert creator.delete(f"/api/templates/{template['id']}").status_code == 204
    assert user_templates(creator) == []
    store = creator.app.state.services.storage
    assert store.game_revision(project["id"]) == version["revision"]
    assert store.game_revision(copied["id"]) == version["revision"]


def test_copy_failure_removes_only_the_new_project(creator, monkeypatch, tmp_path):
    project, version, _ = accepted_source(creator)
    template = save_template(creator, project, version)
    services = creator.app.state.services
    services.settings.update({"creation": {"project_directory": str(tmp_path / "new-games")}})
    original = services.storage.write_game_bytes

    def failed_write(pid, name, content, **kwargs):
        if pid != project["id"]:
            raise OSError("synthetic write failure")
        return original(pid, name, content, **kwargs)

    monkeypatch.setattr(services.storage, "write_game_bytes", failed_write)
    response = creator.post(f"/api/templates/{template['id']}/remix", json={"name": "未完成副本"})
    assert response.status_code == 409
    assert [item["id"] for item in services.storage.list_projects()] == [project["id"]]
    assert not list((tmp_path / "new-games").iterdir())
    assert services.storage.game_revision(project["id"]) == version["revision"]


def test_history_fork_hands_off_chat_context_only_up_to_that_version(creator):
    store = creator.app.state.services.storage
    pid = store.create_project("交接夹具", "web", "2d")["id"]
    store.write_game_file(pid, "index.html", "<!doctype html><title>v1</title>")

    def turn(prompt, summary, finished_at=None, **fields):
        run = dict(id=new_id("run"), project_id=pid, prompt=prompt, summary=summary, status="completed", mode="expert",
                   role="designer", tasks=[], created_at=now(), finished_at=finished_at or now(), **fields)
        store.conversations.bind(run)
        store.save_run(run)
        return run

    first = turn("做一个像素跑酷", "完成跑酷原型", steering=[dict(text="保留键盘操作", status="consumed")])
    version = store.history.capture(pid, kind="run_end", label="跑酷原型", run=first)
    store.write_game_file(pid, "index.html", "<!doctype html><title>v2</title>")
    turn("改成太空主题", "已换成太空主题")

    def forked_context(target):
        response = creator.post(f"/api/projects/{pid}/versions/{target['id']}/fork")
        assert response.status_code == 201, response.text
        child = response.json()["id"]
        chats = store.conversations.list(child)
        assert chats["items"][0]["inherited_from"].startswith("交接夹具 · ")
        assert store.list_runs(child) == []
        return store.conversations.snapshot(child, chats["default_id"])["text"]

    text = forked_context(version)
    assert "像素跑酷" in text and "完成跑酷原型" in text and "保留键盘操作" in text and "跑酷原型" in text
    assert "太空主题" not in text and version["revision"][:12] in text
    # A version without its own run hands off the turns that had finished when it was saved.
    manual = store.history.capture(pid, kind="manual", label="太空版")
    turn("加入 Boss 战", "Boss 已完成", finished_at="2999-01-01T00:00:00.000+00:00")
    text = forked_context(manual)
    assert "像素跑酷" in text and "太空主题" in text and "Boss" not in text
    # The parent's chat is read, never rewritten.
    parent = store.conversations.list(pid)
    assert [item["run_count"] for item in parent["items"]] == [3] and parent["items"][0]["inherited_from"] is None


def test_history_fork_without_chat_history_starts_with_an_empty_chat(creator):
    source, _, _ = accepted_source(creator)
    store = creator.app.state.services.storage
    manual = store.history.capture(source["id"], kind="manual", label="无聊天")
    response = creator.post(f"/api/projects/{source['id']}/versions/{manual['id']}/fork")
    assert response.status_code == 201, response.text
    assert store.conversations.list(response.json()["id"])["items"][0]["inherited_from"] is None
