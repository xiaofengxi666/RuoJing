"""Paired delivery within a fixed budget, with independently scored behavior and usage."""
from .skill_trials import trial_totals


def budget_stop(row):
    return bool(row.get("request_limit_hit") or row.get("timed_out") or row.get("pause_reason") == "run_token_budget")


def arm_result(row, limits=None):
    checks = (row.get("after") or {}).get("checks") or {}
    if not isinstance(checks, dict):
        checks = {}
    failed = sorted(k for k, v in checks.items() if v is not True)
    totals = row.get("trial_totals") or trial_totals(row, [], 0)
    requests, tokens = totals["model_requests"], totals["total_tokens"]
    delivered = row.get("success")
    if budget_stop(row):
        delivered = False
    if delivered is True and limits:
        for value, maximum in ((requests, limits.get("max_requests")), (tokens, limits.get("max_run_tokens"))):
            if maximum and value is None:
                delivered = None
            if maximum and value is not None and value > maximum:
                delivered = False
                break
    return dict(delivered=delivered, passed_checks=len(checks) - len(failed), checks=len(checks), failed_checks=failed,
                requests=requests, total_tokens=tokens, harness_sha=row.get("harness_sha"),
                project_id=row.get("project_id"), run_id=row.get("run_id"))


def verdict(delta):
    if delta is None:
        return "证据不足"
    return "改善" if delta > 0 else "退化" if delta < 0 else "持平"


def delivery_pair(case, repetition, baseline, candidate, comparable, *, behavior_matched=None):
    behavior_matched = bool((comparable if behavior_matched is None else behavior_matched) and baseline["checks"]
                            and baseline["checks"] == candidate["checks"])
    comparable = bool(comparable and behavior_matched
                      and all(type(arm["delivered"]) is bool for arm in (baseline, candidate)))
    gained = sorted(set(baseline["failed_checks"]) - set(candidate["failed_checks"])) if behavior_matched else None
    lost = sorted(set(candidate["failed_checks"]) - set(baseline["failed_checks"])) if behavior_matched else None
    delta = int(candidate["delivered"]) - int(baseline["delivered"]) if comparable else None
    return dict(case=case, repetition=repetition, comparable=comparable, verdict=verdict(delta),
                baseline=baseline, candidate=candidate, baseline_success=baseline["delivered"],
                candidate_success=candidate["delivered"], gained_checks=gained, regressed_checks=lost)


def delivery_effect(pairs, planned, *, valid_plan=True):
    observed = sum(p["comparable"] for p in pairs)
    complete = bool(planned and valid_plan and observed == len(pairs) == planned)
    def total(arm, field):
        values = [p[arm][field] for p in pairs]
        return sum(values) if len(values) == planned and values and all(v is not None for v in values) else None

    totals = {arm: dict(deliveries=total(arm, "delivered") if complete else None,
                        recorded_deliveries=sum(p[arm]["delivered"] is True for p in pairs),
                        requests=total(arm, "requests"), total_tokens=total(arm, "total_tokens"))
              for arm in ("baseline", "candidate")}
    delta = totals["candidate"]["deliveries"] - totals["baseline"]["deliveries"] if complete else None
    return dict(metric="budgeted_deliveries", verdict=verdict(delta), planned_pairs=planned, recorded_pairs=len(pairs), comparable_pairs=observed,
                delivery_delta=delta, **totals)


def effect_markdown(effect, pairs):
    def show(value):
        return "未知" if value is None else str(value)
    recorded = {arm: sum(p[arm]["delivered"] is True for p in pairs) for arm in ("baseline", "candidate")}
    lines = [f"预算内完整交付 **{effect['verdict']}**。计划 {effect['planned_pairs']} 对，已成对记录 {len(pairs)} 对，"
             f"其中基线交付 {recorded['baseline']} 次，候选交付 {recorded['candidate']} 次。"
             f"可比较 {effect['comparable_pairs']} 对。", "",
             "| 任务 / 轮次 | 组别 | 已交付 | 断言通过 | 请求 | Token | 未通过断言 |",
             "| --- | --- | --- | ---: | ---: | ---: | --- |"]
    for pair in pairs:
        for arm, label in (("baseline", "基线"), ("candidate", "候选")):
            row = pair[arm]
            delivered = {True: "是", False: "否", None: "未知"}[row["delivered"]]
            lines.append(f"| {pair['case']} / {pair['repetition']} | {label} | {delivered} | "
                         f"{row['passed_checks']}/{row['checks']} | {show(row['requests'])} | {show(row['total_tokens'])} | "
                         + ("、".join(row["failed_checks"]) or "—") + " |")
    lines.append("")
    for p in pairs:
        if p["gained_checks"] is not None:
            lines.append(f"- {p['case']} / {p['repetition']}（{p['verdict']}）新增通过 "
                         + ("、".join(p["gained_checks"]) or "0") + "，丢失 " + ("、".join(p["regressed_checks"]) or "0") + "。")
        else:
            lines.append(f"- {p['case']} / {p['repetition']} 的对照证据不足。")
    return "\n".join(lines)
