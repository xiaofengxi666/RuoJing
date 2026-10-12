"""Isolated UI acceptance fixture for "ask experts to fix" and plan review. Scripted model, no credentials.

Run from core after building web: python -B scripts/serve_plan_review_acceptance.py --output <new directory>
The fixture remixes an example game with a planted runtime error. The scripted producer submits a plan
with one question; every other expert waits forever so the run stays observable until cancelled.
"""
import argparse
import asyncio
import json
from contextlib import asynccontextmanager
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import uvicorn
from ruojing.app import app
from ruojing.llm import ChatResult, ToolCall
from ruojing.runtime.team import Team
from ruojing.security import Access
from ruojing.services import Services

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--output", type=Path, required=True)
parser.add_argument("--port", type=int, default=18879)
args = parser.parse_args()
root = args.output.resolve()
root.mkdir(parents=True, exist_ok=False)

QUESTION = dict(id="style", question="修复后的提示界面用哪种风格？", options=["沿用现有霓虹风", "改成像素风"],
                recommended=0, reason="保持与现有画面一致")


class Model:
    def __init__(self):
        self.briefs = []

    async def chat(self, messages, tools=None, **kwargs):
        if "# 你的角色：制作人" not in messages[0]["content"]:
            await asyncio.Event().wait()  # Other experts never finish in this fixture.
        if any(m["role"] == "tool" for m in messages):
            return ChatResult(content="计划已提交。")
        brief = messages[1]["content"]
        self.briefs.append(brief)
        (root / "briefs.json").write_text(json.dumps(self.briefs, ensure_ascii=False), "utf-8")
        version = len(self.briefs)
        plan = dict(summary=f"第 {version} 版：修复 HUD 渲染的运行错误，并复查开始、躲避与重开。" +
                    ("按你的选择改用像素风提示。" if "像素风" in brief else ""),
                    questions=[QUESTION], acceptance=dict(goal="修复运行错误并保留现有玩法", scope="increment", criteria=[
                        dict(id="no_errors", description="加载与游玩期间没有运行时错误", method="engine_run",
                             procedure="运行并读取运行时错误"),
                        dict(id="loop", description="开始、躲避、结算、重开仍然正常", method="source_review",
                             procedure="审查主循环与重开逻辑", regression=True)]),
                    tasks=[
                        dict(id="fix", role="web_engineer", title="修复 HUD 运行错误", instructions="修复 missingHud 未定义"),
                        dict(id="check", role="qa", title="回归检查", instructions="复查玩法", depends_on=["fix"])])
        call = ToolCall(id=f"plan{version}", name="submit_plan", arguments=json.dumps(plan, ensure_ascii=False))
        return ChatResult(content="", tool_calls=[call])


@asynccontextmanager
async def lifespan(application):
    application.state.access = Access()
    svc = Services.create(root, model=Model())
    team = Team(svc)
    application.state.services = svc
    application.state.team = team
    from ruojing.examples_api import _game_files, _load
    directory, meta = _load("meteor-dodge")
    project = svc.storage.create_project("计划确认验收", "web", "2d", meta.description)
    for relative, data in _game_files(directory):
        if relative == "src/main.js":
            data += b"\nwindow.addEventListener('load', () => missingHud.render())\n"
        svc.storage.write_game_bytes(project["id"], relative, data)
    svc.refresh_preview(project["id"])
    (root / "manifest.json").write_text(json.dumps({"project_id": project["id"]}), "utf-8")
    yield
    await team.shutdown()


app.router.lifespan_context = lifespan
uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning", access_log=False)
