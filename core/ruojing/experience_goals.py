"""A creator-selected question, separate from game files, release gates and model budgets."""
import hashlib
import json
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .capabilities import BROWSER_ENGINES
from .events import now
from .iteration import ensure_idle, feedback_items
from .playtesting import gameplay_checks, scenario_key
from .project_baselines import MAX_BASELINES
from .storage import FileConflictError, _write_json, new_id, safe_join
from .web_artifact import DSL_ENTRY, web_build_files


class GoalLock(BaseModel):
    id: str
    revision: int
    name: str
    device: Literal["desktop", "mobile"]
    fingerprint: str


class ProjectExperienceGoal(BaseModel):
    id: str
    question: str
    created_at: str
    created_revision: str
    locks: list[GoalLock]


class GoalArchive(BaseModel):
    id: str
    question: str
    ended_at: str


class _Book(BaseModel):
    generation: int = 0
    goal: ProjectExperienceGoal | None = None
    history: list[GoalArchive] = Field(default_factory=list)


class GoalCheck(BaseModel):
    id: str
    status: Literal["pending", "stale", "changed", "passed", "failed", "unverified"]
    detail: str
    first_failure: int | None = None  # zero-based browser step
    evidence_id: str | None = None


class GoalObservation(BaseModel):
    id: str
    decision: Literal["keep", "adjust", "stop"]
    reason: str
    created_at: str


class ExperienceProgress(BaseModel):
    revision: str
    snapshot: str
    goal: ProjectExperienceGoal | None
    history: list[GoalArchive]
    options: list[GoalLock]
    checks: list[GoalCheck]
    human: GoalObservation | None
    status: Literal["empty", "pending", "review", "adjust", "stopped", "confirmed"]


class GoalSnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: str = Field(pattern=r"^[a-f0-9]{64}$")
    expected_snapshot: str = Field(pattern=r"^[a-f0-9]{64}$")


class UpdateExperienceGoal(GoalSnapshot):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    question: str = Field(min_length=2, max_length=600)
    baseline_ids: list[str] = Field(max_length=MAX_BASELINES)

    @model_validator(mode="after")
    def unique_locks(self):
        if len(set(self.baseline_ids)) != len(self.baseline_ids):
            raise ValueError("体验锁不能重复选择")
        return self


def _digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode()).hexdigest()


def _path(store, pid):
    return safe_join(store.project_dir(pid), "experience-goal.json")


def _book(store, pid):
    path = _path(store, pid)
    return _Book.model_validate_json(path.read_bytes()) if path.exists() else _Book()


def _epoch(store, pid):
    # Even a restore to byte-identical content requires a fresh observation.
    # Adding a normal version or saving feedback does not invalidate other work.
    return sorted(row["id"] for row in store.history.list(pid) if row["kind"] == "restore")


def _stamp(store, pid, goal, revision):
    return _digest([pid, goal.id, revision, _epoch(store, pid)])


def _observations(items, pid, goal):
    return [row for row in items if row.get("confirmed") is True
            and row.get("project_id") == pid and row.get("experience_goal_id") == goal.id]


@dataclass(frozen=True)
class FeedbackContext:
    """Evaluate a whole list against the same project and restore history."""
    revision: str
    target: dict | None = None
    stop_id: str | None = None

    def current(self, item):
        if item.get("revision") != self.revision:
            return False
        if not item.get("experience_goal_token"):
            return True
        if self.stop_id:
            return item["id"] == self.stop_id
        return bool(self.target and item.get("experience_goal_id") == self.target["id"]
                    and item["experience_goal_token"] == self.target["token"])


def feedback_context(store, pid, revision, items=None):
    """A stop remains visible, but earlier edits for the stopped goal expire."""
    try:
        goal = _book(store, pid).goal
    except (ValueError, OSError):
        # Keep unlinked observations usable. The goal endpoint reports the
        # damaged file and all links remain invalid until it can be read.
        return FeedbackContext(revision)
    if not goal:
        return FeedbackContext(revision)
    selected = _observations(feedback_items(store, pid) if items is None else items, pid, goal)
    stop = next((item for item in reversed(selected) if item["decision"] == "stop"), None)
    if stop:
        return FeedbackContext(revision, stop_id=stop["id"])
    target = dict(id=goal.id, question=goal.question, token=_stamp(store, pid, goal, revision))
    return FeedbackContext(revision, target=target)


def _options(store, pid):
    engine = store.get_project(pid)["engine"]
    if engine not in BROWSER_ENGINES:
        return []
    result = []
    for lock in store.baselines.regression_items(pid):
        scenario = lock["scenario"]
        # record_playtest stores the resolved DSL entry even for a legacy
        # lock that specified the default "index.html".
        if engine == "dsl" and scenario.get("entry", "index.html") == "index.html":
            scenario = dict(scenario, entry=DSL_ENTRY)
        result.append(GoalLock(id=lock["id"], revision=lock["revision"], name=scenario["name"],
                               device=scenario["device"], fingerprint=_digest(scenario_key(scenario))))
    return result


def _state(store, pid):
    book = _book(store, pid)
    revision = store.game_revision(pid)
    options = _options(store, pid)
    goal = book.goal
    selected = _observations(feedback_items(store, pid), pid, goal) if goal else []
    stamp = _stamp(store, pid, goal, revision) if goal else None
    # A deliberate stop applies to the whole direction. All other observations
    # expire when their source content or restoration changes.
    latest = next((row for row in reversed(selected) if row["decision"] == "stop"
                   or row.get("experience_goal_token") == stamp and row["revision"] == revision), None)
    human = GoalObservation.model_validate(latest) if latest else None
    snapshot = _digest([pid, book.generation, stamp, revision, [o.model_dump() for o in options],
                        human.id if human else None])
    return book, ExperienceProgress(revision=revision, snapshot=snapshot, goal=goal, history=book.history[-8:][::-1],
        options=options, checks=[], human=human, status="empty" if not goal else "pending"), stamp


def _compare(progress, expected):
    if progress.revision != expected.expected_revision or progress.snapshot != expected.expected_snapshot:
        raise FileConflictError("工程、体验目标、体验锁或反馈已变化，请刷新后重新核对")


def change_goal(store, pid, body):
    """Caller holds the project lease. Archival never edits a game or a baseline."""
    with store._lock:
        ensure_idle(store, pid)
        book, progress, _ = _state(store, pid)
        _compare(progress, body)
        old = book.goal
        if isinstance(body, UpdateExperienceGoal):
            locks = [option for option in progress.options if option.id in body.baseline_ids]
            if len(locks) != len(body.baseline_ids):
                raise FileConflictError("体验锁已移除，请重新选择")
            if (old and old.question == body.question and old.locks == locks
                    and not (progress.human and progress.human.decision == "stop")):
                return
            book.goal = ProjectExperienceGoal(id=new_id("goal"), question=body.question, created_at=now(),
                                              created_revision=progress.revision, locks=locks)
        else:
            book.goal = None
        if old:
            book.history.append(GoalArchive(id=old.id, question=old.question, ended_at=now()))
        book.generation += 1
        if store.game_revision(pid) != progress.revision:
            raise FileConflictError("保存期间工程已变化，请刷新后重新核对")
        _write_json(_path(store, pid), book.model_dump())


def goal_report_path(store, pid):
    return safe_join(store.project_dir(pid), "runtime/experience-goal-replay.json")


def replay_selection(store, pid, expected):
    """Validate inside the existing replay lease, both before and after the batch."""
    _, progress, stamp = _state(store, pid)
    _compare(progress, expected)
    if (not progress.goal or not progress.goal.locks
            or progress.human and progress.human.decision == "stop"):
        raise FileConflictError("当前目标没有可复测的体验锁")
    if any(lock not in progress.options for lock in progress.goal.locks):
        raise FileConflictError("所选体验锁已被替换或移除，请编辑目标并重新选择")
    return {lock.id for lock in progress.goal.locks}, stamp


def _check(store, pid, lock, row, revision):
    from .tools.playtest import verify_playtest_files

    if not row or row.get("baseline_revision") != lock.revision:
        return GoalCheck(id=lock.id, status="pending", detail="等待复测")
    evidence = row.get("evidence")
    if not evidence:
        detail = row.get("detail") if row.get("status") == "unverified" else None
        return GoalCheck(id=lock.id, status="unverified", detail=str(detail or "缺少试玩报告，请重新复测")[:220])
    try:
        saved = verify_playtest_files(store, pid, evidence)
        if (saved["revision"] != revision or saved["device"] != lock.device
                or _digest(scenario_key(saved["scenario"])) != lock.fingerprint
                or saved.get("evidence_scope") or saved.get("blocked_requests")):
            raise ValueError("试玩范围不符")
        checks = gameplay_checks(saved)
        failures = [check for check in saved["checks"] if not check["passed"]]
        first = next((check["step"] for check in failures if type(check.get("step")) is int), None)
        if first is None:
            first = next((step["index"] for step in saved["steps"] if step.get("error")), None)
        status = "unverified"
        inputs = {"touch"} if lock.device == "mobile" else {"key", "click"}
        count = sum(bool(step.get("expect")) for step in saved["scenario"]["steps"])
        if (row["status"] == "passed" and saved["ok"] and not failures and not saved["errors"]
                and inputs.intersection(saved["input_actions"]) and len(checks) == count > 0):
            status = "passed"
        elif row["status"] == "failed" and not saved["ok"]:
            status = "failed"
        if status == "passed":
            detail = f"{len(checks)} 项玩法断言通过"
        elif status == "failed":
            detail = str(row["detail"])[:220]
        else:
            detail = "操作或断言证据不完整，请重新复测"
        return GoalCheck(id=lock.id, status=status, detail=detail, first_failure=first, evidence_id=saved["id"])
    except (KeyError, ValueError, OSError, TypeError, AttributeError):
        return GoalCheck(id=lock.id, status="unverified", detail="原始报告或截图无法核对，请重新复测")


def _checks(store, pid, progress, stamp):
    if not progress.goal or not progress.goal.locks:
        return []
    reports = []
    try:
        if store.get_project(pid)["engine"] == "dsl":
            web_build_files(store, pid, progress.revision)
        for path in (goal_report_path(store, pid), store.baselines.replay_path(pid)):
            if not path.exists():
                continue
            report = json.loads(path.read_bytes())
            if report.get("experience_goal_id") == progress.goal.id:
                if not isinstance(report.get("completed_at"), str):
                    raise ValueError("缺少复测时间")
                reports.append(report)
        latest = max(reports, key=lambda r: r["completed_at"], default={})
        entries = latest["results"] if latest else []
        if not isinstance(entries, list):
            raise ValueError("复测结果格式错误")
        rows = {item["baseline_id"]: item for item in entries}
        if len(rows) != len(entries) or any(not isinstance(identity, str) for identity in rows):
            raise ValueError("体验锁记录缺失或重复")
    except FileConflictError as error:
        return [GoalCheck(id=lock.id, status="unverified", detail=str(error)) for lock in progress.goal.locks]
    except (ValueError, OSError, AttributeError, TypeError, KeyError):
        return [GoalCheck(id=lock.id, status="unverified", detail="复测记录损坏，请重新复测")
                for lock in progress.goal.locks]
    stale = latest and (latest.get("experience_goal_token") != stamp or latest.get("revision") != progress.revision)
    checks = []
    for lock in progress.goal.locks:
        if lock not in progress.options:
            checks.append(GoalCheck(id=lock.id, status="changed", detail="体验锁已更换或移除，请重新选择"))
        elif stale:
            checks.append(GoalCheck(id=lock.id, status="stale", detail="旧版记录，本版待复测"))
        else:
            checks.append(_check(store, pid, lock, rows.get(lock.id), progress.revision))
    return checks


def goal_progress(store, pid):
    with store._lock:
        _, progress, stamp = _state(store, pid)
    if not progress.goal:
        return progress
    # Verify original report and screenshot bytes outside the storage lock.
    progress.checks = _checks(store, pid, progress, stamp)
    decision = progress.human.decision if progress.human else None
    if decision == "stop":
        progress.status = "stopped"
    elif decision == "adjust" or any(c.status == "failed" for c in progress.checks):
        progress.status = "adjust"
    elif all(c.status == "passed" for c in progress.checks):
        progress.status = "confirmed" if decision == "keep" else "review"
    with store._lock:
        if _state(store, pid)[1].snapshot != progress.snapshot:
            raise FileConflictError("核对期间项目已变化，请刷新体验目标")
    return progress
