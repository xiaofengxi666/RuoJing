"""Authenticated ecosystem authoring endpoints; generation is explicitly started."""
from fastapi import APIRouter, Query, Request

from .development import DraftCreate, DraftFromProject, DraftGenerate, DraftRestore, DraftSave, DraftTrial, DraftVersion
from .library_api import mutate
from .runtime.capability_preflight import CapabilityCheck

router = APIRouter(prefix="/api/development", tags=["development"])


def development(request):
    return request.app.state.services.development


@router.get("/catalog")
def catalog(request: Request):
    return mutate(lambda: development(request).catalog())


@router.get("/drafts")
def drafts(request: Request):
    return mutate(lambda: development(request).list())


@router.post("/drafts", status_code=201)
def create(request: Request, body: DraftCreate):
    return mutate(lambda: development(request).create(body))


@router.get("/projects/{project_id}/source")
def project_source(request: Request, project_id: str):
    return mutate(lambda: development(request).project_source(project_id))


@router.post("/from-project", status_code=201)
def from_project(request: Request, body: DraftFromProject):
    return mutate(lambda: development(request).from_project(body))


@router.get("/drafts/{identity}")
def get(request: Request, identity: str):
    return mutate(lambda: development(request).get(identity))


@router.put("/drafts/{identity}")
def save(request: Request, identity: str, body: DraftSave):
    return mutate(lambda: development(request).save(identity, body))


@router.delete("/drafts/{identity}")
def delete(request: Request, identity: str, version: int = Query(ge=1)):
    mutate(lambda: development(request).delete(identity, version))
    return {"ok": True}


@router.post("/drafts/{identity}/generate", status_code=202)
async def generate(request: Request, identity: str, body: DraftGenerate):
    return mutate(lambda: development(request).generate(identity, body))


@router.post("/drafts/{identity}/cancel")
async def cancel(request: Request, identity: str, body: DraftVersion):
    from fastapi import HTTPException
    from .library import LibraryConflict
    try:
        return await development(request).cancel(identity, body.expected_version)
    except KeyError:
        raise HTTPException(404, "开发项目不存在") from None
    except LibraryConflict as error:
        raise HTTPException(409, str(error)) from None


@router.post("/drafts/{identity}/restore")
def restore(request: Request, identity: str, body: DraftRestore):
    return mutate(lambda: development(request).restore(identity, body))


@router.post("/drafts/{identity}/install")
def install(request: Request, identity: str, body: DraftVersion):
    return mutate(lambda: development(request).install(identity, body))


@router.get("/drafts/{identity}/trial-capabilities")
def trial_capabilities(request: Request, identity: str, engine: str = Query("web", max_length=20),
                       shared_mcps: bool = False, expected_version: int | None = Query(None, ge=1)) -> list[CapabilityCheck]:
    return mutate(lambda: development(request).trial_capabilities(identity, engine, shared_mcps, expected_version))


@router.post("/drafts/{identity}/trials", status_code=201)
async def trial(request: Request, identity: str, body: DraftTrial):
    return mutate(lambda: development(request).trial(identity, body, request.app.state.team))
