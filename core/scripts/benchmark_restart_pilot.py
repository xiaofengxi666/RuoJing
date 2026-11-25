"""Probe two prompt edits on fix-restart, then compare a frozen composition on held-out tasks."""
import argparse
import asyncio
import copy
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ruojing import benchmark_snapshot, skill_trials
from ruojing.benchmark import expected_check_names, run_case, save, suite
from ruojing.benchmark_effects import arm_result, budget_stop, delivery_effect, delivery_pair, effect_markdown
from ruojing.config import Settings
from ruojing.engines.web import WebEngine
from ruojing.harness_benchmark import EVALUATED_RUN_STATUSES, conditions, execution_order, provenance
from ruojing.harness_check import validate
from ruojing.llm import ChatResult, ToolCall
from ruojing.runtime.harness import HarnessSnapshot, digest, load_harness
from ruojing.runtime.rollout import RunLease
from ruojing.storage import _atomic_write

GUIDE = "修改状态转换时，先读出入口函数，记录受影响的状态字段，再用一次局部编辑更新并核对该函数。"
ROLE = "涉及新一局时，沿开始和重开入口检查初始化函数，逐项核对位置、计数与可见界面是否同步。"
DEVELOPMENT = "fix-restart"
HOLDOUTS = ("fix-mobile-layout", "extend-input-module")


def variant(base, name, edits):
    content = base.content
    if "guide" in edits:
        guide = content["tool_guides"]["edit_file"]
        guide["instructions"] += "\n" + GUIDE
        guide["version"] += 1
    if "role" in edits:
        content["roles"]["web_engineer"]["prompt"] += "\n" + ROLE
    return HarnessSnapshot.create(name, content)


def request_inputs(messages, tools):
    return dict(guide=any(tool["function"]["name"] == "edit_file" and GUIDE in tool["function"]["description"]
                          for tool in tools or []),
                role=any(m["role"] == "system" and ROLE in str(m["content"]) for m in messages))


class ControlledRestart:
    """Same deterministic responder in every arm. It knows only one local state edit."""
    async def chat(self, messages, tools=None, **kwargs):
        exposed = {t["function"]["name"] for t in tools or []}
        outputs = [m for m in messages if m["role"] == "tool"]
        calls = []
        old = "x = 0; y = 0; render();"
        if "read_file" in exposed and not outputs:
            calls.append(ToolCall("read", "read_file", json.dumps({"path": "src/main.js"})))
        elif "edit_file" in exposed and len(outputs) == 1 and old in str(outputs[0]["content"]):
            args = {"path": "src/main.js", "edits": [{"old": old, "new": "x = 0; y = 0; moves = 0; render();"}]}
            calls.append(ToolCall("edit", "edit_file", json.dumps(args)))
        return ChatResult(content="" if calls else "受控步骤结束。", tool_calls=calls,
                          usage=dict(prompt_tokens=50, completion_tokens=10))


def trial_summary(row):
    return row["pilot_record"]


def compare_trial(baseline, candidate, edits):
    matched = (baseline["observed"] and candidate["observed"] and baseline["before_revision"] == candidate["before_revision"]
               and all(candidate["configuration_requests"][name] for name in edits)
               and not any(baseline["configuration_requests"].values()))
    return delivery_pair(candidate["case"], 1, baseline, candidate, matched)


def write_report(output, report):
    effect = delivery_effect(report.get("pairs", []), len(HOLDOUTS))
    report["delivery_effect"] = effect
    save(output / "report.json", report)
    lines = ["# 重开提示词试点", "", f"执行模式 {report['mode']}，实验状态 {report['status']}。", "",
             effect_markdown(effect, report.get("pairs", []))]
    development = [r for r in report["records"] if r["case"] == DEVELOPMENT]
    if development:
        lines.extend(["", "## 重开修复开发题", "",
                      "| 提示 | 相对基线的交付效果 | 通过断言 | 请求 | Token |",
                      "| --- | --- | ---: | ---: | ---: |"])
        for row in development:
            label = row.get("development_comparison", {}).get("verdict", "基线")
            tokens = row["total_tokens"] if row["total_tokens"] is not None else "未知"
            requests = row["requests"] if row["requests"] is not None else "未知"
            lines.append(f"| [{row['arm']}]({row['evidence']}) | {label} | {row['passed_checks']}/{row['checks']} | {requests} | {tokens} |")
    for pair in report.get("pairs", []):
        lines.extend(["", "## " + pair["case"], ""])
        for arm, label in (("baseline", "基线"), ("candidate", "候选")):
            row = pair[arm]
            lines.append(f"- {label}通过 {row['passed_checks']}/{row['checks']} 项，"
                         + ("未通过 " + "、".join(row["failed_checks"]) if row["failed_checks"] else "全部通过")
                         + f"。 [逐题记录]({row['evidence']}) · [提示 {row['harness_sha'][:12]}](harnesses/{row['harness_id']}.json)")
    _atomic_write(output / "report.md", ("\n".join(lines) + "\n").encode("utf-8"))


async def pilot(output, browser, config, controlled, *, resume=False):
    spec = suite()
    cases = {case["id"]: case for case in spec["cases"]}
    base = load_harness()
    args = SimpleNamespace(max_requests=8, max_run_tokens=80000, timeout=120, execution_mode="expert",
                           input_price=None, output_price=None, currency="unknown", browser=browser)
    probes = {name: variant(base, name, [name]) for name in ("guide", "role")}
    expected = [[DEVELOPMENT, 1, arm] for arm in ("baseline", *probes, "composed")]
    expected += [[case, 1, arm] for index, case in enumerate(HOLDOUTS) for arm in execution_order(index)]
    binary = Path(browser)
    plan = dict(mode="controlled" if controlled else "live", development=DEVELOPMENT, holdouts=list(HOLDOUTS),
                runtime=provenance(), suite_sha=spec["sha256"], conditions=conditions(config, args),
                browser_binary=benchmark_snapshot.file_hash(binary) if binary.is_file() else None,
                **benchmark_snapshot.provenance(output), expected=expected,
                probe_snapshots={snapshot.id: snapshot.sha256 for snapshot in (base, *probes.values())})
    plan_sha = digest(plan)
    if resume:
        report = json.loads((output / "report.json").read_text("utf-8"))
        if report.get("plan_sha") != plan_sha or digest({k: report.get(k) for k in plan}) != plan_sha:
            raise ValueError("试点计划、候选、模型、预算或运行环境已改变")
        records = skill_trials.completed_trials(output, report, record_view=trial_summary)
        report.update(records=records, resumes=report["resumes"] + 1, status="running")
    else:
        report = dict(**plan, plan_sha=plan_sha, requests_upper_bound=len(expected) * args.max_requests,
                      snapshots={}, records=[], resumes=0, status="running")
    done = {(r["case"], r["repetition"], r["arm"]): r for r in report["records"]}

    def freeze(snapshot):
        checks = validate(snapshot)
        if not checks["ok"]:
            raise ValueError("Harness 校验失败：" + snapshot.id)
        path = output / "harnesses" / (snapshot.id + ".json")
        if path.exists():
            if HarnessSnapshot.restore(json.loads(path.read_text("utf-8"))) != snapshot:
                raise ValueError("冻结的候选提示已改变")
        elif snapshot.id in report["snapshots"]:
            raise ValueError("缺少已冻结的提示快照")
        else:
            save(path, snapshot.to_dict())
        if report["snapshots"].get(snapshot.id, snapshot.sha256) != snapshot.sha256:
            raise ValueError("候选摘要与计划不符")
        report["snapshots"][snapshot.id] = snapshot.sha256

    async def trial(case_id, arm, snapshot, original=None, edits=()):
        key = (case_id, 1, arm)
        if key in done:
            if done[key]["harness_sha"] != snapshot.sha256:
                raise ValueError("题组完成凭据引用了其他候选")
            return done[key]
        attempt, previous_calls, previous_tokens = skill_trials.prior_usage(output, key)
        folder = skill_trials.trial_directory(output, key, attempt)
        folder.mkdir()
        calls = skill_trials.TrialCalls(folder)
        remaining = copy.copy(args)
        remaining.max_requests -= len(previous_calls)
        remaining.max_run_tokens -= previous_tokens or 0
        if previous_tokens is None or min(remaining.max_requests, remaining.max_run_tokens) <= 0:
            row = dict(case=case_id, mode=report["mode"], success=False, run_status="interrupted",
                       error_type="UnconfirmedUsage" if previous_tokens is None else "BudgetExhausted",
                       model_requests=0, model_responses=0, usage_complete=True,
                       usage=dict(prompt_tokens=0, completion_tokens=0), model_calls=[])
        else:
            row = await run_case(cases[case_id], spec, folder, browser, config, remaining, harness=snapshot,
                                 observe_request=request_inputs, on_model_start=calls.start, on_model_call=calls.finish,
                                 controlled_provider=ControlledRestart() if controlled else None)
        if row["case"] != case_id:
            raise ValueError("题号与试点计划不同")
        row.update(repetition=1, arm=arm, attempt=attempt,
                   attempt_limits=dict(max_requests=remaining.max_requests, max_run_tokens=remaining.max_run_tokens))
        if previous_calls:
            row["prior_model_calls"] = previous_calls
        row["trial_totals"] = skill_trials.trial_totals(row, previous_calls, previous_tokens)
        inputs = {name: sum(c.get("configuration_inputs", {}).get(name) is True for c in row["model_calls"])
                  for name in ("guide", "role")}
        checks = (row.get("after") or {}).get("checks", {})
        observed = (row.get("mode") == report["mode"] and not row.get("replayed")
                    and (row.get("run_status") in EVALUATED_RUN_STATUSES or budget_stop(row)) and bool(row.get("before_revision"))
                    and row.get("suite_sha") == spec["sha256"] and row.get("conditions_sha") == digest(conditions(config, remaining))
                    and row.get("harness_sha") == snapshot.sha256
                    and all(row.get(k) == v for k, v in report["runtime"].items())
                    and (row.get("after") or {}).get("evaluated") is True
                    and set(checks) == expected_check_names(cases[case_id]["acceptance"])
                    and all(type(passed) is bool for passed in checks.values()) and not row.get("error_type")
                    and type(row.get("success")) is bool and bool(row.get("model_responses")))
        result = dict(arm_result(row, plan["conditions"]), case=case_id, repetition=1, arm=arm, attempt=attempt,
                      harness_id=snapshot.id, harness_sha=snapshot.sha256, before_revision=row.get("before_revision"),
                      after_revision=row.get("after_revision"), status=row.get("run_status"), success=row.get("success"),
                      observed=observed, configuration_requests=inputs, evidence=folder.name + "/result.json")
        if original:
            pair = compare_trial(original, result, edits)
            result["development_comparison"] = dict(verdict=pair["verdict"], gained_checks=pair["gained_checks"],
                lost_checks=pair["regressed_checks"], same_output=result["after_revision"] == original["after_revision"],
                request_delta=result["requests"] - original["requests"] if None not in (result["requests"], original["requests"]) else None,
                token_delta=result["total_tokens"] - original["total_tokens"] if None not in (result["total_tokens"], original["total_tokens"]) else None)
        if case_id in HOLDOUTS and result["failed_checks"]:
            row["failure_comparison"] = dict(case=case_id, project_id=row.get("project_id"), engine="web", role="web_engineer",
                                             report="../report.md#" + case_id)
        row["pilot_record"] = result
        skill_trials.commit_trial(output, key, attempt, plan_sha, row)
        report["records"].append(result)
        done[key] = result
        write_report(output, report)
        return result

    try:
        for snapshot in [base, *probes.values()]:
            freeze(snapshot)
        save(output / "report.json", report)
        original = await trial(DEVELOPMENT, "baseline", base)
        adopted = []
        for name, snapshot in probes.items():
            row = await trial(DEVELOPMENT, name, snapshot, original, [name])
            if compare_trial(original, row, [name])["comparable"] and row["delivered"]:
                adopted.append(name)
        report["selected_edits"] = adopted
        if not adopted:
            report["status"] = "no_qualified_probe"
            return report
        candidate = variant(base, "composed", adopted)
        freeze(candidate)
        write_report(output, report)
        row = await trial(DEVELOPMENT, "composed", candidate, original, adopted)
        if not compare_trial(original, row, adopted)["comparable"] or not row["delivered"]:
            report["status"] = "composition_failed"
            return report
        report["pairs"] = []
        for index, case_id in enumerate(HOLDOUTS):
            pair = {}
            for arm in execution_order(index):
                pair[arm] = await trial(case_id, arm, base if arm == "baseline" else candidate)
            a, b = pair["baseline"], pair["candidate"]
            report["pairs"].append(compare_trial(a, b, adopted))
        report["status"] = "completed" if all(p["comparable"] for p in report["pairs"]) else "incomplete"
        return report
    finally:
        if report["status"] == "running":
            report["status"] = "interrupted"
        write_report(output, report)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("controlled", "live"), default="controlled")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--browser")
    parser.add_argument("--resume", action="store_true", help="核验冻结计划和产物，沿用各组剩余额度继续执行")
    args = parser.parse_args()
    output = args.output.resolve()
    browser = args.browser or WebEngine(Settings(output / "discovery/settings.json")).browser()
    if not browser:
        parser.error("需要 Chromium 浏览器")
    config = dict(model="controlled-restart", max_tokens=4096, temperature=.2)
    if args.mode == "live":
        if not all(os.getenv(k) for k in ("RJ_TEST_URL", "RJ_TEST_MODEL", "RJ_TEST_KEY")):
            parser.error("live 模式需要 RJ_TEST_URL、RJ_TEST_MODEL 和 RJ_TEST_KEY")
        config.update(base_url=os.environ["RJ_TEST_URL"], model=os.environ["RJ_TEST_MODEL"], api_key=os.environ["RJ_TEST_KEY"])
    if args.resume:
        if not (output / "report.json").is_file() or not json.loads((output / "report.json").read_text("utf-8")).get("plan_sha"):
            parser.error("此目录没有支持续跑的试点计划和完成凭据")
    code = benchmark_snapshot.launch(__file__, output, resume=args.resume)
    if code is not None:
        return code
    lease = RunLease(output)
    try:
        report = asyncio.run(pilot(output, browser, config, args.mode == "controlled", resume=args.resume))
    finally:
        lease.close()
    print(report["status"], output / "report.json", flush=True)
    return 0 if report["status"] == "completed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
