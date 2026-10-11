"""Isolated UI acceptance fixture. Scripted model, no credentials or external requests.

Run from core after building web: python -B scripts/serve_steering_acceptance.py --output <new directory>
The release endpoint belongs only to this fixture, never the normal application.
"""
import argparse
import asyncio
import json
from contextlib import asynccontextmanager
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import uvicorn
from starlette.responses import JSONResponse
from starlette.routing import Route
from ruojing.app import app
from ruojing.llm import ChatResult
from ruojing.runtime.team import Team
from ruojing.services import Services

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--output", type=Path, required=True)
parser.add_argument("--port", type=int, default=18878)
args = parser.parse_args()
root = args.output.resolve()
root.mkdir(parents=True, exist_ok=False)


class Model:
    def __init__(self):
        self.release = asyncio.Event()
        self.requests = []

    async def chat(self, messages, tools=None, **kwargs):
        self.requests.append({"model": kwargs.get("model"), "steered": "用户在运行中追加" in str(messages)})
        (root / "requests.json").write_text(json.dumps(self.requests), "utf-8")
        await self.release.wait()
        return ChatResult(content="已核对现有成果与补充要求。此为隔离 UI 验收模型，无真实游戏修改。")


model = Model()


@asynccontextmanager
async def lifespan(application):
    svc = Services.create(root, model=model)
    team = Team(svc)
    application.state.services = svc
    application.state.team = team
    project = svc.storage.create_project("模型路由与运行中补充验收", "web", "2d")
    run = team.start(project["id"], "核对项目并等待补充要求", "expert", "web_engineer")
    (root / "manifest.json").write_text(json.dumps({"project_id": project["id"], "run_id": run["id"]}), "utf-8")
    yield
    await team.shutdown()


async def release(request):
    model.release.set()
    return JSONResponse({"ok": True})


async def models(request):
    return JSONResponse({"models": ["qwen-plus", "plan-fixture", "code-fixture", "qa-fixture", "summary-fixture"]})


app.router.lifespan_context = lifespan
app.router.routes.insert(0, Route("/_acceptance/release", release, methods=["POST"]))
app.router.routes.insert(0, Route("/api/settings/models", models))
uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning", access_log=False)
