"""Isolated browser fixture for character workflows. Never invokes remote paid providers."""
import argparse
import asyncio
import base64
import io
import json
import re
import sys
from contextlib import asynccontextmanager
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import uvicorn
from fastapi import Request
from ruojing.app import app, lifespan as production_lifespan
from ruojing.character_stages import STAGES
from ruojing.llm import ChatResult, ToolCall
from scripts.character_workflow_fixture import skinned_fixture, static_part_fixture
from scripts.serve_canvas_creation_acceptance import fixture_glb

ROOT = Path(__file__).resolve().parents[2]
results, calls = {}, []
STUDIO = False
NO_BLENDER = False
FIXTURE_PID = None
studio_calls = {"edit": 0, "frame": 0, "launch": 0}


class StudioBridge:
    base_url = "http://synthetic-studio-bridge"
    revision = 0
    async def doctor(self):
        return dict(summary="隔离测试 Blender 连接就绪", protocol="fixture", ping_ms=1)
    async def scene_state(self):
        return dict(schema=1, session="synthetic-studio", scene="fixture", revision=self.revision, file_generation=0, mode="OBJECT", scope="local_gui_events")
    async def capture_evidence(self, **kwargs):
        from PIL import Image
        studio_calls["frame"] += 1
        output = io.BytesIO()
        with Image.open(ROOT / "web/public/mascot.webp") as picture:
            picture.save(output, format="PNG")
        return output.getvalue(), {"synthetic_fixture": True}
    async def act(self, code, **kwargs):
        studio_calls["edit"] += 1
        self.revision += 1
        return dict(ok=True, stdout="Synthetic Blender operation completed; no real scene edited.")


class FixtureModel:
    def __init__(self, services):
        self.reference_question_asked = False
        self.services = services

    async def chat(self, messages, tools=None, **kwargs):
        from ruojing.character_workflow import CharacterWorkflows, active_version, next_stage
        state = CharacterWorkflows(self.services).read(FIXTURE_PID, "character")
        phase = next_stage(active_version(state))
        stage = phase["id"]
        calls.append(stage)
        if STUDIO:
            called = {c["function"]["name"] for m in messages for c in m.get("tool_calls", [])}
            if stage == "references" and not self.reference_question_asked:
                self.reference_question_asked = True
                return ChatResult(content="隔离测试：请确认角色设定。", tool_calls=[ToolCall(id="fixture_question", name="ask_user", arguments=json.dumps(dict(question="本次参考图采用哪种设定？", options=["保留原设定", "稍后修改"]), ensure_ascii=False))], usage={"prompt_tokens": 10, "completion_tokens": 10})
            if stage == "materials" and "blender_rt_do" not in called:
                return ChatResult(content="隔离测试：准备执行 Blender 操作，需要确认。", tool_calls=[ToolCall(id="fixture_edit", name="blender_rt_do", arguments=json.dumps(dict(code="print('Synthetic Blender edit fixture')", timeout_s=30)))], usage={"prompt_tokens": 10, "completion_tokens": 10})
        await asyncio.sleep(5 if STUDIO else .4)
        result = results[stage]
        if targets := phase["attempts"][-1].get("target_slots"):
            result = {**result, "outputs": [o for o in result["outputs"] if o["slot"] in targets]}
        return ChatResult(content="【隔离界面测试】提交合成产物，不代表实际模型生成质量。",
            tool_calls=[ToolCall(id="fixture_" + stage, name="submit_character_stage", arguments=json.dumps(result, ensure_ascii=False))],
            usage={"prompt_tokens": 20, "completion_tokens": 20})


@asynccontextmanager
async def lifespan(application):
    async with production_lifespan(application):
        svc = application.state.services
        svc.model = application.state.team._task_worker.model = FixtureModel(svc)
        svc.settings.update({"llm": {"api_key": "isolated-fixture-only"}, "image": {"openai": {"api_key": "isolated-fixture-only"}}, "model3d": {"default": "tripo", "tripo": {"api_key": "isolated-fixture-only"}}})
        original_call = svc.blender.call
        svc.blender.executable = lambda: "isolated-fixture-blender"
        async def check(operation, **kwargs):
            if operation == "character_validate":
                return dict(status="passed", checks=[dict(id="synthetic_adapter", title="隔离测试检查回执", status="passed",
                    detail="仅验证检查与确认的界面流程；实际 Blender 另由 verify_character_editing.py 验证")],
                    warnings=["合成测试数据，不代表角色外观质量"], scope="Isolated UI fixture")
            return await original_call(operation, **kwargs)
        svc.blender.call = check
        if STUDIO:
            from ruojing import capability_api
            bridge = StudioBridge()
            svc.scene_observer.client_factory = lambda: bridge
            capability_api.BlenderRT = lambda: bridge
            svc.blender.executable = lambda: "isolated-fixture-blender"
            svc.library.toggle_blender_rt(True, svc.library.blender_rt()["version"])
            async def launch(**kwargs):
                studio_calls["launch"] += 1
                return dict(summary="隔离测试 Blender 已连接", protocol="fixture", ping_ms=1, launched=False, pid=None)
            svc.blender_gui.start = launch
        if NO_BLENDER:
            svc.blender.executable = lambda: None
            async def forbidden_blender(*args, **kwargs):
                raise AssertionError("This browser route must not invoke Blender")
            svc.blender.call = forbidden_blender
        yield


@app.post("/api/acceptance/character/{pid}")
def seed(request: Request, pid: str):
    global FIXTURE_PID
    FIXTURE_PID = pid
    storage = request.app.state.services.storage
    portable = skinned_fixture()
    if NO_BLENDER:
        from ruojing.modeling.glb_measurement import Geometry
        from ruojing.modeling.gltf import read_glb, write_glb
        bounds = Geometry(portable).measure()
        doc, binary = read_glb(portable)
        edited_height = 1.85
        scale = edited_height / bounds["dimensions_m"][1]
        doc["nodes"][0].update(scale=[scale]*3, translation=[0, -bounds["min_m"][1]*scale, 0])
        portable = write_glb(doc, binary)
    for i, spec in enumerate(STAGES):
        if NO_BLENDER and spec["id"] in {"materials", "proportions"}:
            continue
        outputs = []
        for slot in spec["slots"]:
            for index in range(2 if slot["select"] else 1):
                path = storage.new_asset_path(pid, slot["kind"], ".webp" if i == 0 else ".glb", "synthetic_workflow_fixture")
                if NO_BLENDER and i == 1:
                    path.write_bytes(static_part_fixture(slot["id"], index))
                else:
                    path.write_bytes((ROOT / "web/public/mascot.webp").read_bytes() if i == 0 else portable if i >= 4 else fixture_glb())
                asset = storage.add_asset(pid, slot["kind"], path, name=f"【合成测试】{slot['label']} {index + 1}", source="isolated_browser_fixture")
                outputs.append(dict(slot=slot["id"], asset_id=asset["id"]))
        working = ""
        if i >= 2 and not NO_BLENDER:
            working = f"character-studio/synthetic-test/{spec['id']}.blend"
            path = storage.game_dir(pid) / working
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"BLENDER-v420" + b"ISOLATED HEADER FIXTURE ONLY")
        results[spec["id"]] = dict(outputs=outputs, summary="【隔离测试】验证阶段交接、预览、选择与确认；这些是合成产物。", working_file=working,
            limitations=["此测试未调用真实生成服务，不评估角色造型或 Blender 编辑质量。"])
        if NO_BLENDER:
            results[spec["id"]]["tool"] = "other"
    response = dict(results=results, reference_asset_id=results["references"]["outputs"][0]["asset_id"], model_fixture=base64.b64encode(fixture_glb()).decode(),
                    portable_model_fixture=base64.b64encode(portable).decode(), edited_height_m=edited_height if NO_BLENDER else None)
    if NO_BLENDER:
        # 模拟引擎导出常见错误：厘米单位、Z 向上、动作名不标准。几何、蒙皮和关键帧与 portable 相同。
        doc, binary = read_glb(portable)
        for animation, name in zip(doc["animations"], ("Take 001", "Walking")):
            animation["name"] = name
        doc["nodes"].append(dict(name="EngineExportRoot", children=list(doc["scenes"][0]["nodes"]), scale=[100]*3, rotation=[2**-.5, 0, 0, 2**-.5]))
        doc["scenes"][0]["nodes"] = [len(doc["nodes"]) - 1]
        response["broken_export_fixture"] = base64.b64encode(write_glb(doc, binary)).decode()
    return response


app.router.routes.insert(0, app.router.routes.pop())


@app.get("/api/acceptance/character-calls")
def stats():
    return dict(calls=calls, synthetic=True, studio=studio_calls)


app.router.routes.insert(0, app.router.routes.pop())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", required=True, type=int)
    parser.add_argument("--studio", action="store_true")
    parser.add_argument("--without-blender", action="store_true")
    args = parser.parse_args()
    STUDIO = args.studio
    NO_BLENDER = args.without_blender
    app.router.lifespan_context = lifespan
    uvicorn.run(app, host="127.0.0.1", port=args.port)
