"""Isolated synthetic runtime/UI fixtures. No model execution or real production records."""
import argparse
import asyncio
import json
from contextlib import asynccontextmanager
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import uvicorn
from ruojing.app import app
from ruojing.always_on import AlwaysOn
from ruojing.runtime.team import Team
from ruojing.security import Access
from ruojing.services import Services

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--output", type=Path, required=True)
parser.add_argument("--port", type=int, required=True)
args = parser.parse_args()


class NeverModel:
    async def chat(self, *args, **kwargs):
        raise AssertionError("Synthetic UI fixture must not call a model")


@asynccontextmanager
async def lifespan(application):
    svc = Services.create(args.output, model=NeverModel())
    team = Team(svc)
    async def hold(_):
        await asyncio.Event().wait()
    team._execute = hold
    scheduler = AlwaysOn(svc, team.gateway)
    application.state.access = Access()
    application.state.services, application.state.team = svc, team
    application.state.gateway, application.state.always_on = team.gateway, scheduler
    pid = svc.storage.create_project("隔离界面夹具：待处理项目", "web", "2d")["id"]
    waiting = team.start(pid, "合成记录：请确认角色移动方式", mode="expert", role="designer")
    later = team.start(pid, "合成记录：后续已完成任务", mode="expert", role="designer")
    waiting.update(status="interrupted", pending_calls=[dict(session_id="fixture", key="question", tool="ask_user",
        arguments=json.dumps(dict(question="使用方向键还是 WASD？", options=["方向键", "WASD"]), ensure_ascii=False), reason="question")])
    later.update(status="completed", created_at="2099-01-01T00:00:00+00:00")
    team._save(waiting)
    team._save(later)
    # Force the actionable run outside the first history page.
    for index in range(65):
        historical = {**later, "id": f"run_synthetic_history_{index:03}", "events": [],
                      "prompt": f"合成分页历史：{index:03}", "created_at": "2098-01-01T00:00:00+00:00"}
        svc.storage.save_run(historical)
    retry_pid = svc.storage.create_project("隔离界面夹具：提交重试", "web", "2d")["id"]
    previous = team.start(retry_pid, "合成记录：已完成的起始任务", mode="expert", role="designer")
    previous["status"] = "completed"
    team._save(previous)
    (args.output / "manifest.json").write_text(json.dumps(dict(project_id=pid, waiting_id=waiting["id"], retry_project=retry_pid)), "utf-8")
    scheduler.start()
    try:
        yield
    finally:
        await scheduler.close()
        await team.shutdown()
        svc.preview.close()


@app.post("/api/fixture/overflow/{rid}")
async def overflow(rid: str):
    """A normal load burst must request a snapshot refresh on a live connection."""
    team = app.state.team
    run = team.get(rid)
    run.update(status="completed", summary="合成记录：同步后的完成状态")
    team._save(run)
    for index in range(2050):
        app.state.services.bus.publish("fixture.activity", run["project_id"], {"index": index})
    return {"synthetic": True}


# Keep this fixture-only route ahead of the production SPA's catch-all mount.
app.router.routes.insert(0, app.router.routes.pop())
app.router.lifespan_context = lifespan
uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning", access_log=False)
