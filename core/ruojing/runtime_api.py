"""Creator-facing runtime overview, separate from the public liveness endpoint."""
import asyncio
from fastapi import APIRouter, Request

from .runtime_status import overview

router = APIRouter(prefix="/api/runtime", tags=["runtime"])


@router.get("/overview")
async def runtime_overview(request: Request):
    state = request.app.state
    return overview(state.services, state.team, state.always_on)


@router.post("/run-index/rebuild")
async def rebuild_run_index(request: Request):
    svc = request.app.state.services
    count = await asyncio.to_thread(svc.storage.rebuild_run_index)
    svc.bus.advance(svc.storage.run_index.high_water())
    return {"indexed_runs": count}
