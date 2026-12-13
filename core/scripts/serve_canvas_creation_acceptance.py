"""Isolated UI fixture: scripted text, existing project art, and a synthetic animated GLB. No paid calls."""
import argparse
import asyncio
import json
import math
import struct
import sys
from contextlib import asynccontextmanager
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import uvicorn
from fastapi import APIRouter, Request, HTTPException
from ruojing.app import lifespan as production_lifespan
from ruojing.canvas_api import CanvasDoc, dump
from ruojing.canvas_generation import generation_input
from ruojing.canvas_media import GenerationInput
from ruojing.llm import ChatResult
from ruojing.modeling.gltf import write_glb
from ruojing.operations import OperationError
from ruojing.storage import _write_json, now

ROOT = Path(__file__).resolve().parents[2]
calls = {"text": 0, "image": 0, "model3d": 0}
workflow_fixtures = {}
fixture_routes = APIRouter()


def fixture_glb():
    """A small geometric robot with an animation, solely for checking the GLB viewer."""
    positions, normals, indices = [], [], []
    faces = [((0, 0, 1), [(-1,-1,1),(1,-1,1),(1,1,1),(-1,1,1)]),
             ((0, 0, -1), [(1,-1,-1),(-1,-1,-1),(-1,1,-1),(1,1,-1)]),
             ((1, 0, 0), [(1,-1,1),(1,-1,-1),(1,1,-1),(1,1,1)]),
             ((-1, 0, 0), [(-1,-1,-1),(-1,-1,1),(-1,1,1),(-1,1,-1)]),
             ((0, 1, 0), [(-1,1,1),(1,1,1),(1,1,-1),(-1,1,-1)]),
             ((0, -1, 0), [(-1,-1,-1),(1,-1,-1),(1,-1,1),(-1,-1,1)])]
    for normal, corners in faces:
        start = len(positions) // 3
        positions.extend(value / 2 for corner in corners for value in corner)
        normals.extend(normal * 4)
        indices.extend(start + index for index in (0, 1, 2, 0, 2, 3))
    binary = bytearray()
    views, accessors = [], []

    def accessor(values, format, kind, components, minimum=None, maximum=None):
        while len(binary) % 4:
            binary.append(0)
        offset = len(binary)
        binary.extend(struct.pack('<' + format * len(values), *values))
        views.append(dict(buffer=0, byteOffset=offset, byteLength=len(binary) - offset))
        value = dict(bufferView=len(views) - 1, componentType=5126 if format == 'f' else 5123, count=len(values) // components, type=kind)
        if minimum is not None:
            value.update(min=minimum, max=maximum)
        accessors.append(value)
        return len(accessors) - 1

    position = accessor(positions, 'f', 'VEC3', 3, [-.5] * 3, [.5] * 3)
    normal = accessor(normals, 'f', 'VEC3', 3)
    index = accessor(indices, 'H', 'SCALAR', 1)
    times = accessor([0., 1., 2.], 'f', 'SCALAR', 1, [0.], [2.])
    rotations = accessor([0.,0.,0.,1., 0.,math.sin(.3),0.,math.cos(.3), 0.,0.,0.,1.], 'f', 'VEC4', 4)
    parts = [(0, [0,1.25,0], [.85,.95,.55]), (0,[0,2.05,0],[1.05,.65,.65]),
             (1,[0,2.08,.36],[.84,.25,.07]), (2,[-.25,.45,0],[.23,.7,.25]),
             (2,[.25,.45,0],[.23,.7,.25]), (2,[-.65,1.2,0],[.22,.8,.3]),
             (2,[.65,1.2,0],[.22,.8,.3]), (2,[0,2.52,0],[.08,.32,.08]),
             (3,[-.2,2.08,.41],[.1,.1,.04]), (3,[.2,2.08,.41],[.1,.1,.04])]
    return write_glb(dict(asset={"version": "2.0", "generator": "RuoJing isolated UI test fixture"},
        scene=0, scenes=[{"nodes": [0]}], nodes=[{"name": "Synthetic test robot", "children": list(range(1, len(parts) + 1))},
            *[{"mesh": mesh, "translation": translation, "scale": scale} for mesh, translation, scale in parts]],
        meshes=[{"primitives": [{"attributes": {"POSITION": position, "NORMAL": normal}, "indices": index, "material": i}]} for i in range(4)],
        materials=[{"pbrMetallicRoughness": {"baseColorFactor": color, "metallicFactor": .25, "roughnessFactor": .35}} for color in
            ([.49,.36,.73,1], [.05,.06,.11,1], [.4,.46,.6,1], [.24,.87,.87,1])],
        buffers=[{"byteLength": len(binary)}], bufferViews=views, accessors=accessors,
        animations=[{"name": "测试动画 · 摇摆", "samplers": [{"input": times, "output": rotations, "interpolation": "LINEAR"}],
                     "channels": [{"sampler": 0, "target": {"node": 0, "path": "rotation"}}]}]), bytes(binary))


class FixtureModel:
    def __init__(self, service):
        self.service = service

    async def chat(self, *args, **kwargs):
        messages = args[0] if args else kwargs.get("messages", [])
        prompt = messages[-1]["content"] if messages else ""
        if "一个已有游戏整理成" in prompt:
            return ChatResult(content="{}", tool_calls=[], usage={})
        if "当前画布（只读参考）：" in prompt:
            reply = {"summary": "先确定玩家的目标，再决定触发条件。", "new_nodes": []}
            if "请新增计分规则" in prompt:
                reply["new_nodes"] = [{"type": "rule", "name": "验收计分规则", "data": {"when": "拾取物品", "then": "分数增加 1"}}]
            return ChatResult(content=json.dumps(reply, ensure_ascii=False), tool_calls=[], usage={})
        if "选中的节点（JSON）：" in prompt:
            selected, _ = json.JSONDecoder().raw_decode(prompt.split("选中的节点（JSON）：", 1)[1].lstrip())
            node = selected[0]
            project = next((item for item in self.service.storage.list_projects()
                            if f"游戏：{item['name']}（" in prompt), None)
            fixture = workflow_fixtures.get(project["id"], {}) if project else {}
            behavior = fixture.get("assist_behaviors", {}).get(node["name"], {})
            await asyncio.sleep(behavior.get("delay_ms", 0) / 1000)
            if behavior.get("failures", 0):
                behavior["failures"] -= 1
                raise TimeoutError("隔离验收：本节点按测试场景暂时失败，可单独重试。")
            if node["type"] == "params":
                items = node["data"].get("items", [])
                patch = {"items": [
                    {**item, "value": 1} if item.get("key") == "glide_range" and "每次最多滑一格" in prompt else item
                    for item in items
                ]}
            elif node["type"] == "entity":
                patch = {"character": {"identity": "领航员"}}
            else:
                patch = {"when": "持有两把钥匙"}
            reply = {"changes": [{"id": selected[0]["id"], "data": patch}]}
            return ChatResult(content=json.dumps(reply, ensure_ascii=False), tool_calls=[], usage={})
        calls["text"] += 1
        await asyncio.sleep(.2)
        return ChatResult(content="【界面验收测试文本】一个紫色的几何机器人，柔和的工作室灯光，简洁背景。此内容用于验证节点流转。", tool_calls=[], usage={"prompt_tokens": 20, "completion_tokens": 30})


@asynccontextmanager
async def lifespan(application):
    async with production_lifespan(application):
        svc = application.state.services
        svc.model = FixtureModel(svc)
        if getattr(application.state, "hold_runs", False):
            async def hold(_):
                await asyncio.Event().wait()
            application.state.team._execute = hold
        svc.settings.update({"llm": {"api_key": "isolated-ui-fixture"},
            "image": {"default": "openai", "openai": {"api_key": "isolated-ui-fixture"}},
            "model3d": {"default": "tripo", "tripo": {"api_key": "isolated-ui-fixture"}}})

        async def image(pid, prompt, **kwargs):
            calls["image"] += 1
            fixture = workflow_fixtures.get(pid, {})
            await asyncio.sleep(fixture.get("delay_ms", 300) / 1000)
            if fixture.get("image_failures", 0):
                fixture["image_failures"] -= 1
                raise OperationError("隔离验收：本次图片生成按测试场景失败，可重试。")
            target = svc.storage.new_asset_path(pid, "image", ".webp", "ui_fixture_reference")
            target.write_bytes((ROOT / "web/public/mascot.webp").read_bytes())
            return [svc.storage.add_asset(pid, "image", target, name="验收参考图（项目现有素材）", source="ui_fixture", prompt=prompt)]

        async def model(pid, **kwargs):
            calls["model3d"] += 1
            await asyncio.sleep(.3)
            target = svc.storage.new_asset_path(pid, "model", ".glb", "synthetic_test_robot")
            target.write_bytes(fixture_glb())
            return svc.storage.add_asset(pid, "model", target, name=f"合成验收模型 {calls['model3d']}", source="ui_fixture")

        svc.generate_image, svc.generate_model = image, model
        yield


@fixture_routes.get("/api/acceptance/canvas-creation")
async def fixture_calls():
    return {"isolated_fixture": True, "calls": calls}


@fixture_routes.post("/api/acceptance/canvas-publication")
async def fixture_publication(request: Request):
    svc = request.app.state.services
    body = await request.json()
    pid, heal = body["pid"], int(body["heal"])
    world = {"characters": [{"id": "hero", "name": "药师", "hp": 10}],
             "items": [{"id": "potion", "name": "药水", "heal": heal}],
             "levels": [{"id": "garden", "name": "药园", "items": ["potion"], "characters": ["hero"]}],
             "params": {"target": 30}}
    svc.storage.write_game_file(pid, "world.json", json.dumps(world, ensure_ascii=False))
    svc.storage.write_game_file(pid, "index.html", """<!doctype html><meta charset="utf-8"><button>喝药水</button>
<output></output><script type="module">const w = await (await fetch('./world.json')).json();
let hp = w.characters[0].hp; document.querySelector('button').onclick = () => {
  hp += w.items[0].heal; document.querySelector('output').value = hp >= w.params.target ? w.levels[0].name + '通关' : hp;
};</script>""")
    run = {"id": "run_canvasfixture", "project_id": pid, "status": "completed"}
    version = svc.storage.history.capture(pid, kind="run_end", label="药园试玩", run=run)
    svc.bus.publish("project.version", pid, svc.storage.history.public(version))
    return {"revision": version["revision"]}


@fixture_routes.post("/api/acceptance/canvas-workflow")
async def fixture_workflow_behavior(request: Request):
    body = await request.json()
    request.app.state.services.storage.get_project(body["pid"])
    workflow_fixtures[body["pid"]] = {"delay_ms": min(3000, max(0, int(body.get("delay_ms", 300)))),
                                      "image_failures": min(2, max(0, int(body.get("image_failures", 0)))),
                                      "assist_behaviors": {
                                          str(name)[:40]: {
                                              "delay_ms": min(5000, max(0, int(behavior.get("delay_ms", 0)))),
                                              "failures": min(2, max(0, int(behavior.get("failures", 0)))),
                                          }
                                          for name, behavior in body.get("assist_behaviors", {}).items()
                                          if isinstance(name, str) and isinstance(behavior, dict)
                                      }}
    return {"isolated_fixture": True}


@fixture_routes.post("/api/acceptance/canvas-media-benchmark")
async def fixture_media_benchmark(request: Request):
    """Seed explicitly synthetic mixed media and completed jobs, never live providers."""
    from PIL import Image, ImageDraw

    body = await request.json()
    count, pid = body["count"], body["pid"]
    if count not in {100, 200, 400}:
        raise HTTPException(400, "Unsupported benchmark size")
    storage = request.app.state.services.storage
    video_asset = storage.get_asset(pid, body["video_asset_id"])
    pictures = []
    for index in range(8):
        target = storage.new_asset_path(pid, "image", ".png", "isolated_benchmark")
        image = Image.new("RGB", (320, 200), (30 + index * 13, 45, 90 + index * 12))
        ImageDraw.Draw(image).text((18, 80), f"ISOLATED MEDIA FIXTURE {index}", fill="white")
        image.save(target)
        pictures.append(target)
    model = storage.new_asset_path(pid, "model", ".glb", "isolated_benchmark")
    model.write_bytes(fixture_glb())
    nodes, edges = [], []
    # Seed this isolated dataset in bulk: hundreds of rapid replacements of
    # assets.json can collide with Windows file indexing during setup.
    fixture_assets = {asset["id"]: asset for asset in storage.list_assets(pid)}
    for index in range(count):
        kind = ["text", "image", "video", "model3d", "rule"][index % 5]
        nid = f"media{index}"
        data = {"prompt": "Isolated benchmark input", "output_text": ""}
        if kind == "rule":
            data = {"when": "收集测试道具", "then": "增加测试分数", "enabled": True}
        elif kind == "text":
            data["output_text"] = "Clearly labeled synthetic benchmark text. " * 8
        else:
            asset_kind = "model" if kind == "model3d" else kind
            target = model if kind == "model3d" else storage.asset_path(pid, video_asset) if kind == "video" else pictures[index % 8]
            asset = dict(id=f"ast_benchmark_{index}", kind=asset_kind, name=f"Isolated {kind} {index}",
                path=target.resolve().relative_to(storage.project_dir(pid).resolve()).as_posix(),
                url=storage.url(pid, target), preview_url=None, source="benchmark_fixture", prompt="",
                meta={"synthetic_fixture": True}, created_at=now())
            fixture_assets[asset["id"]] = asset
            data.update(asset_id=asset["id"], candidates=[asset["id"]])
        if kind != "rule":
            data.update(job_id=f"gen_benchmark_{index}", applied_job_id=f"gen_benchmark_{index}")
        nodes.append(dict(id=nid, type=kind, name=f"测试{kind} {index}", x=(index % 20) * 380,
                          y=(index // 20) * 650, data=data))
        if index % 5 in {1, 2, 3}:
            source = index - 1 if index % 5 in {1, 2} else index - 2
            edges.append(dict(id=f"edge{index}", **{"from": f"media{source}", "to": nid}, kind="influence"))
    _write_json(storage.project_dir(pid) / "assets.json", list(fixture_assets.values()))
    doc = dump(CanvasDoc.model_validate(dict(nodes=nodes, edges=edges, viewport=dict(x=80, y=90, zoom=.65))))
    for node in doc["nodes"]:
        if node["type"] == "rule":
            continue
        snapshot = generation_input(storage, pid, doc, node)
        inputs = GenerationInput(type=node["type"], prompt=snapshot["prompt"], images=snapshot["images"], provider="",
                                 size=node["data"].get("size"), seconds=node["data"].get("seconds"), mode=node["data"].get("mode")).model_dump()
        assets = []
        if node["type"] == "text":
            node["data"]["result_input"] = inputs
        else:
            asset = fixture_assets[node["data"]["asset_id"]]
            asset["meta"]["canvas_generation_input"] = inputs
            assets = [asset]
        request.app.state.canvas_generations._save(pid, dict(id=node["data"]["job_id"], node_id=node["id"], type=node["type"],
            status="completed", created_at=now(), created_ns=0, assets=assets, text=node["data"]["output_text"], error="", input=inputs, previous_job_id=None))
    _write_json(storage.project_dir(pid) / "assets.json", list(fixture_assets.values()))
    _write_json(storage.project_dir(pid) / "canvas.json", doc)
    return {"synthetic_fixture": True, "nodes": count, "edges": len(edges)}


if __name__ == "__main__":
    from ruojing.app import app

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", required=True, type=int)
    parser.add_argument("--hold-runs", action="store_true", help="Hold game creation before expert execution")
    args = parser.parse_args()
    app.state.hold_runs = args.hold_runs
    # The isolated server's routes must precede the creator's static mount.
    app.router.routes[:0] = fixture_routes.routes
    app.router.lifespan_context = lifespan
    uvicorn.run(app, host="127.0.0.1", port=args.port)
