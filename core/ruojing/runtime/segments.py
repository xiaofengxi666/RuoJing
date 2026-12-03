"""从已保存的运行记录推导分段进度，不改变调度、验收或交付判定。

运行被预算停下或未通过交付时，整体结果只有"未完成"。分段进度回答"走到了哪一步"：
规划 → 制作 → 验收 → 交付，前一段没过，后一段记为未到达。

每段状态：
- passed：本段全部有效任务成功；
- failed：本段已开始，至少一项未成功，或运行已结束而本段未完成；
- not_reached：前一段未通过，或本段任务尚未开始；
- not_applicable：本次运行没有这一段（例如单智能体没有独立验收任务）；
- None：旧记录缺少判断所需字段，保持未知，不当作零或失败。
"""
from .scheduler import optional_skip

VERSION = 1
SEGMENTS = ("plan", "build", "verify", "deliver")
VERIFIERS = frozenset({"qa", "playtester"})
_STARTED = frozenset({"running", "completed", "incomplete", "failed", "cancelled", "skipped", "waiting_for_user"})
_TERMINAL_RUN = frozenset({"completed", "incomplete", "failed", "cancelled"})


def _active(run):
    return [t for t in run.get("tasks") or [] if not t.get("superseded") and not optional_skip(t)]


def _verdict_passed(task):
    report = task.get("qa") if task["role"] == "qa" else task.get("experience")
    return bool(report and report.get("passed"))


def _task_segment(tasks, *, verifier=False):
    if not tasks:
        return dict(status="not_applicable", completed=0, total=0)
    done = [t for t in tasks if t["status"] == "completed" and (not verifier or _verdict_passed(t))]
    if len(done) == len(tasks):
        status = "passed"
    elif any(t["status"] in _STARTED for t in tasks):
        status = "failed"
    else:
        status = "not_reached"
    return dict(status=status, completed=len(done), total=len(tasks))


def segment_progress(run):
    """返回 {version, segments: {name: {...}}, passed, furthest, stop_reason}；不读文件、不修改 run。"""
    if "phase" not in run or "status" not in run:
        return dict(version=VERSION, segments={name: None for name in SEGMENTS}, passed=None, furthest=None,
                    stop_reason=run.get("pause_reason"))
    finished = run["status"] in _TERMINAL_RUN
    active = _active(run)
    segments = {}
    if active:
        segments["plan"] = dict(status="passed")
    elif finished:
        segments["plan"] = dict(status="failed")
    else:
        segments["plan"] = dict(status="not_reached")
    makers = [t for t in active if t["role"] not in VERIFIERS and not t.get("peer_review")]
    verifiers = [t for t in active if t["role"] in VERIFIERS]
    segments["build"] = _task_segment(makers)
    segments["verify"] = _task_segment(verifiers, verifier=True)
    if run["status"] == "completed":
        segments["deliver"] = dict(status="passed")
    elif finished:
        segments["deliver"] = dict(status="failed")
    else:
        segments["deliver"] = dict(status="not_reached")
    # 前一段没过，后面的段即使有零星完成的任务也不算通过：顺序是这个指标的含义。
    blocked = False
    for name in SEGMENTS:
        item = segments[name]
        if blocked and item["status"] in {"passed", "failed"}:
            item["status"] = "not_reached"
        if item["status"] in {"failed", "not_reached"}:
            blocked = True
    passed = sum(segments[name]["status"] == "passed" for name in SEGMENTS)
    furthest = next((name for name in reversed(SEGMENTS) if segments[name]["status"] == "passed"), None)
    return dict(version=VERSION, segments=segments, passed=passed, furthest=furthest,
                stop_reason=run.get("pause_reason"))
