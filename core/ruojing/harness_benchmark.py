"""Frozen two-arm Web comparisons using the existing benchmark runner and metrics."""
import copy
import json
import math
from collections import Counter
from pathlib import Path

from .benchmark_data import GRID_MEMORIES, valid_grid_selection
from .benchmark_effects import (arm_result, assertion_effect, assertion_markdown, budget_stop, delivery_effect,
                                delivery_pair, effect_markdown)
from .config import DEFAULTS
from .harness_check import validate
from .runtime.harness import digest, load_harness, runtime_fingerprint, web_runtime_files, web_runtime_fingerprint

ARMS = ("baseline", "candidate")
EVALUATED_RUN_STATUSES = frozenset({"completed", "failed", "incomplete"})
MODEL_FIELDS = ("model", "temperature", "max_tokens", "reasoning_effort", "explicit_cache", "model_limits")


def conditions(config, args):
    """Comparable settings without credentials or provider error text."""
    model = {key: copy.deepcopy(config.get(key)) for key in MODEL_FIELDS}
    if config.get("use_environment_proxy") is False:
        model["use_environment_proxy"] = False
    model["truncation_max_tokens"] = config.get("truncation_max_tokens", DEFAULTS["llm"]["truncation_max_tokens"])
    return dict(model=model,
                endpoint_sha=digest(config.get("base_url", "")),
                task_models={tier: getattr(args, tier + "_model", "") or "" for tier in ("routing", "focused", "complex")},
                execution_mode=getattr(args, "execution_mode", "team"), quality=getattr(args, "quality", "medium"), concurrency=1,
                creation_stage=getattr(args, "creation_stage", None),
                generation_options=copy.deepcopy(getattr(args, "generation_options", None)),
                production_route=getattr(args, "production_route", None) or "auto",
                agent_settings_comparison=dict(getattr(args, "compare_agent_settings", None) or {}),
                memory_fixture_sha=digest(GRID_MEMORIES) if getattr(args, "memory_fixture", None) == "grid-v1" else None,
                max_steps=20, max_requests=args.max_requests, timeout=args.timeout,
                max_run_tokens=getattr(args, "max_run_tokens", 0),
                pricing=dict(input=args.input_price, output=args.output_price,
                             cached_input=getattr(args, "cached_input_price", None), models=getattr(args, "model_prices", {})),
                knowledge=getattr(args, "knowledge", "off"), cloud_wiki=getattr(args, "cloud_wiki", "off"),
                game_wiki_revision=getattr(args, "game_wiki_revision", None), currency=args.currency,
                browser_sha=digest(str(getattr(args, "browser", ""))))


def check_options(args):
    selected = getattr(args, "harness", None)
    candidate = getattr(args, "compare_harness", None)
    skill = getattr(args, "compare_web_skill", None)
    settings = getattr(args, "compare_agent_settings", None)
    wiki = getattr(args, "cloud_wiki", "off")
    if getattr(args, "game_wiki_revision", None) is not None:
        from .knowledge_remote import _sha
        args.game_wiki_revision = _sha(args.game_wiki_revision).lower()
        if wiki == "off":
            raise ValueError("--cloud-wiki-revision 需要启用 --cloud-wiki")
    if wiki != "off" and args.mode != "live":
        raise ValueError("--cloud-wiki 需要 --mode live")
    if wiki != "off" and getattr(args, "knowledge", "off") == "compare":
        raise ValueError("--knowledge compare 对照本地知识时固定 --cloud-wiki off")
    if wiki == "compare" and (candidate or skill or settings):
        raise ValueError("--cloud-wiki compare 需要固定 Harness、Skill 和运行设置")
    if skill and candidate:
        raise ValueError("对照 Skill 正文时请固定同一个 Harness")
    if getattr(args, "aa", False):
        if candidate or skill or settings or wiki == "compare" or getattr(args, "knowledge", "off") == "compare":
            raise ValueError("--aa 让两组使用同一配置，不能同时指定其他对照")
        if args.mode != "live":
            raise ValueError("--aa 需要 --mode live")
    if getattr(args, "aa_report", None) and getattr(args, "aa", False):
        raise ValueError("AA 运行本身用于测量波动，不读取 --aa-report")
    if getattr(args, "aa_report", None) and not (candidate or settings):
        raise ValueError("--aa-report 需要 --compare-harness 或 --compare-agent-setting")
    if settings and (skill or candidate):
        raise ValueError("对照运行开关时请固定同一个 Harness 与 Skill 正文")
    if settings and args.mode != "live":
        raise ValueError("运行开关对照需要 --mode live；self-check 不执行 Agent")
    if settings and not getattr(args, "max_run_tokens", 0):
        # 两组须在同一个有限的整次运行预算内比较，避免一组靠不受限的补救“完成”。
        raise ValueError("运行开关对照需要设置 --max-run-tokens")
    candidate = candidate or settings or wiki == "compare" or getattr(args, "aa", False)
    if skill and args.mode != "live":
        raise ValueError("Skill 对照需要 --mode live；self-check 只验证判定器")
    if (selected or candidate) and args.mode != "live":
        raise ValueError("Harness 选择或对照需要 --mode live；self-check 不执行 Agent")
    if (candidate or skill) and getattr(args, "knowledge", "off") == "compare":
        raise ValueError("对照须固定 --knowledge off 或 on，不能同时改变知识设置")
    if (candidate or skill) and (getattr(args, "cassette_path", None) or getattr(args, "record_cassette", None)
                      or getattr(args, "replay_cassette", None)):
        raise ValueError("对照不支持 cassette 录制或回放；请单独进行协议回归")


def freeze(args):
    """Load and lint both arms before any task/model call; later disk edits are irrelevant."""
    check_options(args)
    if args.mode != "live":
        return {}, {}
    sources = {"baseline": getattr(args, "harness", None)}
    if getattr(args, "compare_harness", None):
        sources["candidate"] = args.compare_harness
    snapshots, checks = {}, {}
    for arm, source in sources.items():
        directory = Path(source).resolve() if source else None
        snapshot = load_harness(directory=directory)
        check = validate(snapshot, directory=directory, route=getattr(args, "production_route", None)
                         or snapshot.content.get("web_route") or "auto")
        if not check["ok"]:
            errors = "; ".join(item["source"] + ": " + item["message"] for item in check["issues"] if item["level"] == "error")
            raise ValueError(f"{arm} Harness 校验失败：{errors}")
        snapshots[arm], checks[arm] = snapshot, check
    return snapshots, checks


def aa_reference(path):
    """Load calibration from a finished run of two identical frozen Harness configurations."""
    try:
        report = json.loads(Path(path).read_text("utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise ValueError(f"无法读取 AA 报告 {path}") from error
    compared = report.get("harness_comparison") or {}
    effect = compared.get("assertion_effect") or {}
    spread = effect.get("pair_spread")
    if (report.get("aa") is not True or report.get("mode") != "live" or report.get("cassette")
            or report.get("status") != "completed" or not compared.get("identical_content")
            or not compared.get("complete") or not compared.get("usage_complete")
            or not effect.get("complete") or type(spread) not in (int, float)
            or not math.isfinite(spread) or not 0 <= spread <= 1):
        raise ValueError("--aa-report 须是已完成的 AA 运行（--aa）的 report.json，且配对断言及真实模型用量完整")
    return dict(path=str(Path(path).resolve()), noise=spread, pairs=effect["matched_pairs"],
                conditions_sha=report.get("conditions_sha"), suite_sha=(report.get("suite") or {}).get("sha256"),
                runtime=report["runtime"], harness_sha=report["harnesses"]["baseline"]["harness_sha"],
                cases=sorted({row["case"] for row in report["expected"]}))


def execution_order(pair_index):
    return ARMS if pair_index % 2 == 0 else tuple(reversed(ARMS))


def provenance():
    from .tools import builtin, knowledge, playtest  # noqa: F401
    from .runtime.tools import registry
    return dict(runtime_sha=runtime_fingerprint(), tool_schema_sha=digest(registry.specs(registry.names())),
                web_runtime_sha=web_runtime_fingerprint(web_runtime_files()))


HANDOFF_FIELDS = ("review_count", "first_issue", "independent", "rework_tasks", "advisory_tokens")


def _handoff_trial(metrics):
    if metrics is None:
        return {}
    times = {source: report["seconds"] for source, report in metrics["first_reports"].items()}
    return {**metrics, "first_issue": min(times.values(), default=None),
            "independent": min((t for source, t in times.items() if source != "producer"), default=None)}


def _handoff_summary(pairs, complete):
    # Only completed, matched arms enter a delta. A missing observation is never a zero-second discovery.
    paired_times = {}
    for field in ("first_issue", "independent"):
        values = [pair["handoff_delta"][field] for pair in pairs if pair["handoff_delta"][field] is not None]
        paired_times[field] = dict(observed=len(values), mean=round(sum(values) / len(values), 3) if complete and values else None)

    by_arm = {}
    for arm in ARMS:
        totals = {}
        for field in ("review_count", "rework_tasks", "advisory_tokens"):
            values = [pair["handoff"][arm].get(field) for pair in pairs]
            totals[field] = sum(values) if complete and all(value is not None for value in values) else None
        by_arm[arm] = totals
    def difference(field):
        a, b = (by_arm[arm][field] for arm in ARMS)
        return b - a if a is not None and b is not None else None
    return dict(by_arm=by_arm, paired_time_delta_seconds=paired_times,
                paired_rework_task_delta=difference("rework_tasks"), paired_advisory_token_delta=difference("advisory_tokens"))


def comparison(records, expected, harnesses, condition_sha, runtime, suite_sha, *, skill_methods=None, settings_arms=None,
               wiki_comparison=False, limits=None, aa_reference=None):
    """Pair only declared trials; incomplete evidence never becomes an improvement claim."""
    from .benchmark import summarize

    def key(row):
        return row.get("case"), row.get("repetition"), row.get("arm")

    wanted = {key(row) for row in expected}
    counts = Counter(key(row) for row in records)
    indexed = {key(row): row for row in records if counts[key(row)] == 1 and key(row) in wanted}
    missing = [list(k) for k in sorted(wanted - indexed.keys())]
    duplicates = [list(k) for k, count in counts.items() if count > 1]
    unexpected = [list(k) for k in counts if k not in wanted]
    problems, usable, pairs = [], set(), []
    behavior_observed, delivery_observed, delivery_pairs = set(), set(), []

    def feature(arm, name):
        return (settings_arms or {}).get(arm, {}).get(name, DEFAULTS["agent"][name])

    def valid_outcome(row):
        checks = (row.get("after") or {}).get("checks")
        return (isinstance(checks, dict) and bool(checks) and all(type(value) is bool for value in checks.values())
                and type((row.get("after") or {}).get("passed")) is bool
                and type((row.get("static") or {}).get("ok")) is bool
                and type(row.get("success")) is bool
                and (not row["success"] or (row.get("run_status") == "completed" and row["static"]["ok"]
                                             and row["after"]["passed"] and all(checks.values()))))

    def valid_usage(row):
        usage = row.get("usage") or {}
        return row.get("usage_complete") is True and all(type(usage.get(k)) is int and usage[k] >= 0
                                                        for k in ("prompt_tokens", "completion_tokens"))

    for trial_key, row in indexed.items():
        arm = row["arm"]
        expected_row = next(item for item in expected if key(item) == trial_key)
        reasons = []
        if row.get("mode") != "live" or row.get("replayed"):
            reasons.append("非真实执行或为回放")
        if row.get("error_type") or not row.get("model_responses"):
            reasons.append("执行失败或没有模型响应")
        task_input = row.get("task_input") or {}
        if task_input.get("complete") is False or task_input.get("missing_knowledge"):
            reasons.append("任务缺少必需知识规范")
        if skill_methods:
            method = skill_methods[arm]
            if not any(item["skill_id"] == method["id"] and item["version"] == method["version"]
                       for item in row.get("skill_requests", [])):
                reasons.append("本组 Skill 正文缺少实际模型请求记录")
        if settings_arms is not None and row.get("agent_overrides") != settings_arms[arm]:
            reasons.append("本组运行开关与计划不一致")
        if any(row.get(field) != harnesses[arm][field] for field in ("harness_id", "harness_sha")):
            reasons.append("Harness 身份不匹配")
        if any(row.get(field) != value for field, value in runtime.items() if field != "web_runtime_sha"):
            reasons.append("运行时代码或工具定义不匹配")
        if "web_runtime_sha" in runtime and (not runtime["web_runtime_sha"]
                                              or row.get("web_runtime_sha") != runtime["web_runtime_sha"]):
            reasons.append("Web 试玩探针或引擎资源不匹配")
        if row.get("conditions_sha") != condition_sha or row.get("suite_sha") != suite_sha:
            reasons.append("模型、预算或评测条件不匹配")
        if row.get("knowledge_mode") != expected_row["knowledge_mode"]:
            reasons.append("知识条件不匹配")
        if row.get("memory_fixture_sha") != expected_row.get("memory_fixture_sha"):
            reasons.append("项目记忆样本与计划不一致")
        elif expected_row.get("memory_fixture_sha") and not valid_grid_selection(row):
            reasons.append("项目记忆样本未实际召回或入选编号无效")
        elif expected_row.get("memory_fixture_sha") and row.get("memory_shadow_runs") != int(feature(arm, "memory_shadow")):
            reasons.append("记忆影子评测未按计划执行")
        if any(field in expected_row and (field not in row or row[field] != expected_row[field])
               for field in ("game_wiki_enabled", "game_wiki_revision")):
            reasons.append("云端 Wiki 条件与计划不匹配")
        if any((row.get(stage) or {}).get("evaluated") is False for stage in ("before", "after")):
            reasons.append("浏览器判定器未完成验收")
        if not row.get("before_revision") or not valid_outcome(row):
            reasons.append("缺少初始工程或独立验收结果")
        if row.get("kind") != expected_row["kind"]:
            reasons.append("任务类型不匹配")
        if row.get("kind") != "create" and not (row.get("before") or {}).get("checks"):
            reasons.append("修改任务缺少原工程验收结果")
        # An enforced budget cutoff with a scored project is an observed non-delivery.
        # The existing comparison/publication checks still require a finished run.
        if not reasons:
            behavior_observed.add(trial_key)
            if row.get("run_status") in EVALUATED_RUN_STATUSES or budget_stop(row):
                delivery_observed.add(trial_key)
        if row.get("timed_out"):
            reasons.append("达到制作时限")
        if row.get("request_limit_hit"):
            reasons.append("评测器已拒绝超出本组请求上限的模型调用")
        if row.get("run_status") not in EVALUATED_RUN_STATUSES:
            reasons.append("运行因 Token 预算暂停" if row.get("pause_reason") == "run_token_budget"
                           else "运行未执行到交付结束")
        if reasons:
            problems.append(dict(trial=list(trial_key), reasons=reasons))
        else:
            usable.add(trial_key)

    for case, repetition in sorted({(item["case"], item["repetition"]) for item in expected}):
        keys = [(case, repetition, arm) for arm in ARMS]
        if not all(k in indexed for k in keys):
            continue
        base, candidate = (indexed[k] for k in keys)
        matched = all(k in behavior_observed for k in keys)
        if base.get("before_revision") != candidate.get("before_revision"):
            problems.append(dict(trial=[case, repetition], reasons=["两组初始工程内容不同"]))
            matched = False
        if (base.get("memory_fixture_sha") and feature("baseline", "memory_hybrid") == feature("candidate", "memory_hybrid")
                and base.get("memory_fixture_selection") != candidate.get("memory_fixture_selection")):
            problems.append(dict(trial=[case, repetition], reasons=["排序策略相同但实际入选记忆或顺序不同"]))
            matched = False
        if any(base.get(field) != candidate.get(field) for field in
               ("model", "execution_mode", "task_models", "knowledge_mode", "currency", "production_route",
                "creation_stage")):
            problems.append(dict(trial=[case, repetition], reasons=["两组模型、执行方式、知识或计价条件不同"]))
            matched = False
        if matched and base["after"]["checks"].keys() != candidate["after"]["checks"].keys():
            problems.append(dict(trial=[case, repetition], reasons=["两组行为断言不同"]))
            matched = False
        pair = delivery_pair(case, repetition, arm_result(base, limits), arm_result(candidate, limits),
                             matched and all(k in delivery_observed for k in keys), behavior_matched=matched)
        delivery_pairs.append(pair)
        if not matched or not all(k in usable for k in keys):
            continue
        pairs.append(dict(case=case, repetition=repetition, baseline_success=base["success"], candidate_success=candidate["success"],
                          regressed_checks=sorted(k for k, v in base["after"]["checks"].items() if v and not candidate["after"]["checks"][k])))
        if settings_arms and "producer_handoff_review" in settings_arms["candidate"]:
            values = {row["arm"]: _handoff_trial(row.get("handoff_metrics")) for row in (base, candidate)}
            pairs[-1]["handoff"] = values
            pairs[-1]["handoff_delta"] = {
                field: round(values["candidate"][field] - values["baseline"][field], 3)
                if all(arm.get(field) is not None for arm in values.values()) else None
                for field in HANDOFF_FIELDS
            }

    complete = bool(expected) and not (missing or duplicates or unexpected or problems)
    by_arm = {}
    for arm in ARMS:
        rows = [indexed[k] for k in indexed if k[2] == arm]
        metrics = summarize(rows)
        planned = sum(item["arm"] == arm for item in expected)
        metrics.update(expected_attempts=planned, recorded_attempts=len(rows))
        if not complete:
            metrics["success_rate"] = metrics["regression_rate"] = None
        if len(rows) != planned or not all(valid_usage(row) and row.get("mode") == "live" and not row.get("replayed") for row in rows):
            metrics["prompt_tokens"] = metrics["completion_tokens"] = metrics["total_tokens"] = None
            metrics["cached_prompt_tokens"] = metrics["uncached_prompt_tokens"] = None
            metrics["estimated_cost"] = None
        by_arm[arm] = metrics
    differences = {}
    for metric in ("success_rate", "regression_rate", "model_requests", "prompt_tokens", "completion_tokens", "total_tokens",
                   "cached_prompt_tokens", "uncached_prompt_tokens", "elapsed_seconds", "estimated_cost",
                   "repair_rounds", "replans", "repeated_failures", "session_resumes", "session_model_switches",
                   "directed_notes_sent", "directed_notes_delivered", "agent_sessions",
                   "task_steps", "status_queries", "memory_shadow_runs", "memory_selection_changes",
                   "play_game_calls", "review_playtest_calls", "playtest_executions", "regression_reuses",
                   "goal_review_eligible", "goal_review_calls", "goal_repairs", "goal_no_progress_stops",
                   "mind_handoffs", "mind_index_runs", "mind_read_requests", "mind_initial_reads",
                   "tool_outputs_saved", "tool_output_synopses", "read_tool_output_calls",
                   "mcp_discovery_rounds", "mcp_list_output_chars", "mcp_call_attempts", "mcp_call_errors",
                   "history_search_calls", "history_read_calls", "task_note_calls", "history_sources", "history_index_errors",
                   "wrap_up_reminders", "first_input_tokens", "discovery_rounds", "segments_passed",
                   "playtest_rework", "playtest_pending_retests", "execution_plan_adjustments"):
        a, b = (by_arm[arm].get(metric) for arm in ARMS)
        differences[metric] = round(b - a, 6) if complete and a is not None and b is not None else None
    effect = assertion_effect(delivery_pairs, len(expected) // 2, valid_plan=not (duplicates or unexpected or missing),
                              noise=(aa_reference or {}).get("noise"))
    usage_complete = complete and all(valid_usage(row) for row in indexed.values())
    effect["promotable"] = effect["promotable"] and usage_complete
    return dict(complete=complete, recorded_complete=bool(expected) and not (missing or duplicates or unexpected),
                expected_trials=len(expected), recorded_trials=len(records),
                missing=missing, duplicates=duplicates, unexpected=unexpected, problems=problems,
                by_arm=by_arm, candidate_minus_baseline=differences, pairs=pairs,
                assertion_effect=effect,
                aa_reference=aa_reference,
                delivery_effect=delivery_effect(delivery_pairs, len(expected) // 2, valid_plan=not (duplicates or unexpected or missing)),
                delivery_pairs=delivery_pairs,
                paired_regressions=sum(bool(pair["regressed_checks"]) for pair in pairs),
                candidate_wins=sum(p["candidate_success"] and not p["baseline_success"] for p in pairs) if complete else None,
                candidate_losses=sum(p["baseline_success"] and not p["candidate_success"] for p in pairs) if complete else None,
                usage_complete=usage_complete,
                **({"handoff_comparison": _handoff_summary(pairs, complete)}
                   if settings_arms and "producer_handoff_review" in settings_arms["candidate"] else {}),
                identical_content=False if wiki_comparison else (skill_methods["baseline"]["instructions"] == skill_methods["candidate"]["instructions"] if skill_methods else
                                   settings_arms["baseline"] == settings_arms["candidate"] if settings_arms is not None else
                                   harnesses["baseline"]["harness_sha"] == harnesses["candidate"]["harness_sha"]))


def markdown(result, label="Harness"):
    rows = result["by_arm"]
    def show(value):
        return "未知/未完成" if value is None else str(value)
    lines = ["", f"## {label} 配对对照", "",
             f"固定计划 {result['expected_trials']} 次，已记录 {result['recorded_trials']} 次；完整可比较：{result['complete']}。",
             "", "| 指标 | baseline | candidate | candidate − baseline |", "| --- | ---: | ---: | ---: |"]
    labels = dict(success_rate="交付成功率", regression_rate="修改退化率", model_requests="模型请求数", total_tokens="总 Token",
                  task_steps="任务步数", status_queries="按需自省次数", memory_shadow_runs="记忆影子有效样本数",
                  memory_selection_changes="记忆入选集合变化次数",
                  uncached_prompt_tokens="未缓存输入 Token", cached_prompt_tokens="缓存命中输入 Token",
                  completion_tokens="输出 Token", elapsed_seconds="总耗时（秒）", estimated_cost="估算费用",
                  agent_sessions="模型会话数", repair_rounds="修复轮数", replans="重新规划轮数",
                  session_resumes="原会话续跑次数", session_model_switches="原会话切模型次数",
                  directed_notes_sent="定向团队笔记发送数", directed_notes_delivered="定向团队笔记实时送达数",
                  repeated_failures="跨轮重复问题计数",
                  play_game_calls="试玩调用次数", review_playtest_calls="截图评审调用次数",
                  goal_review_eligible="适用目标验收的运行数", goal_review_calls="独立目标评审请求数",
                  goal_repairs="目标修复轮数", goal_no_progress_stops="目标无进展停止次数",
                  mind_handoffs="自主起稿交稿后有制作请求的运行数", mind_index_runs="实际附带交稿文件索引的运行数",
                  mind_read_requests="交稿后只读请求数", mind_initial_reads="交稿到首次写入前的只读请求数",
                  tool_outputs_saved="工具超限归档次数", tool_output_synopses="超限归档结构摘要次数",
                  read_tool_output_calls="归档回读调用次数",
                  mcp_discovery_rounds="MCP 发现轮数", mcp_list_output_chars="MCP 目录返回模型的字符数",
                  mcp_call_attempts="MCP 调用尝试次数", mcp_call_errors="MCP 调用失败次数",
                  history_search_calls="任务历史搜索次数", history_read_calls="历史原文回读次数", task_note_calls="工作便签调用次数",
                  history_sources="压缩时索引的历史条数", history_index_errors="历史索引写入失败次数",
                  playtest_executions="运行内浏览器试玩次数", regression_reuses="跨任务回归复用次数",
                  wrap_up_reminders="收尾提醒次数", playtest_rework="试玩失败后修改并复验次数",
                  playtest_pending_retests="待复验的失败断言数", execution_plan_adjustments="执行计划调整次数",
                  prompt_tokens="累计输入 Token", first_input_tokens="各次运行首请求输入 Token 合计", discovery_rounds="工具发现轮数",
                  segments_passed="已通过分段数合计（规划/制作/验收/交付）")
    for key, metric_label in labels.items():
        lines.append(f"| {metric_label} | {show(rows['baseline'].get(key))} | {show(rows['candidate'].get(key))} | "
                     f"{show(result['candidate_minus_baseline'].get(key))} |")
    lines += ["", f"已完成可比任务对：{len(result['pairs'])}；候选丢失基线已通过断言的任务对：{result['paired_regressions']}。",
              "两组都成功也可能发生断言退化，请检查配对明细。未知用量不按零计算；不完整或回放结果不用于改善结论。"]
    if "assertion_effect" in result:
        lines.extend(["", assertion_markdown(result["assertion_effect"], identical=result["identical_content"],
                                             reference=(result.get("aa_reference") or {}).get("path"))])
    if "delivery_effect" in result:
        lines.extend(["", "次要指标：", effect_markdown(result["delivery_effect"], result["delivery_pairs"])])
    if result["identical_content"]:
        lines.append(f"两组 {label} 内容相同，本次仅观察重复执行波动。")
    if any(rows[arm].get("stage_usage") for arm in ARMS):
        lines += ["", "### 岗位用量", "", "| 组别 | 岗位 | 会话数 | 模型请求 | 输入 Token | 输出 Token |",
                  "| --- | --- | ---: | ---: | ---: | ---: |"]
        for arm in ARMS:
            for role, stage in sorted((rows[arm].get("stage_usage") or {}).items()):
                lines.append(f"| {arm} | {role} | {stage['sessions']} | {stage['requests']} | "
                             f"{show(stage['prompt_tokens'])} | {show(stage['completion_tokens'])} |")
    for pair in result["pairs"]:
        if pair["regressed_checks"]:
            lines.append(f"- {pair['case']} / 第 {pair['repetition']} 次退化：" + ", ".join(pair["regressed_checks"]))
    if summary := result.get("handoff_comparison"):
        lines += ["", "### 制作人交接复核", "",
                  "秒数从运行创建起算，记录各来源首次报告问题的时间。不同来源可能报告不同问题。"
                  "返工只统计修复及重规划中实际启动的制作任务。", "",
                  "| 任务 | 重复 | 组别 | 复核次数 | 首个问题（秒） | 制作人（秒） | QA（秒） | 试玩（秒） | 互评（秒） | 返工任务 | 复核 Token |",
                  "| --- | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
        for pair in result["pairs"]:
            for arm in ARMS:
                trial = pair["handoff"][arm]
                reports = trial.get("first_reports")
                times = ["未知" if reports is None else str(reports.get(source, {}).get("seconds", "—"))
                         for source in ("producer", "qa", "experience", "peer_review")]
                first = trial.get("first_issue")
                lines.append(f"| {pair['case']} | {pair['repetition']} | {arm} | {show(trial.get('review_count'))} | "
                             + ("—" if first is None and reports is not None else show(first)) + " | " + " | ".join(times)
                             + f" | {show(trial.get('rework_tasks'))} | {show(trial.get('advisory_tokens'))} |")
            delta = pair["handoff_delta"]
            lines.append(f"| {pair['case']} | {pair['repetition']} | candidate − baseline | {show(delta['review_count'])} | "
                         f"{show(delta['first_issue'])} | | | | | {show(delta['rework_tasks'])} | {show(delta['advisory_tokens'])} |")
        for title, key in (("首次问题报告", "first_issue"), ("QA/试玩/互评首次问题", "independent")):
            stat = summary["paired_time_delta_seconds"][key]
            lines += ["", f"{title}的候选减基线平均时间差为 {show(stat['mean'])} 秒，两组均观测到问题的有 {stat['observed']} 对。"]
    if not result["complete"]:
        lines.append(f"缺失或重复任务：{len(result['missing'])}；条件/证据问题：{len(result['problems'])}。详见 report.json。")
    lines.append("这是固定 Web 任务上的观察结果，不自动发布候选，也不代表其他任务或真人体验的质量。")
    return "\n".join(lines)
