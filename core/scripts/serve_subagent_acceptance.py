"""Serve the real UI with an isolated, completed scripted delegation run."""
import argparse
import asyncio
import json
import sys
from contextlib import asynccontextmanager
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import uvicorn
from ruojing.app import app
from ruojing.always_on import AlwaysOn
from ruojing.canvas_generation import CanvasGenerationJobs
from ruojing.canvas_workflows import CanvasWorkflows
from ruojing.llm import ChatResult, ToolCall
from ruojing.runtime.team import Team
from ruojing.security import Access
from ruojing.services import Services

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--output", required=True, type=Path)
parser.add_argument("--port", required=True, type=int)
args = parser.parse_args()
args.output.mkdir(parents=True, exist_ok=False)


class Model:
    async def chat(self, messages, tools=None, **kwargs):
        outputs = [message for message in messages if message["role"] == "tool"]
        calls, text = [], "父专家已收到证据，未修改工程。"
        if "# 只读子代理" in messages[0]["content"]:
            if not outputs:
                calls = [ToolCall(id="read", name="read_file", arguments='{"path":"logic.js"}')]
            else:
                text = "logic.js 的 scoreIncrement 为 7 [r1 read_file]。此结果来自只读代码检查，未进行试玩。"
        elif tools and not outputs:
            calls = [ToolCall(id="delegate", name="delegate_task", arguments=json.dumps({
                "title": "定位计分逻辑", "context_mode": "snapshot",
                "instructions": "读取 logic.js，返回计分数值和文件位置，不修改工程。"}, ensure_ascii=False))]
        if kwargs.get("on_delta") and text:
            kwargs["on_delta"](text)
        return ChatResult(content=text, tool_calls=calls, usage={"prompt_tokens": 10, "completion_tokens": 5})


@asynccontextmanager
async def lifespan(application):
    application.state.access = Access()
    svc = Services.create(args.output, model=Model())
    team = Team(svc)
    application.state.services, application.state.team = svc, team
    application.state.gateway = team.gateway
    application.state.always_on = AlwaysOn(svc, team.gateway)
    application.state.canvas_generations = CanvasGenerationJobs(svc)
    application.state.canvas_workflows = CanvasWorkflows(svc, application.state.canvas_generations)
    project = svc.storage.create_project("子代理界面验收（模拟模型）", "web", "2d")
    svc.ensure_scaffold(project["id"])
    svc.storage.write_game_file(project["id"], "logic.js", "export const scoreIncrement = 7;\n")
    canvas = {"nodes": [
        {"id": "points", "type": "params", "name": "计分逻辑", "x": 0, "y": 0, "data": {"items": [
            {"id": "increment", "label": "每次加分", "value": 7,
             "binding": {"file": "logic.js", "anchor": "const scoreIncrement = 7"}}]}},
        {"id": "hud", "type": "component", "name": "得分栏", "x": 300, "y": 0,
         "data": {"params": {"score": {"$ref": {"node_id": "points", "item_id": "increment"}}}}},
        {"id": "shop", "type": "params", "name": "无关商店", "x": 0, "y": 300, "data": {}},
    ]}
    (svc.storage.project_dir(project["id"]) / "canvas.json").write_text(json.dumps(canvas), "utf-8")
    run = team.start(project["id"], "委派只读子代理定位计分逻辑", mode="expert", role="web_engineer")
    try:
        await asyncio.wait_for(team.active[run["id"]], 10)
        if run["status"] != "completed":
            raise RuntimeError(run.get("error") or "Scripted delegation did not complete")
        (args.output / "manifest.json").write_text(json.dumps({"project_id": project["id"], "run_id": run["id"]}), "utf-8")
        yield
    finally:
        await application.state.canvas_workflows.close()
        await application.state.canvas_generations.close()
        await application.state.always_on.close()
        await team.shutdown()
        svc.preview.close()


app.router.lifespan_context = lifespan
uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning", access_log=False)
