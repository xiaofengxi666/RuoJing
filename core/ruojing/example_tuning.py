"""Edit the launch speed of a copied Neon Breakout example."""

import re
from contextlib import closing

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from .history import HistoryError, evidence_revision
from .history_api import storage
from .iteration import ensure_idle
from .library import LibraryConflict
from .runtime.rollout import RecoveryRequired, RunLease
from .storage import FileConflictError, PathError, content_revision

router = APIRouter(prefix="/api/projects/{pid}/example-tuning", tags=["examples"])
MAIN = "src/rules.js"
LEGACY_MAIN = "src/main.js"
MIN_SPEED = 280
MAX_SPEED = 700
LEVEL_BONUS = 50
SPEED = re.compile(
    rb"(?m)^function launch\((?:game)?\) \{\r?\n  const \{ ball \} = game\r?\n"
    rb"  if \(!ball\.stuck \|\| game\.phase !== 'playing'\) return\r?\n"
    rb"  const speed = (\d{1,4}) \+ game\.level \* 50(?=\r?$)"
)


class TuningRevision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: str = Field(pattern=r"^[a-f0-9]{64}$")


class BallSpeed(TuningRevision):
    speed: int = Field(strict=True, ge=MIN_SPEED, le=MAX_SPEED)


def speed_match(data):
    matches = list(SPEED.finditer(data))
    if len(matches) != 1:
        raise ValueError("当前工程的发球逻辑与示例参数不匹配，请在工程中编辑球速")
    return matches[0]


def speed_value(data):
    return int(speed_match(data)[1]) + LEVEL_BONUS


def tuning_files(store, pid, project):
    if project["engine"] != "web" or project.get("example_id") != "neon-breakout":
        raise HTTPException(404, "此项目没有首关球速参数")
    available = set(store.list_game_files(pid))
    prefixes = ("", "trial/") if "trial/index.html" in available else ("",)
    names = [prefix + (MAIN if prefix + MAIN in available else LEGACY_MAIN) for prefix in prefixes]
    files = [(name, *store.read_game_bytes_snapshot(pid, name)) for name in names]
    values = {speed_value(data) for _, data, _ in files}
    if len(values) != 1:
        raise ValueError("完整版与试玩版的球速不同，请在工程中核对后再调参")
    return values.pop(), files


def previous_speed(store, pid, head, revision):
    if head and head["kind"] == "example_tuning" and evidence_revision(head) == revision:
        parent = store.history.get(pid, head["parent_id"])
        name = MAIN if MAIN in parent["files"] else LEGACY_MAIN
        return speed_value(store.history.blob(pid, parent["files"][name]))
    return None


def tuning_state(store, pid, speed, revision):
    head_id, _, _ = store.history.lineage(pid)
    head = store.history.get(pid, head_id) if head_id else None
    return {"current_revision": revision, "speed": speed, "min": MIN_SPEED, "max": MAX_SPEED,
            "undo_speed": previous_speed(store, pid, head, revision)}


def changes(files, speed):
    base = str(speed - LEVEL_BONUS).encode("ascii")
    result = []
    for name, original, digest in files:
        start, end = speed_match(original).span(1)
        result.append((name, original[:start] + base + original[end:], digest))
    return result


def current_revision(store, pid, expected):
    revision = store.game_revision(pid)
    if revision != expected:
        raise FileConflictError("工程版本已改变，请读取当前球速后重试")
    return revision


@router.get("")
def get_tuning(pid: str, request: Request):
    store = storage(request, pid)
    try:
        with store._lock:
            revision = store.game_revision(pid)
            speed, _ = tuning_files(store, pid, store.get_project(pid))
            current_revision(store, pid, revision)
            return tuning_state(store, pid, speed, revision)
    except (FileConflictError, ValueError, OSError, PathError, HistoryError) as error:
        raise HTTPException(409, str(error)) from None


@router.post("/preview")
def preview_tuning(pid: str, body: BallSpeed, request: Request):
    store = storage(request, pid)
    services = request.app.state.services
    try:
        with store._lock:
            current_revision(store, pid, body.expected_revision)
            _, files = tuning_files(store, pid, store.get_project(pid))
            overrides = {name: data for name, data, _ in changes(files, body.speed)}
            preview = services.preview.snapshot(pid, "index.html", request.state.creator_origin, overrides=overrides)
            current_revision(store, pid, body.expected_revision)
            return {"url": preview["url"], "speed": body.speed, "base_revision": body.expected_revision}
    except (FileConflictError, ValueError, OSError, PathError) as error:
        raise HTTPException(409, str(error)) from None


@router.put("")
def save_tuning(pid: str, body: BallSpeed, request: Request):
    return apply_tuning(pid, request, body.expected_revision, body.speed)


@router.post("/undo")
def undo_tuning(pid: str, body: TuningRevision, request: Request):
    return apply_tuning(pid, request, body.expected_revision)


def apply_tuning(pid, request, expected_revision, target=None):
    store = storage(request, pid)
    services = request.app.state.services
    try:
        with closing(RunLease(store.project_dir(pid) / "runtime" / "project")), store._lock:
            ensure_idle(store, pid)
            revision = current_revision(store, pid, expected_revision)
            speed, files = tuning_files(store, pid, store.get_project(pid))
            head_id, _, _ = store.history.lineage(pid)
            head = store.history.get(pid, head_id) if head_id else None
            kind = "example_tuning"
            if target is None:
                target = previous_speed(store, pid, head, revision)
                if target is None:
                    raise FileConflictError("当前工程没有可撤销的球速改动")
                kind = "example_tuning_undo"
            if speed == target:
                return tuning_state(store, pid, speed, revision)
            if not head or evidence_revision(head) != revision:
                head = store.history.capture(pid, kind="example_tuning_before", label="调整球速前")
            current_revision(store, pid, expected_revision)
            updates = changes(files, target)
            store.write_game_files(pid, updates)
            try:
                version = store.history.capture(pid, kind=kind, label=f"首关球速 {speed} → {target} px/s",
                                                parent_id=head["id"])
            except (FileConflictError, HistoryError, OSError):
                rollback = [(name, original, content_revision(updated))
                            for (name, original, _), (_, updated, _) in zip(files, updates)]
                store.write_game_files(pid, rollback)
                raise
            result = {"current_revision": evidence_revision(version), "speed": target, "min": MIN_SPEED, "max": MAX_SPEED,
                      "undo_speed": speed if kind == "example_tuning" else None}
    except (FileConflictError, LibraryConflict, RecoveryRequired, ValueError, OSError, PathError, HistoryError) as error:
        raise HTTPException(409, str(error)) from None
    services.bus.publish("project.version", pid, store.history.public(version))
    return result
