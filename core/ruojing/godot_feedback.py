"""Install an authored atlas and its binding into a declared Godot shield slot."""
import json
from contextlib import closing

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from .history_api import storage
from .iteration import ensure_idle
from .preview import ordinary_file
from .runtime.rollout import RunLease
from .storage import FileConflictError

router = APIRouter(prefix="/api/projects/{pid}/godot-feedback", tags=["godot"])
ATLAS = "feedback/shield.png"
SHEET = "feedback/shield.json"


class ApplyShield(BaseModel):
    expected_revision: str = Field(pattern=r"^[a-f0-9]{64}$")
    asset_id: str = Field(min_length=1, max_length=100)


def supports_shield(store, pid):
    if store.get_project(pid)["engine"] != "godot":
        return False
    try:
        path = ordinary_file(store.game_dir(pid), "ruojing-playtest.json")
        plan = json.loads(path.read_text("utf-8"))
    except (FileNotFoundError, ValueError):
        return False
    return isinstance(plan, dict) and plan.get("shield_feedback") == SHEET


@router.get("")
def shield_state(pid: str, request: Request):
    store = storage(request, pid)
    with store._lock:
        return dict(available=supports_shield(store, pid), revision=store.game_revision(pid))


@router.post("")
def apply_shield(pid: str, body: ApplyShield, request: Request):
    store = storage(request, pid)
    try:
        with closing(RunLease(store.project_dir(pid) / "runtime/project")), store._lock:
            ensure_idle(store, pid)
            if not supports_shield(store, pid):
                raise ValueError("工程没有声明护盾反馈挂点")
            if body.expected_revision != store.game_revision(pid):
                raise FileConflictError("工程已更新，请重新载入后应用护盾预设")
            try:
                asset = store.get_asset(pid, body.asset_id)
            except KeyError:
                raise ValueError("护盾资产已移除，请重新选择") from None
            sheet = asset["meta"].get("pixel_effect", {})
            if sheet.get("effect_id") != "ruojing/shield-hit" or not sheet.get("feedback"):
                raise ValueError("请选择带游戏反馈设置的护盾受击资产")
            request.app.state.services.import_asset_snapshot(
                pid, body.asset_id, ATLAS, expected_revision=store.game_file_digest(pid, ATLAS)[0],
                sidecar_revision=store.game_file_digest(pid, SHEET)[0])
            return dict(available=True, revision=store.game_revision(pid))
    except (ValueError, FileNotFoundError, RuntimeError) as error:
        raise HTTPException(409, str(error)) from None
