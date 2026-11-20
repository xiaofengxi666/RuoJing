"""Isolated production-app fixture for the player-strategy history UI check."""
import argparse
import asyncio
import json
from contextlib import asynccontextmanager
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import uvicorn
from ruojing.always_on import AlwaysOn
from ruojing.app import app
from ruojing.runtime.team import Team
from ruojing.security import Access
from ruojing.services import Services
from scripts.verify_player_strategies import exercise

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--output', required=True, type=Path)
parser.add_argument('--port', required=True, type=int)
args = parser.parse_args()


@asynccontextmanager
async def lifespan(application):
    args.output.mkdir(parents=True, exist_ok=True)
    application.state.access = Access()
    svc = Services.create(args.output / 'home')
    team = Team(svc)
    application.state.services, application.state.team = svc, team
    application.state.gateway = team.gateway
    scheduler = AlwaysOn(svc, team.gateway)
    application.state.always_on = scheduler
    scheduler.start()
    try:
        manifest = await exercise(args.output / 'fixture', svc)
        (args.output / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False), 'utf-8')
        yield
    finally:
        await scheduler.close()
        await team.shutdown()
        await asyncio.to_thread(svc.preview.close)


app.router.lifespan_context = lifespan
uvicorn.run(app, host='127.0.0.1', port=args.port, log_level='warning', access_log=False)
