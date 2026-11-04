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
from scripts.character_workflow_fixture import skinned_fixture
from scripts.serve_canvas_creation_acceptance import fixture_glb

ROOT = Path(__file__).resolve().parents[2]
results, calls = {}, []
STUDIO = False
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
    def __init__(self):
        self.reference_question_asked = False

    async def chat(self, messages, tools=None, **kwargs):
        prompt = json.dumps(messages, ensure_ascii=False)
        stage = next(s["id"] for s in STAGES if f'\\"stage\\": \\"{s["id"]}\\"' in prompt)
        calls.append(stage)
        if STUDIO:
            called = {c["function"]["name"] for m in messages for c in m.get("tool_calls", [])}
            if stage == "references" and not self.reference_question_asked:
                self.reference_question_asked = True
                return ChatResult(content="隔离测试：请确认角色设定。", tool_calls=[ToolCall(id="fixture_question", name="ask_user", arguments=json.dumps(dict(question="本次参考图采用哪种设定？", options=["保留原设定", "稍后修改"]), ensure_ascii=False))], usage={"prompt_tokens": 10, "completion_tokens": 10})
            if stage == "materials" and "blender_rt_do" not in called:
                return ChatResult(content="隔离测试：准备执行 Blender 操作，需要确认。", tool_calls=[ToolCall(id="fixture_edit", name="blender_rt_do", arguments=json.dumps(dict(code="print('Synthetic Blender edit fixture')", timeout_s=30)))], usage={"prompt_tokens": 10, "completion_tokens": 10})
        await asyncio.sleep(5 if STUDIO else .4)
        raw = "\n".join(m.get("content", "") if isinstance(m.get("content"), str) else
                        "\n".join(p.get("text", "") for p in (m.get("content") or []) if isinstance(p, dict)) for m in messages)
        selected = re.search(r'"target_slots":\s*(\[[^\]]+\])', raw)
        result = results[stage]
        if selected:
            targets = json.loads(selected.group(1))
            result = {**result, "outputs": [o for o in result["outputs"] if o["slot"] in targets]}
        return ChatResult(content="【隔离界面测试】提交合成产物，不代表实际模型生成质量。",
            tool_calls=[ToolCall(id="fixture_" + stage, name="submit_character_stage", arguments=json.dumps(result, ensure_ascii=False))],
            usage={"prompt_tokens": 20, "completion_tokens": 20})


@asynccontextmanager
async def lifespan(application):
    async with production_lifespan(application):
        svc = application.state.services
        svc.model = application.state.team._task_worker.model = FixtureModel()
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
        yield


@app.post("/api/acceptance/character/{pid}")
def seed(request: Request, pid: str):
    storage = request.app.state.services.storage
    for i, spec in enumerate(STAGES):
        outputs = []
        for slot in spec["slots"]:
            for index in range(2 if slot["select"] else 1):
                path = storage.new_asset_path(pid, slot["kind"], ".webp" if i == 0 else ".glb", "synthetic_workflow_fixture")
                path.write_bytes((ROOT / "web/public/mascot.webp").read_bytes() if i == 0 else skinned_fixture() if i >= 4 else fixture_glb())
                asset = storage.add_asset(pid, slot["kind"], path, name=f"【合成测试】{slot['label']} {index + 1}", source="isolated_browser_fixture")
                outputs.append(dict(slot=slot["id"], asset_id=asset["id"]))
        working = ""
        if i >= 2:
            working = f"character-studio/synthetic-test/{spec['id']}.blend"
            path = storage.game_dir(pid) / working
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"BLENDER-v420" + b"ISOLATED HEADER FIXTURE ONLY")
        results[spec["id"]] = dict(outputs=outputs, summary="【隔离测试】验证阶段交接、预览、选择与确认；这些是合成产物。", working_file=working,
            limitations=["此测试未调用真实生成服务，不评估角色造型或 Blender 编辑质量。"])
    return dict(results=results, reference_asset_id=results["references"]["outputs"][0]["asset_id"], model_fixture=base64.b64encode(fixture_glb()).decode())


app.router.routes.insert(0, app.router.routes.pop())


@app.get("/api/acceptance/character-calls")
def stats():
    return dict(calls=calls, synthetic=True, studio=studio_calls)


app.router.routes.insert(0, app.router.routes.pop())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", required=True, type=int)
    parser.add_argument("--studio", action="store_true")
    args = parser.parse_args()
    STUDIO = args.studio
    app.router.lifespan_context = lifespan
    uvicorn.run(app, host="127.0.0.1", port=args.port)
