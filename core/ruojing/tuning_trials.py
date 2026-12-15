"""Run a browser page against a staged tuning file and keep it out of delivery evidence."""
import json
import uuid

from pydantic import BaseModel, ConfigDict, Field

from .game_tuning import FILE
from .iteration import ensure_idle
from .play_lab import Receipt
from .play_lab_search import MAX_ROUTE_MS
from .playtest_dependencies import DependencyTrace
from .playtesting import DEVICE_INPUTS, KEYS, PlayScenario, ReplayScenario, gameplay_checks, scenario_key
from .project_baselines import RecordedEvent, recorded_steps
from .storage import _atomic_write, content_revision, safe_join
from .verification import assert_revision


class TuningDemo(BaseModel):
    """Only the input trace crosses from a live preview into a four-way trial."""
    model_config = ConfigDict(extra="forbid")
    events: list[RecordedEvent] = Field(min_length=1, max_length=40)
    width: int = Field(ge=320, le=1920, strict=True)
    height: int = Field(ge=320, le=1200, strict=True)
    seed: int = Field(ge=0, le=4294967295, strict=True)

    def route(self):
        check_demo_inputs(self.events)
        steps, _ = recorded_steps(self.events)
        route = PlayScenario(name="平行试玩 · 现场示范", steps=steps, seed=self.seed, width=self.width, height=self.height)
        if route.step_budget_ms() > MAX_ROUTE_MS:
            raise ValueError("四组对照每条路线的操作预算为 20 秒，请缩短示范。")
        return route


def check_demo_inputs(events):
    if any(event.kind not in DEVICE_INPUTS["desktop"] or event.kind == "key" and event.code not in KEYS
           or event.state is not None for event in events):
        raise ValueError("共创示范只接受桌面键盘和点击操作，请勿附带游戏状态。")


def guard_scenario(baseline):
    schema = ReplayScenario if baseline.get("source") in {"template", "example"} else PlayScenario
    guard = schema.model_validate(baseline["scenario"])
    if guard.entry != "index.html" or guard.visual_setup or guard.standalone or guard.audio_check:
        raise ValueError(f"「{guard.name}」不是可在调参副本中完整验证的普通基线，不能采用。")
    return guard


def guard_problem(report, route):
    checks = gameplay_checks(report)
    inputs = [step.action if step.action != "wait" else "key" for step in route.steps
              if step.action in DEVICE_INPUTS[route.device] or step.hold]
    if (report["ok"] and checks and all(check["passed"] for check in checks) and report.get("tuning_loaded") is True
            and not report.get("blocked_inputs") and not report.get("blocked_requests") and not report.get("control_settle_timeouts")
            and inputs and report["input_actions"] == inputs and len(checks) == sum(bool(step.expect) for step in route.steps)
            and len(report["steps"]) == len(route.steps)
            and all(not row.get("reloaded") and row.get("action") == step.model_dump()
                    for row, step in zip(report["steps"], route.steps))):
        return None
    failures = []
    for check in checks:
        if check["passed"]:
            continue
        where = f'第 {check["step"] + 1} 步' if type(check.get("step")) is int else ""
        if check.get("label"):
            where += f'「{check["label"]}」'
        field = "页面文字" if check.get("source") == "text" else check["path"]
        op = check["operator"]
        if op in {"changed", "unchanged"}:
            expected = "发生变化" if op == "changed" else "保持不变"
        else:
            operator = {"equals": "等于", "not_equals": "不等于", "greater_than": "大于", "less_than": "小于",
                        "contains": "包含"}.get(op, op)
            expected = f'{operator} {json.dumps(check["value"], ensure_ascii=False)}'
        actual = "未观测" if check["actual"] is None else json.dumps(check["actual"], ensure_ascii=False)
        failures.append(f"{where} {field} 预期{expected}，实际 {actual}".strip())
    # A missed ending can hide the restart button. Surface the failed requirement first.
    return "；".join(failures or report["errors"])[:360] or "参数加载、输入或断言未能核实。"


def check_trial(report, pid, revision, route, source, metadata):
    base = f'/files/{pid}/runtime/playtests/{report["id"]}'
    env = report.get("capture_environment", {})
    mobile = route.device == "mobile"
    if (report["revision"] != revision or report.get("evidence_scope") != "choice_preview"
            or report.get("preview_source") != source or report.get(source) != metadata
            or report["report_url"] != base + "/report.json" or report["device"] != route.device
            or any(frame["url"] != base + "/" + frame["file"] for frame in report["screenshots"])
            or scenario_key(report["scenario"]) != scenario_key(route.model_dump()) or env.get("visual_setup")
            or env.get("seed") != route.seed or env.get("width") != (route.width or (390 if mobile else 1440))
            or env.get("height") != (route.height or (844 if mobile else 900))):
        raise ValueError("调参报告的版本、参数、输入或回放环境不匹配。")


async def run_trial(services, pid, browser, playable, manifest, revision, route, payload, source, metadata, runner):
    from .tools.playtest import describe_screenshots

    store = services.storage
    identity = "pt_" + uuid.uuid4().hex
    relative = "runtime/playtests/" + identity
    output = safe_join(store.project_dir(pid), relative)
    base = f"/files/{pid}/{relative}"
    if content_revision(payload) != metadata["tuning_sha"]:
        raise ValueError("试玩参数与计划不一致。")
    (playable / FILE).write_bytes(payload)
    dependencies = DependencyTrace({**manifest, FILE: {"hash": metadata["tuning_sha"]}})
    async with services.lanes.use("engine"):
        ensure_idle(store, pid)
        assert_revision(store, pid, revision)
        report = await runner(browser, playable, output, route, allowed_files=manifest,
                              dependency_trace=dependencies, source_locations=False, require_performance=False)
    assert_revision(store, pid, revision)
    report.update(id=identity, revision=revision, scenario=route.model_dump(), report_url=base + "/report.json",
                  evidence_scope="choice_preview", preview_source=source, tuning_loaded=dependencies.verified_load(FILE))
    report[source] = {**metadata, "group": metadata.get("group") or identity}
    describe_screenshots(output, base, report["screenshots"])
    raw = json.dumps(report, ensure_ascii=False, indent=2).encode("utf-8")
    _atomic_write(output / "report.json", raw)
    return report, Receipt(id=identity, report_sha=content_revision(raw))
