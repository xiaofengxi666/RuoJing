"""Creator-authenticated project history. Restores preserve a backup and use compare-and-swap."""
from fastapi import APIRouter, HTTPException, Request
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator
from starlette.concurrency import run_in_threadpool

from .harness.memory import has_sample
from .history import HistoryError
from .memory_rules import pending_changes
from .play_lab import (LabPin, LabRecording, LabRequest, LabResult, LabTraceRequest, explore,
                       pin_exploration, trace_inputs)
from .world.hints import LabHints, lab_hints
from .playtest_branches import BranchComparisonIn, compare_branches
from .project_baselines import MAX_BASELINES, RecordedBaselineIn, record_project_baseline, replay_project_baselines
from .run_status import EXECUTING
from .runtime.rollout import RecoveryRequired, RunLease
from .storage import FileConflictError
from .library import LibraryConflict

router = APIRouter(prefix="/api/projects/{pid}", tags=["history"])


def storage(request, pid):
    store = request.app.state.services.storage
    try:
        store.get_project(pid)
    except KeyError:
        raise HTTPException(404, "项目不存在") from None
    return store


@router.get("/versions")
async def versions(request: Request, pid: str):
    store = storage(request, pid)
    try:
        with store._lock:
            return {"versions": store.history.list(pid), "current_revision": store.game_revision(pid),
                    "current_source_revision": store.source_revision(pid)}
    except HistoryError as error:
        raise HTTPException(409, str(error)) from None


@router.get("/versions/{vid}")
async def version(request: Request, pid: str, vid: str):
    store = storage(request, pid)
    try:
        return store.history.diff(pid, vid)
    except KeyError:
        raise HTTPException(404, "版本不存在") from None
    except HistoryError as error:
        raise HTTPException(409, str(error)) from None


@router.post("/versions/{vid}/fork", status_code=201)
def fork_version(request: Request, pid: str, vid: str):
    try:
        return request.app.state.services.fork_project_version(pid, vid)
    except KeyError:
        raise HTTPException(404, "项目或版本不存在") from None
    except ValueError as error:
        raise HTTPException(409, str(error)) from None
    except OSError:
        raise HTTPException(409, "无法复制快照文件，请检查版本文件和项目目录") from None


class RestoreIn(BaseModel):
    expected_revision: str = Field(pattern=r"^[a-f0-9]{64}$")


class UndoIn(RestoreIn):
    version_id: str = Field(pattern=r"^ver_[a-f0-9]{12}$")
    decisions: dict[str, Literal["keep", "restore"]] = Field(default_factory=dict)


@router.get("/undo-run")
def preview_undo(request: Request, pid: str):
    try:
        return storage(request, pid).history.undo_preview(pid)
    except (FileConflictError, HistoryError) as error:
        raise HTTPException(409, str(error)) from None


@router.post("/undo-run")
async def undo_run(request: Request, pid: str, body: UndoIn):
    return await apply_restore(request, pid, lambda history: history.undo_run(
        pid, body.version_id, body.expected_revision, body.decisions), undo=True)


class BaselineSource(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version_id: str = Field(pattern=r"^ver_[a-f0-9]{12}$")
    evidence_id: str = Field(pattern=r"^pt_[a-f0-9]{32}$")


class BaselineReplacement(BaselineSource):
    expected_revision: int = Field(ge=1, strict=True)


@router.get("/playtest-baselines")
async def playtest_baselines(request: Request, pid: str):
    return {"items": storage(request, pid).baselines.list(pid), "limit": MAX_BASELINES}


class RegressionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: str = Field(pattern=r"^[a-f0-9]{64}$")


@router.get("/playtest-regression")
def get_playtest_regression(request: Request, pid: str):
    store = storage(request, pid)
    try:
        return store.baselines.regression_status(pid)
    except (ValueError, OSError) as error:
        raise HTTPException(409, str(error)) from None


@router.post("/playtest-regression")
async def run_playtest_regression(request: Request, pid: str, body: RegressionIn):
    storage(request, pid)
    try:
        return await replay_project_baselines(request.app.state.services, pid, body.expected_revision)
    except (FileConflictError, LibraryConflict, RecoveryRequired, OSError) as error:
        raise HTTPException(409, str(error)) from None
    except ValueError as error:
        raise HTTPException(400, str(error)) from None


def save_baseline(request, pid, body, replace_id=None):
    store = storage(request, pid)
    try:
        item = store.baselines.save(pid, **body.model_dump(), replace_id=replace_id)
    except KeyError:
        raise HTTPException(404, "本项目没有对应版本、试玩记录或基线") from None
    except (FileConflictError, HistoryError) as error:
        raise HTTPException(409, str(error)) from None
    except ValueError as error:
        raise HTTPException(400, str(error)) from None
    request.app.state.services.bus.publish("project.baselines", pid, {"id": item["id"], "revision": item["revision"]})
    return item


@router.post("/playtest-baselines")
async def pin_baseline(request: Request, pid: str, body: BaselineSource):
    return save_baseline(request, pid, body)


@router.put("/playtest-baselines/{baseline_id}")
async def replace_baseline(request: Request, pid: str, baseline_id: str, body: BaselineReplacement):
    return save_baseline(request, pid, body, baseline_id)


@router.post("/playtest-branches")
async def preview_playtest_branches(request: Request, pid: str, body: BranchComparisonIn):
    storage(request, pid)
    try:
        return await compare_branches(request.app.state.services, pid, body)
    except (FileConflictError, LibraryConflict, RecoveryRequired, OSError) as error:
        raise HTTPException(409, str(error)) from None
    except ValueError as error:
        raise HTTPException(400, str(error)) from None


@router.get("/play-lab/hints")
def get_lab_hints(request: Request, pid: str) -> LabHints:
    try:
        return lab_hints(storage(request, pid), pid)
    except (FileConflictError, OSError) as error:
        raise HTTPException(409, str(error)) from None


@router.post("/play-lab/trace")
async def trace_lab_inputs(request: Request, pid: str, body: LabTraceRequest) -> LabRecording:
    storage(request, pid)
    try:
        return await trace_inputs(request.app.state.services, pid, body)
    except (FileConflictError, LibraryConflict, RecoveryRequired, OSError) as error:
        raise HTTPException(409, str(error)) from None
    except ValueError as error:
        raise HTTPException(400, str(error)) from None


@router.post("/play-lab")
async def run_play_lab(request: Request, pid: str, body: LabRequest) -> LabResult:
    storage(request, pid)
    try:
        return await explore(request.app.state.services, pid, body)
    except (FileConflictError, LibraryConflict, RecoveryRequired, OSError) as error:
        raise HTTPException(409, str(error)) from None
    except ValueError as error:
        raise HTTPException(400, str(error)) from None


@router.post("/play-lab/pin", status_code=201)
async def pin_play_lab(request: Request, pid: str, body: LabPin):
    storage(request, pid)
    try:
        return await pin_exploration(request.app.state.services, pid, body)
    except (FileConflictError, HistoryError, LibraryConflict, RecoveryRequired, OSError) as error:
        raise HTTPException(409, str(error)) from None
    except ValueError as error:
        raise HTTPException(400, str(error)) from None


@router.post("/playtest-baselines/record", status_code=201)
async def record_baseline(request: Request, pid: str, body: RecordedBaselineIn):
    storage(request, pid)
    try:
        return await record_project_baseline(request.app.state.services, pid, body)
    except KeyError:
        raise HTTPException(404, "本项目没有对应回归基线") from None
    except (FileConflictError, HistoryError, LibraryConflict, RecoveryRequired, OSError) as error:
        raise HTTPException(409, str(error)) from None
    except ValueError as error:
        raise HTTPException(400, str(error)) from None


@router.get("/memories")
async def memories(request: Request, pid: str):
    store = storage(request, pid)
    uses = {}
    runs = {run["id"]: run for run in store.list_runs(pid, include_events=False)}
    for run in runs.values():
        for item in run.get("context", {}).get("project_memories", []):
            uses.setdefault(item["id"], []).append(dict(run_id=run["id"], revision=item.get("revision", 1),
                                                       captured_at=run.get("context", {}).get("captured_at")))
    items = store.memory.list(pid, include_merged_links=True)
    stale, recur = store.memory.version_flags(pid, items)
    pending = pending_changes(pid, items, runs)
    comparisons = [report for run in runs.values() if has_sample(report := run.get("memory_evaluation"))][:100]
    for item in items:
        item.pop("rule_proposals", None)
    return {"enabled": request.app.state.services.settings.get("memory.enabled", True),
            "pending_rule_changes": pending,
            "memory_shadow": dict(samples=len(comparisons), reordered=sum(row["reordered"] for row in comparisons),
                                  changed_set=sum(row["changed_set"] for row in comparisons),
                                  correction_delta=sum(row["correction_delta"] for row in comparisons)),
            "items": [dict(item, used_by=uses.get(item["id"], []), stale=item["id"] in stale,
                           may_recur=item["id"] in recur) for item in items]}


class RuleChangeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    proposal_id: str = Field(pattern=r"^chg_[a-f0-9]{24}$")
    action: Literal["replace", "withdraw", "ignore"]
    source_quote: str | None = Field(None, min_length=1)
    replacement: str | None = Field(None, min_length=1, max_length=1200)

    @model_validator(mode="after")
    def check_action(self):
        if self.action != "ignore" and self.source_quote is None:
            raise ValueError("替换或撤回须提交展示的用户原话")
        if self.action != "replace" and self.replacement is not None:
            raise ValueError("只有替换规则时可以指定原话摘录")
        return self


class MemoryIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool | None = None
    state: Literal["active", "resolved", "superseded"] | None = None
    text: str | None = Field(None, min_length=1, max_length=1200)
    expected_revision: int | None = Field(None, ge=1, strict=True)
    restore_revision: int | None = Field(None, ge=1)
    rule_key: str | None = Field(None, max_length=48)
    rule_change: RuleChangeIn | None = None
    # 确认设计决定在当前工程版本上仍然有效（解除版本恢复后的待核对）。
    confirm: Literal[True] | None = None

    @model_validator(mode="after")
    def has_change(self):
        if self.rule_key is not None or self.rule_change is not None:
            if self.expected_revision is None or len(self.model_dump(exclude_none=True)) != 2:
                raise ValueError("规则操作须单独提交并携带当前修订号")
            return self
        if all(value is None for value in (self.enabled, self.state, self.text, self.restore_revision, self.confirm)):
            raise ValueError("请提供记忆修改内容")
        if self.restore_revision is not None and any(value is not None for value in (self.enabled, self.state, self.text, self.confirm)):
            raise ValueError("回滚不能同时修改内容")
        return self


class MemoryCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    text: str = Field(min_length=1, max_length=1200)
    kind: Literal["decision", "correction", "failure", "rejected"] = "decision"


@router.post("/memories", status_code=201)
async def add_memory(request: Request, pid: str, body: MemoryCreate):
    item = storage(request, pid).memory.add(pid, body.text, body.kind)
    request.app.state.services.bus.publish("project.memory", pid, {})
    return item


@router.patch("/memories/{mid}")
async def edit_memory(request: Request, pid: str, mid: str, body: MemoryIn):
    store = storage(request, pid)
    try:
        item = store.memory.update(pid, mid, **body.model_dump(exclude_none=True))
        request.app.state.services.bus.publish("project.memory", pid, {})
        item.pop("rule_proposals", None)
        return item
    except KeyError:
        raise HTTPException(404, "项目记忆不存在") from None
    except LibraryConflict as error:
        raise HTTPException(409, str(error)) from None
    except ValueError as error:
        raise HTTPException(400, str(error)) from None


@router.get("/memories/dreams")
async def dreams(request: Request, pid: str):
    store = storage(request, pid)
    log = store.memory.dream_log(pid)
    workspace = request.app.state.services.workspaces.get(pid)
    return {"auto_dream": workspace["auto_dream"], "last_scan_at": log["last_scan_at"],
            "batches": list(reversed(log["batches"]))}


@router.post("/memories/dream")
async def dream(request: Request, pid: str):
    batch = storage(request, pid).memory.dream(pid)
    if batch["changes"]:
        request.app.state.services.bus.publish("project.memory", pid, {"dream": batch["id"]})
    return batch


@router.post("/memories/dreams/{did}/undo")
async def undo_dream(request: Request, pid: str, did: str):
    try:
        batch = storage(request, pid).memory.undo_dream(pid, did)
    except KeyError:
        raise HTTPException(404, "整理记录不存在") from None
    except ValueError as error:
        raise HTTPException(409, str(error)) from None
    request.app.state.services.bus.publish("project.memory", pid, {"dream": did})
    return batch


@router.post("/versions/{vid}/restore")
async def restore(request: Request, pid: str, vid: str, body: RestoreIn):
    return await apply_restore(request, pid, lambda history: history.restore(pid, vid, body.expected_revision))


async def apply_restore(request, pid, operation, *, undo=False):
    store = storage(request, pid)
    services = request.app.state.services

    def write():
        with store._lock:
            if store.has_active_runs(pid, statuses=None if undo else EXECUTING | {"interrupted"}):
                raise HTTPException(409, "请先结束或取消本项目的运行，再恢复工程版本")
            result = operation(store.history)
            store.update_project(pid, history_error="")
            return result, services.refresh_preview(pid)

    lease = None
    try:
        lease = RunLease(store.project_dir(pid) / "runtime" / "project")
        result, project = await run_in_threadpool(write)
        services.console.pop(pid, None)
        services.bus.publish("project.restored", pid, result)
        services.bus.publish("project.updated", pid, project)
        return result
    except KeyError:
        raise HTTPException(404, "版本不存在") from None
    except (FileConflictError, HistoryError, RecoveryRequired) as error:
        raise HTTPException(409, str(error)) from None
    except OSError as error:
        raise HTTPException(409, "恢复尚未完成，已保留恢复前备份；请检查工程目录的访问权限后重试") from error
    finally:
        if lease:
            lease.close()
