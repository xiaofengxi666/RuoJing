"""Compare one changed input using two isolated, non-delivery playtests."""
import json

from pydantic import Field

from .capabilities import BROWSER_ENGINES
from .iteration import ensure_idle
from .operations import OperationError
from .playtesting import DEVICE_INPUTS, PlayScenario
from .project_baselines import RecordedEvent, RecordedTraceIn, recorded_steps
from .runtime.rollout import RunLease
from .runtime.tools import ToolContext, ToolFailure
from .storage import _write_json, content_revision, safe_join
from .verification import assert_revision
from .web_artifact import DSL_ENTRY
from .world.state import read_state


class BranchComparisonIn(RecordedTraceIn):
    seed: int = Field(123, ge=0, le=4294967295, strict=True)
    fork_index: int = Field(ge=0, le=63, strict=True)
    replacement: RecordedEvent


def branch_receipt_path(store, pid):
    return safe_join(store.project_dir(pid), "runtime/last-playtest-branches.json")


def _target(event):
    if event.kind == "key":
        return event.kind, event.code
    return event.kind, event.selector or (event.x, event.y)


def branch_scenarios(body, engine):
    if engine not in BROWSER_ENGINES:
        raise ValueError("时光机仅支持 Web 和 DSL 的网页版本")
    if body.fork_index >= len(body.events):
        raise ValueError("分岔点超出录制范围")
    if any(event.kind not in DEVICE_INPUTS[body.device] for event in [*body.events, body.replacement]):
        raise ValueError("请选择与设备匹配的录制操作")
    original = body.events[body.fork_index]
    if _target(original) == _target(body.replacement):
        raise ValueError("请换一个不同的操作")
    alternate = body.events.copy()
    alternate[body.fork_index] = body.replacement.model_copy(update={"t": original.t, "duration_ms": original.duration_ms})
    scenarios = []
    for name, events in (("时光机 · 原路线", body.events), ("时光机 · 分支", alternate)):
        steps, positions = recorded_steps(events)
        fork = positions[body.fork_index]
        priority = [fork, len(steps) - 1, max(0, fork - 1), *positions[body.fork_index:]]
        for index in list(dict.fromkeys(priority))[:7]:
            steps[index].capture = True
        scenarios.append(PlayScenario(name=name, entry=DSL_ENTRY if engine == "dsl" else "index.html",
                                      device=body.device, width=body.width, height=body.height, seed=body.seed, steps=steps))
    return scenarios, positions


def _state(observation, dsl):
    state = observation.get("state")
    if dsl and isinstance(state, dict):
        return {key: value for key, value in state.items() if key != "time"}
    return state


def _sample(observation, url, dsl):
    state = _state(observation, dsl)
    reading = read_state({**observation, "state": state}, ignored=())
    text = (observation.get("text") or "").strip()[:600] if not reading.fields else ""
    sample = dict(fields=reading.fields, text=text, frame_url=url,
                  truncated=reading.truncated, dropped_paths=reading.dropped_paths)
    # A null-only payload cannot establish an observation. Once there is a
    # readable state, retain its nulls and empty containers in the comparison.
    if (reading.fields or reading.truncated or reading.collections) and not reading.error:
        sample["state_sha"] = content_revision(_signature(state).encode())
    return sample


def _trace(report, positions, fork):
    frames = {shot["step_index"]: shot["url"] for shot in report["screenshots"]}
    observations = [report["initial"], *(step["observation"] for step in report["steps"])]
    dsl = report.get("scenario", {}).get("entry") == DSL_ENTRY
    samples = [_sample(observation, frames.get(index - 1), dsl) for index, observation in enumerate(observations)]
    return dict(before=samples[fork], steps=[samples[index + 1] for index in positions], report_url=report["report_url"])


def _signature(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False)


def _compare(reports, traces, fork, fork_index):
    prefixes = []
    for report in reports:
        if any(row.get("reloaded") for row in report["steps"]):
            return "unverified", None, "操作中页面重新加载，无法确定两条路线的连续状态。请缩短回放范围。"
        if report.get("control_settle_timeouts"):
            return "unverified", None, "部分控件未稳定，无法可靠对照。请检查游戏过渡或重新录制。"
        observations = [report["initial"], *(step["observation"] for step in report["steps"])]
        if any(item.get("stateError") for item in observations):
            return "unverified", None, "游戏状态读取异常，请查看回放报告。"
        dsl = report.get("scenario", {}).get("entry") == DSL_ENTRY
        prefix = [(_state(item, dsl), item.get("text")) for item in observations[:fork + 1]]
        if any(not state and not (text or "").strip() for state, text in prefix):
            return "unverified", None, "缺少分岔前的状态或页面文字，只能查看画面。"
        prefixes.append(_signature(prefix))
    if prefixes[0] != prefixes[1]:
        return "unverified", None, "分岔前的状态或文字已经不同，不能把差异归因于这一步。"
    original, alternate = traces
    first = None
    for index in range(fork_index, len(original["steps"])):
        pair = [trace["steps"][index] for trace in (original, alternate)]
        values = [item.get("state_sha") or item["fields"] for item in pair]
        if any(not value and not item["text"] for value, item in zip(values, pair)) or bool(values[0]) != bool(values[1]):
            return "unverified", None, f"第 {index + 1} 步缺少可对照的状态或页面文字。"
        if first is None and _signature(values[0] or pair[0]["text"]) != _signature(values[1] or pair[1]["text"]):
            first = index
    if first is not None:
        return "changed", first, f"第 {first + 1} 步首次观察到差异。"
    return "matched", None, "所测字段或页面文字未见差异，不代表所有游戏行为相同。"


def recheck_branch_pair(original, alternate):
    left, right = original["scenario"], alternate["scenario"]
    if ({key: value for key, value in left.items() if key not in {"steps", "name"}}
            != {key: value for key, value in right.items() if key not in {"steps", "name"}}):
        raise ValueError("两条路线的回放条件不一致")
    differences = [index for index, (first, second) in enumerate(zip(left["steps"], right["steps"], strict=True))
                   if first != second]
    if len(differences) != 1 or right["steps"][differences[0]]["action"] == "wait":
        raise ValueError("需要只替换一次操作的时光机对照")
    positions = [index for index, step in enumerate(left["steps"]) if step["action"] != "wait"]
    fork = differences[0]
    fork_index = positions.index(fork)
    traces = [_trace(report, positions, fork) for report in (original, alternate)]
    status, first_difference, _ = _compare((original, alternate), traces, fork, fork_index)
    if status == "unverified":
        raise ValueError("两条路线无法可靠对照")
    return fork_index, first_difference


async def compare_branches(services, pid, body: BranchComparisonIn):
    from .tools.playtest import CHOICE_PREVIEW_KEY, record_playtest, verify_playtest_files

    store = services.storage
    scenarios, positions = branch_scenarios(body, store.get_project(pid)["engine"])
    revision = body.expected_revision
    lease = RunLease(store.project_dir(pid) / "runtime" / "project")
    try:
        context = ToolContext(services, pid, role="playtester", verification_revision=revision,
                              active_call_key=CHOICE_PREVIEW_KEY + "timeline")
        reports, receipts = [], []
        for scenario in scenarios:
            ensure_idle(store, pid)
            assert_revision(store, pid, revision)
            try:
                evidence, _ = await record_playtest(context, scenario)
            except (OperationError, ToolFailure) as error:
                raise ValueError(str(error)) from None
            assert_revision(store, pid, revision)
            report = verify_playtest_files(store, pid, evidence, allow_preview=True)
            if (not report["ok"] or report.get("blocked_inputs") or report.get("blocked_requests")
                    or len(report["input_actions"]) != len(body.events) or not report.get("initial")
                    or len(report["steps"]) != len(scenario.steps) or not all(step.get("observation") for step in report["steps"])):
                detail = "；".join(report["errors"])[:400] or "操作未完整执行或资源被阻止"
                raise ValueError(f"{scenario.name} 回放未完成：{detail}。可尝试提前结束回放。")
            reports.append(report)
            receipts.append(dict(id=evidence["id"], report_sha=evidence["report_sha"]))
        fork = positions[body.fork_index]
        traces = [_trace(report, positions, fork) for report in reports]
        status, first_difference, detail = _compare(reports, traces, fork, body.fork_index)
        with store._lock:
            assert_revision(store, pid, revision)
            _write_json(branch_receipt_path(store, pid), dict(revision=revision, status=status, routes=receipts))
        return dict(revision=revision, seed=body.seed, status=status, detail=detail, first_difference=first_difference,
                    original=traces[0], alternate=traces[1])
    finally:
        lease.close()
