import asyncio
import base64
import io
import json
import shutil
import subprocess
import zipfile
from pathlib import Path

import pytest
from PIL import Image

from ruojing.canvas_api import CanvasDoc, dump
from ruojing.canvas_runtime import compile_design, game_nodes
from ruojing.modeling.gltf import read_glb, write_glb
from ruojing.modeling.vrma import avatar_bone_names, export_vrma
from ruojing.playtesting import PlayScenario, run_scenario
from test_avatar_animations import source_fixture
from test_canvas import creator, node
from test_canvas_workbench import save
from test_page_layout import install, layout


def edge(a, b):
    return {"id": f"{a}_{b}", "from": a, "to": b, "kind": "influence"}


def field(owner, item):
    return {"node_id": owner, "item_id": item}


def runtime_doc():
    return {"nodes": [
        node("game", "game", data={"summary": "测试映射", "save_on": "checkpoint"}),
        node("unrelated", "input", data={"actions": [{"id": "other", "label": "另一个游戏", "key": "Space"}]}),
        node("controls", "input", data={"actions": [{"id": "jump", "label": "跳跃", "key": "Space", "mouse": "right", "touch": True, "gamepad": 0}]}),
        node("stats", "params", data={"items": [{"id": "score", "label": "得分", "value": 0, "runtime": True, "persist": True}]}),
        node("scoreRule", "rule", data={"structure": {"event": {"kind": "input", "input_ref": field("controls", "jump")},
            "actions": [{"id": "inc", "kind": "add", "target_ref": field("stats", "score"), "value": "1"}]}}),
        node("verify", "playtest", data={})],
        "edges": [edge("scoreRule", "game"), edge("game", "verify")]}


def test_export_uses_same_scope_as_package_and_replay_and_preserves_hand_edits(creator):
    store = creator.app.state.services.storage
    pid = store.create_project("画布导出", "web", "2d")["id"]
    url = f"/api/projects/{pid}/canvas"
    doc = runtime_doc()
    rev = save(creator, pid, doc)
    body = {"expected_revision": rev, "game_id": "game"}
    result = creator.post(url + "/runtime/export", json=body)
    assert result.status_code == 200, result.text
    module = store.game_dir(pid) / result.json()["path"]
    original = module.read_bytes()
    assert b"other" not in original.split(b"export const design", 1)[1].splitlines()[0]
    stamp = module.stat().st_mtime_ns
    assert creator.post(url + "/runtime/export", json=body).status_code == 200
    assert module.stat().st_mtime_ns == stamp
    package = creator.post(url + "/design-package", json={**body, "node_ids": ["game", "controls", "scoreRule", "stats"], "prompt": "制作跳跃游戏"})
    assert package.status_code == 200, package.text[:60]
    with zipfile.ZipFile(io.BytesIO(package.content)) as archive:
        assert archive.read(json.loads(archive.read("design.json"))["web_runtime"]) == original
    scenarios = creator.get(url + "/playtests/verify").json()["items"]
    assert [[s["action"] for s in i["scenario"]["steps"]] for i in scenarios] == [["key", "click"], ["touch"]]
    assert all(s["expect"]["path"] == "canvasInputs.controls.jump" for i in scenarios for s in i["scenario"]["steps"])
    module.write_bytes(original + b"// local edit")
    assert creator.post(url + "/runtime/export", json=body).status_code == 409
    assert module.read_bytes() == original + b"// local edit"
    assert creator.post(url + "/runtime/export", json={**body, "expected_revision": "0" * 64}).status_code == 409


def test_drafts_round_trip_and_invalid_dependencies_block_execution(creator):
    store = creator.app.state.services.storage
    pid = store.create_project("规则校验", "web", "2d")["id"]
    url = f"/api/projects/{pid}/canvas"
    doc = runtime_doc()
    with pytest.raises(ValueError):
        CanvasDoc.model_validate({"nodes": [node("bad", "params", data={"items": [
            {"id": "bad", "label": "无效", "value": 0, "persist": True}]})]})
    rule = doc["nodes"][4]["data"]["structure"]
    rule["else_actions"] = [{"id": "loop", "kind": "chain", "rule_id": "scoreRule", "delay_ms": 2}]
    rev = save(creator, pid, doc)
    response = creator.post(url + "/runtime/export", json={"game_id": "game", "expected_revision": rev})
    assert response.status_code == 422 and "循环" in response.text
    assert creator.post(url + "/compile", json={"node_ids": ["scoreRule"]}).status_code == 422
    rule["else_actions"] = [{"id": "static", "kind": "set", "target_ref": field("stats", "score"), "value": "0"}]
    doc["nodes"][3]["data"]["items"][0].update(runtime=False, persist=False)
    normalized = dump(CanvasDoc.model_validate(doc))
    with pytest.raises(ValueError, match="静态配置"):
        compile_design(game_nodes(normalized, "game"), normalized["edges"], "game", pid)
    rule["else_actions"] = []
    doc["nodes"][3]["data"]["items"][0]["runtime"] = True
    doc["edges"].append(edge("unrelated", "game"))
    normalized = dump(CanvasDoc.model_validate(doc))
    with pytest.raises(ValueError, match="同时用于"):
        compile_design(game_nodes(normalized, "game"), normalized["edges"], "game", pid)


def test_existing_only_clears_detached_design_without_creating_files_for_other_games(creator):
    store = creator.app.state.services.storage
    pid = store.create_project("运行时更新", "web", "2d")["id"]
    url = f"/api/projects/{pid}/canvas/runtime/export"
    doc = runtime_doc()
    doc["nodes"].append(node("plain", "game", data={"summary": "普通游戏"}))
    body = {"game_id": "game", "expected_revision": save(creator, pid, doc)}
    assert creator.post(url, json={**body, "game_id": "absent", "existing_only": True}).status_code == 422
    assert creator.post(url, json={**body, "game_id": "plain", "existing_only": True}).json() == {"path": None}
    assert not (store.game_dir(pid) / "ruojing-runtime").exists()
    result = creator.post(url, json=body)
    assert result.status_code == 200, result.text
    path = result.json()["path"]
    module = store.game_dir(pid) / path
    original = module.read_bytes()
    doc["nodes"][0]["data"].pop("save_on")
    doc["edges"] = [edge("game", "verify")]
    body.update(expected_revision=save(creator, pid, doc), existing_only=True)
    assert creator.post(url, json=body).json() == {"path": path}
    assert module.read_bytes() != original
    line = module.read_text("utf-8").splitlines()[1]
    design = json.loads(json.loads(line.removeprefix("export const design = JSON.parse(").removesuffix(");")))
    assert design["controls"] == [] and design["rules"] == {} and design["fields"] == []


def test_model_animation_packages_linked_vrma_once(creator):
    store = creator.app.state.services.storage
    pid = store.create_project("动作文件打包", "web", "3d")["id"]
    _, vrm = source_fixture()
    motion_data, _ = export_vrma(vrm, avatar_bone_names(vrm), "walk")
    gltf, binary = read_glb(motion_data)
    gltf["animations"].append({**gltf["animations"][0], "name": "walk alternate"})
    motion_data = write_glb(gltf, binary)

    def upload(name, data):
        response = creator.post(f"/api/projects/{pid}/uploads", json={"name": name, "data": base64.b64encode(data).decode()})
        assert response.status_code == 200, response.text
        return response.json()

    model = upload("avatar.vrm", vrm)["id"]
    asset = upload("walk.vrma", motion_data)
    motion = asset["id"]
    assert [c["name"] for c in asset["meta"]["vrma"]["clips"]] == ["walk", "walk alternate"]
    doc = runtime_doc()
    doc["nodes"] += [node("avatar", "model3d", data={"asset_id": model}), node("anim", "animation", data={
        "states": [{"id": "idle", "name": "待机", "motion_asset_id": motion},
                   {"id": "jump", "name": "起跳", "motion_asset_id": motion, "motion_clip_index": 1}],
        "transitions": [{"from_state": "idle", "to_state": "jump", "input_ref": field("controls", "jump")}]})]
    doc["edges"] += [edge("avatar", "anim"), edge("anim", "game")]
    rev = save(creator, pid, doc)
    url = f"/api/projects/{pid}/canvas"
    response = creator.post(url + "/design-package", json={"game_id": "game", "expected_revision": rev, "node_ids": [
        "game", "avatar", "anim", "stats", "controls", "scoreRule"], "prompt": "播放角色动作"})
    assert response.status_code == 200, response.text[:60]
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        assets = json.loads(archive.read("design.json"))["assets"]
        assert {a["id"] for a in assets} == {model, motion}
        assert len(assets) == 2
        assert archive.read(next(a["file"] for a in assets if a["id"] == motion)) == motion_data
    states = doc["nodes"][-1]["data"]["states"]
    states[1]["motion_clip_index"] = 2
    invalid = creator.post(url + "/runtime/export", json={"game_id": "game", "expected_revision": save(creator, pid, doc)})
    assert invalid.status_code == 422 and "片段不存在" in invalid.text
    states[1]["motion_clip_index"] = 1
    rev = save(creator, pid, doc)
    store.asset_path(pid, store.get_asset(pid, motion)).unlink()
    assert creator.post(url + "/runtime/export", json={"game_id": "game", "expected_revision": rev}).status_code == 422


def test_dialogue_template_real_page_callbacks_replay_and_reload(creator, tmp_path):
    """Exercise the exact built-in graph, generated page, actual app component and physical CDP input."""
    pid, store = install(creator, "mini-game-lobby")
    browser = creator.app.state.services.engine_for(store.get_project(pid)).browser()
    if not browser or not shutil.which("node"):
        pytest.skip("需要 Chromium 浏览器和支持 TypeScript 的 Node")
    web = Path(__file__).resolve().parents[2] / "web"
    script = "import {dialogueTemplate} from './src/canvas-dialogue.ts'; process.stdout.write(JSON.stringify(dialogueTemplate()));"
    doc = json.loads(subprocess.check_output(["node", "--input-type=module", "-e", script], cwd=web))
    path = store.new_asset_path(pid, "image", ".png")
    Image.new("RGB", (16, 8), "#48a090").save(path)
    image = store.add_asset(pid, "image", path, name="待机与回应", source="test")
    page = layout(params={"title": {"$ref": field("dialogue", "line")}, "onStart": {"$rule": "askRule"}})
    doc["nodes"] += [node("page", "page", data=page), node("strip", "image", data={"asset_id": image["id"]}),
                     node("pointer", "input", data={"actions": [{"id": "inspect", "label": "查看渡口", "mouse": "right"}]}),
                     node("anim", "animation", data={"columns": 2, "states": [{"id": "idle", "name": "待机"},
                       {"id": "reply", "name": "回应", "first_frame": 1}], "transitions": [
                       {"from_state": "idle", "to_state": "reply", "input_ref": field("choices", "ask")},
                       {"from_state": "reply", "to_state": "idle", "condition": {"field_ref": field("dialogue", "asked"), "value": "true"}}]})]
    # Give the rule chain an observable delay, keeping the actual template's dialogue intact.
    next(n for n in doc["nodes"] if n["id"] == "askRule")["data"]["structure"]["actions"][-1]["delay_ms"] = 20
    doc["edges"] += [edge("page", "story"), edge("strip", "anim"), edge("anim", "story"), edge("pointer", "story")]
    rev = save(creator, pid, doc)
    url = f"/api/projects/{pid}"
    exported = creator.post(url + "/canvas/runtime/export", json={"expected_revision": rev, "game_id": "story"})
    assert exported.status_code == 200, exported.text
    page_export = creator.post(url + "/pages/export", json={"layout": page})
    assert page_export.status_code == 200, page_export.text
    root = store.game_dir(pid)
    html = """<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width, initial-scale=1">
<style>body{margin:0}#page{height:65vh}#controls{display:flex;gap:8px}button{min-height:44px}</style>
<div id="page"></div><nav id="controls"></nav><button id="reload">重新载入</button>
<script>window.__ruojingReady=false</script><script type="module">
import {createCanvasRuntime} from './RUNTIME';
import {mountPage} from './PAGE';
const history=[];
const runtime=createCanvasRuntime({onAnimation:(_,s)=>history.push(s.id)});
const mounted=mountPage(document.querySelector('#page'), {}, runtime);
runtime.mountInputs(document.querySelector('#page'),document.querySelector('#controls'));
window.__ruojingInspect=()=>({...runtime.inspect(),transitions:history.join(',')});
document.querySelector('#reload').onclick=()=>location.reload();
window.addEventListener('pagehide',()=>{mounted.destroy();runtime.destroy()});
window.__ruojingReady=true;
</script>"""
    store.write_game_file(pid, "index.html", html.replace("RUNTIME", exported.json()["path"]).replace("PAGE", page_export.json()["path"]))
    scenarios = creator.get(url + "/canvas/playtests/verify").json()["items"]
    assert len(scenarios) == 2
    def see(label, value, **step):
        return {"action": "inspect", **step, "label": label, "expect": {"area": "progress", "source": "text", "operator": "contains", "value": value}}
    for item in scenarios:
        scenario = item["scenario"]
        first, leave, *other_controls = scenario["steps"]
        assert [s["button"] for s in other_controls] == (["right"] if scenario["device"] == "desktop" else [])
        click = "touch" if scenario["device"] == "mobile" else "click"
        scenario["steps"] = [first, see("首次询问", "沿着芦苇走"),
            {"action": "inspect", "label": "输入切换后由属性转换", "expect": {"area": "feedback", "path": "transitions", "value": "reply,idle"}},
            leave, see("告别回应", "一路平安"), see("刷新保留台词", "一路平安", action=click, selector="#reload"),
            see("页面回调听到再次询问", "还记得那盏灯吗", action=click, selector=".mini-lobby__start"), *other_controls]
        result = asyncio.run(run_scenario(browser, root, tmp_path / scenario["device"], PlayScenario.model_validate(scenario)))
        assert result["ok"], (result["errors"], result["checks"])
        assert all(c["passed"] for c in result["checks"])
