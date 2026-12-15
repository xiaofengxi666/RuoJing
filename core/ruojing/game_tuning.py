"""Shared numeric tuning contract and revision-checked creator API."""
import json
from contextlib import closing
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, StrictFloat, model_validator

from .example_tuning import TuningRevision, current_revision
from .history import HistoryError, evidence_revision
from .history_api import storage
from .iteration import ensure_idle
from .library import LibraryConflict
from .runtime.rollout import RecoveryRequired, RunLease
from .storage import FileConflictError, PathError, content_revision
from .template_tuning import project_guide, public_guide, require_playable

FILE = "tuning.json"
router = APIRouter(prefix="/api/projects/{pid}/game-tuning", tags=["game-tuning"])
Number = float


class TuningParameter(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True, allow_inf_nan=False)
    id: str = Field(pattern=r"^[a-z][a-z0-9_]{0,39}$")
    name: str = Field(min_length=1, max_length=64)
    unit: str = Field("", max_length=20)
    value: Number
    min: Number
    max: Number
    step: Number = Field(gt=0)

    def accepts(self, value):
        if not self.min <= value <= self.max:
            return False
        offset = (Decimal(str(value)) - Decimal(str(self.min))) / Decimal(str(self.step))
        return abs(offset - offset.to_integral_value()) <= Decimal("1e-8")

    @model_validator(mode="after")
    def validate_range(self):
        if (not -1_000_000 <= self.min < self.max <= 1_000_000 or self.step < 0.000001
                or not self.accepts(self.value) or not self.accepts(self.max)):
            raise ValueError("参数值和最大值必须落在有效范围的步长刻度上")
        return self


class GameTuning(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    version: Literal[1]
    parameters: list[TuningParameter] = Field(min_length=4, max_length=24)

    @model_validator(mode="after")
    def unique_parameters(self):
        if len({item.id for item in self.parameters}) != len(self.parameters):
            raise ValueError("参数 ID 必须唯一")
        return self

    def with_values(self, values):
        if set(values) - {item.id for item in self.parameters}:
            raise ValueError("存在未知调参 ID")
        updated = []
        for item in self.parameters:
            value = values.get(item.id, item.value)
            if not item.accepts(value):
                raise ValueError(f"{item.name}的取值超出范围或不符合步长")
            updated.append(item.model_copy(update={"value": value}))
        return self.model_copy(update={"parameters": updated})


class SaveTuning(TuningRevision):
    model_config = ConfigDict(allow_inf_nan=False)
    values: dict[str, StrictFloat] = Field(min_length=1, max_length=24, strict=True)


def parse_tuning(data):
    if len(data) > 32_768:
        raise ValueError("tuning.json 超过 32 KiB")
    return GameTuning.model_validate_json(data)


def read_tuning(store, pid):
    data, sha = store.read_game_bytes_snapshot(pid, FILE)
    return parse_tuning(data), data, sha


def undo_source(store, pid, revision, head):
    if not head or head["kind"] != "game_tuning" or evidence_revision(head) != revision:
        return None
    parent = store.history.get(pid, head["parent_id"])
    entry = parent["files"].get(FILE)
    return store.history.blob(pid, entry) if entry else None


def head_version(store, pid):
    head_id, _, _ = store.history.lineage(pid)
    return store.history.get(pid, head_id) if head_id else None


def tuning_state(document, revision, can_undo, guide=None):
    return dict(current_revision=revision, parameters=document.model_dump()["parameters"], can_undo=can_undo,
                guide=public_guide(guide))


@router.get("")
def get_game_tuning(pid: str, request: Request):
    store = storage(request, pid)
    if store.get_project(pid)["engine"] != "web":
        return None
    try:
        with store._lock:
            document, _, _ = read_tuning(store, pid)
            revision = store.game_revision(pid)
            can_undo = undo_source(store, pid, revision, head_version(store, pid)) is not None
            return tuning_state(document, revision, can_undo, project_guide(store, pid, document))
    except FileNotFoundError:
        return None
    except (OSError, ValueError, PathError, HistoryError) as error:
        raise HTTPException(409, str(error)) from None


@router.put("")
def save_game_tuning(pid: str, request: Request, body: SaveTuning):
    return apply_tuning(request, pid, body.expected_revision, body.values)


@router.post("/undo")
def undo_game_tuning(pid: str, request: Request, body: TuningRevision):
    return apply_tuning(request, pid, body.expected_revision, None)


def apply_tuning(request, pid, expected_revision, values, *, recommendation=None, label_prefix="采用自进化建议"):
    store = storage(request, pid)
    if store.get_project(pid)["engine"] != "web":
        raise HTTPException(404, "当前工程没有 Web 玩法参数")
    try:
        with closing(RunLease(store.project_dir(pid) / "runtime" / "project")), store._lock:
            ensure_idle(store, pid)
            revision = current_revision(store, pid, expected_revision)
            document, original, sha = read_tuning(store, pid)
            head = head_version(store, pid)
            previous = undo_source(store, pid, revision, head)
            kind = "game_tuning"
            if recommendation is not None:
                parameter, updated = recommendation(store, pid, revision, document, original)
                target = parse_tuning(updated)
                label = label_prefix + " · " + parameter
            elif values is None:
                if previous is None:
                    raise FileConflictError("当前版本没有可撤销的调参记录")
                target, updated = parse_tuning(previous), previous
                kind, label = "game_tuning_undo", "撤销玩法参数"
            else:
                target = document.with_values(values)
                updated = (json.dumps(target.model_dump(), ensure_ascii=False, indent=2) + "\n").encode("utf-8")
                label = "保存玩法参数"
            guide = project_guide(store, pid, target)
            if kind == "game_tuning":
                require_playable(guide, target)
            if target == document:
                return tuning_state(document, revision, previous is not None, guide)
            if not head or evidence_revision(head) != revision:
                head = store.history.capture(pid, kind="game_tuning_before", label="调参前")
            current_revision(store, pid, expected_revision)
            store.write_game_files(pid, [(FILE, updated, sha)])
            try:
                version = store.history.capture(pid, kind=kind, label=label, parent_id=head["id"])
            except (FileConflictError, HistoryError, OSError):
                store.write_game_files(pid, [(FILE, original, content_revision(updated))])
                raise
    except (FileConflictError, LibraryConflict, RecoveryRequired, ValueError, OSError, PathError, HistoryError) as error:
        raise HTTPException(409, str(error)) from None
    request.app.state.services.bus.publish("project.version", pid, store.history.public(version))
    return tuning_state(target, evidence_revision(version), kind == "game_tuning", guide)
