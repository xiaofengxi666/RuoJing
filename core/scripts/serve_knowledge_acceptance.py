"""Isolated knowledge UI fixture. Scripted model, no credentials or external requests.

Run from core after building web: python -B scripts/serve_knowledge_acceptance.py --output <new directory> --port <port>
The scripted expert reads one catalog entry through the real read_knowledge tool, so the run record is genuine.
"""
import argparse
import json
from contextlib import asynccontextmanager
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import uvicorn
from ruojing.app import app
from ruojing.library import KnowledgeInput
from ruojing.llm import ChatResult, ToolCall
from ruojing.runtime.team import Team
from ruojing.security import Access
from ruojing.services import Services

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--output", type=Path, required=True)
parser.add_argument("--port", type=int, required=True)
args = parser.parse_args()
root = args.output.resolve()
root.mkdir(parents=True, exist_ok=False)
target = {}


class Model:
    async def chat(self, messages, tools=None, **kwargs):
        if any(message["role"] == "tool" for message in messages):
            return ChatResult(content="已按知识中的跳跃参数完成。此为隔离 UI 验收模型，无真实游戏修改。")
        arguments = json.dumps({"knowledge_id": target["id"], "focus": "土狼时间"}, ensure_ascii=False)
        return ChatResult(tool_calls=[ToolCall(id="call_read", name="read_knowledge", arguments=arguments)])


@asynccontextmanager
async def lifespan(application):
    application.state.access = Access()
    svc = Services.create(root, model=Model())
    team = Team(svc)
    application.state.services, application.state.team = svc, team
    from ruojing.submissions import TaskGateway
    from ruojing.always_on import AlwaysOn
    application.state.gateway = TaskGateway(svc, team)
    application.state.always_on = AlwaysOn(svc, application.state.gateway)
    project = svc.storage.create_project("知识按需查阅验收 · 平台跳跃", "web", "2d")
    pid = project["id"]
    from ruojing.workspaces import WorkspaceUpdate
    workspace = svc.workspaces.get(pid)
    svc.workspaces.update(pid, WorkspaceUpdate(expected_version=workspace['version'], shared_knowledge=True))
    save = lambda **body: svc.library.save("knowledge", KnowledgeInput(status="published", **body))
    save(title="项目约定", content="按钮使用圆角，主色暖橙。", source="用户要求", project_id=pid)
    jump = save(title="平台跳跃手感规范", tags=["跳跃", "手感"], source="策划案 v3", engines=["web", "godot"],
                content="## 跳跃高度\n" + "起跳速度与重力共同决定跳跃高度。" * 120
                        + "\n## 土狼时间\n离开平台 0.1 秒内仍允许起跳。\n## 跳跃缓冲\n落地前 0.12 秒内的跳跃输入有效。")
    save(title="跳跃音效风格", content="跳跃使用短促清脆的音效。", source="音频规范", roles=["sound_designer"])
    save(title="Godot 跳跃节点", content="跳跃使用 CharacterBody2D。", source="引擎文档", engines=["godot"])
    target["id"] = jump["id"]
    run = team.start(pid, "做一个平台跳跃游戏，优化跳跃手感", "expert", "web_engineer")
    await team.active[run["id"]]
    (root / "manifest.json").write_text(json.dumps(dict(project_id=pid, run_id=run["id"], jump_id=jump["id"]),
                                                   ensure_ascii=False), "utf-8")
    try:
        yield
    finally:
        await team.shutdown()
        svc.preview.close()


app.router.lifespan_context = lifespan
uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning", access_log=False)
