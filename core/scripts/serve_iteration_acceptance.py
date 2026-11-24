"""Isolated production UI fixture; queued tasks never call a model."""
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
from ruojing.canvas_generation import CanvasGenerationJobs
from ruojing.canvas_workflows import CanvasWorkflows
from ruojing.onboarding import OnboardingState
from ruojing.runtime.team import Team
from ruojing.security import Access
from ruojing.services import Services

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--output', required=True, type=Path)
parser.add_argument('--port', required=True, type=int)
args = parser.parse_args()


class NeverModel:
    async def chat(self, *args, **kwargs):
        raise AssertionError('UI fixture must never call a model')


@asynccontextmanager
async def lifespan(application):
    application.state.access = Access()
    svc = Services.create(args.output, model=NeverModel())
    application.state.onboarding = OnboardingState(svc.settings)
    team = Team(svc)
    async def hold(_):
        await asyncio.Event().wait()
    team._execute = hold
    application.state.services, application.state.team = svc, team
    application.state.gateway = team.gateway
    application.state.always_on = AlwaysOn(svc, team.gateway)
    application.state.canvas_generations = CanvasGenerationJobs(svc)
    application.state.canvas_workflows = CanvasWorkflows(svc, application.state.canvas_generations)
    project = svc.storage.create_project('真人试玩验证示例', 'web', '2d', creation_stage='prototype')
    pid = project['id']
    fixture = Path(__file__).resolve().parents[1] / 'benchmarks/fixtures/grid'
    for path in fixture.rglob('*'):
        if path.is_file():
            svc.storage.write_game_bytes(pid, path.relative_to(fixture).as_posix(), path.read_bytes())
    svc.storage.history.capture(pid, kind='example', label='浏览器界面验证夹具')
    svc.refresh_preview(pid)
    (args.output / 'manifest.json').write_text(json.dumps(dict(project_id=pid)), 'utf-8')
    try:
        yield
    finally:
        await application.state.canvas_workflows.close()
        await application.state.canvas_generations.close()
        await application.state.always_on.close()
        await team.shutdown()
        svc.preview.close()


app.router.lifespan_context = lifespan
uvicorn.run(app, host='127.0.0.1', port=args.port, log_level='warning', access_log=False)
