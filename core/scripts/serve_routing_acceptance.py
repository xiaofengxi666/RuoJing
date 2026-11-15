"""Isolated automatic-routing UI fixture: a scripted model, real file tools and source-review gates."""
import argparse
import json
import sys
from contextlib import asynccontextmanager
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import uvicorn
from ruojing.app import app
from ruojing.llm import ChatResult, ToolCall
from ruojing.runtime.team import Team
from ruojing.security import Access
from ruojing.services import Services

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--output", required=True, type=Path)
parser.add_argument("--port", required=True, type=int)
parser.add_argument("--team-fusion", action="store_true", help="Prepare a low-budget expert-team UI scenario")
args = parser.parse_args()
args.output.mkdir(parents=True, exist_ok=False)


def call(name, **values):
    return ToolCall(id="call_" + name, name=name, arguments=json.dumps(values, ensure_ascii=False))


class Model:
    async def chat(self, messages, tools=None, **kwargs):
        system = messages[0]["content"]
        done = [message for message in messages if message["role"] == "tool"]
        calls, text = [], "已修改配色说明；实际观感需要查看游戏。"
        if "# 你的角色：制作人" in system:
            calls = [call("submit_plan", summary="仅修改配色说明，保留独立源码验收", tasks=[dict(
                id="palette", role="designer", title="调整配色说明", instructions="读取 palette.json，将 theme 改成 blue。",
                required_artifacts=["palette.json"])], acceptance=dict(goal="配色说明改为蓝色", scope="asset", criteria=[dict(
                id="theme", description="配色说明为蓝色", method="source_review", procedure="读取 palette.json，确认 theme 为 blue")]))]
        elif "# 你的角色：游戏策划" in system:
            if not done:
                calls = [call("read_file", path="palette.json")]
            elif len(done) == 1:
                calls = [call("write_file", path="palette.json", content='{"theme":"blue"}')]
        elif "# 你的角色：QA" in system:
            calls = [call("read_file", path="palette.json")] if not done else [call("report_qa", passed=True,
                summary="已读取当前配色文件并核对", criterion_reviews=[dict(criterion_id="theme", status="passed",
                    detail="当前文件 theme 为 blue", files=["palette.json"])])]
        return ChatResult(content=text if not calls else "", tool_calls=calls,
                          usage=dict(prompt_tokens=100, completion_tokens=30))


@asynccontextmanager
async def lifespan(application):
    application.state.access = Access()
    svc = Services.create(args.output, model=Model())
    team = Team(svc)
    application.state.services, application.state.team = svc, team
    project = svc.storage.create_project("自动安排验收", "web", "2d")
    pid = project["id"]
    if args.team_fusion:
        svc.storage.update_project(pid, quality="low", creation_mode="team", production_route="auto")
    svc.ensure_scaffold(pid)
    svc.storage.write_game_file(pid, "palette.json", '{"theme":"red"}')
    svc.refresh_preview(pid)
    svc.storage.memory.collect(dict(id="run_fixture_memory", project_id=pid, status="completed", tasks=[], notes=[
        dict(kind="decision", text="旧版使用红色配色", task_id="design"),
        dict(kind="issue", text="旧版重开按钮无效", task_id="build")]))
    (args.output / "manifest.json").write_text(json.dumps(dict(project_id=pid)), "utf-8")
    try:
        yield
    finally:
        await team.shutdown()
        svc.preview.close()


app.router.lifespan_context = lifespan
uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning", access_log=False)
