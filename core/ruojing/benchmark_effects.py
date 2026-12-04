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
        budget = row.get("token_budget")
        ceilings = [(requests, limits.get("max_requests"))]
        if budget:
            ceilings.extend([(budget["used"], budget["limit"]), (budget.get("raw_used"), budget.get("raw_limit"))])
        else:
            ceilings.append((tokens, limits.get("max_run_tokens")))
        for value, maximum in ceilings:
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


def _rate(passed, total):
    return round(passed / total, 4) if total else None


def assertion_effect(pairs, planned, *, valid_plan=True, noise=None):
    """Primary metric: share of independent final-project assertions passed, plus baseline-passed checks lost.
    Runs stopped by a budget still have a scored final project, so this stays informative when no run delivers.
    noise is the AA spread (same configuration in both arms); a difference within it is not an effect."""
    matched = [p for p in pairs if p["regressed_checks"] is not None]
    complete = bool(planned and valid_plan and len(matched) == len(pairs) == planned)
    totals = {arm: dict(passed=sum(p[arm]["passed_checks"] for p in matched), checks=sum(p[arm]["checks"] for p in matched))
              for arm in ("baseline", "candidate")}
    for value in totals.values():
        value["rate"] = _rate(value["passed"], value["checks"])
    pair_deltas = [round(_rate(p["candidate"]["passed_checks"], p["candidate"]["checks"])
                         - _rate(p["baseline"]["passed_checks"], p["baseline"]["checks"]), 4) for p in matched]
    regressed = sum(len(p["regressed_checks"]) for p in matched)
    delta = (round(totals["candidate"]["rate"] - totals["baseline"]["rate"], 4)
             if complete and totals["baseline"]["rate"] is not None and totals["candidate"]["rate"] is not None else None)
    # Use the same assertion counts as the main metric, without cancelling opposite pair differences.
    spread = (round(sum(abs(p["candidate"]["passed_checks"] - p["baseline"]["passed_checks"]) for p in matched)
                    / totals["baseline"]["checks"], 4) if delta is not None else None)
    if delta is None:
        verdict = "证据不足"
    elif noise is None:
        verdict = "未校准"
    elif delta < -noise:
        verdict = "退化"
    elif delta > noise:
        verdict = "有断言退化" if regressed else "改善"
    else:
        verdict = "波动内"
    return dict(metric="final_assertion_pass_rate", verdict=verdict, promotable=verdict == "改善",
                planned_pairs=planned, matched_pairs=len(matched), complete=complete,
                baseline=totals["baseline"], candidate=totals["candidate"], rate_delta=delta,
                regressed_checks=regressed if complete else None, pair_rate_deltas=pair_deltas,
                pair_spread=spread, noise_threshold=noise)


def assertion_markdown(effect, *, identical=False, reference=None):
    def pct(value):
        return "未知" if value is None else f"{value * 100:.1f}%"
    base, cand = effect["baseline"], effect["candidate"]
    lines = [f"主指标（最终工程独立断言通过率）**{effect['verdict']}**。基线 {base['passed']}/{base['checks']}（{pct(base['rate'])}），"
             f"候选 {cand['passed']}/{cand['checks']}（{pct(cand['rate'])}），差值 {pct(effect['rate_delta'])}；"
             f"候选丢失基线已通过断言 {'未知' if effect['regressed_checks'] is None else effect['regressed_checks']} 项。"
             f"可比较 {effect['matched_pairs']}/{effect['planned_pairs']} 对。"]
    if identical:
        lines.append(f"AA 的配对绝对差按断言数加权后为 {pct(effect['pair_spread'])}，用 --aa-report 可读取此阈值。")
    elif effect["noise_threshold"] is None:
        lines.append("未提供 AA 波动阈值，差值不作改善或退化结论。")
    else:
        lines.append(f"AA 波动阈值 {pct(effect['noise_threshold'])}" + (f"（来源 {reference}）" if reference else "")
                     + "；仅当差值超过阈值且无断言退化时判为改善。")
    return "\n".join(lines)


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
