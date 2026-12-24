"""A generic, local comparison is deliberately separate from Core's project publication gate."""


def _compare(inputs):
    rows, seen = [], set()
    improved = regressed = comparable = 0
    for pair in inputs["pairs"]:
        key = (pair["task"], pair.get("repeat", 1))
        if key in seen:
            raise ValueError("同一任务的重复序号不可重复")
        seen.add(key)
        a, b = pair["baseline"], pair["candidate"]
        reasons = []
        if not pair["same_conditions"]:
            reasons.append("初始条件不一致")
        if not pair["skill_used"]:
            reasons.append("未确认候选实际使用")
        if a.keys() != b.keys():
            reasons.append("两组检查项不一致")
        if any(value is None for value in (*a.values(), *b.values())):
            reasons.append("存在未测结果")
        row = {"task": key[0], "repeat": key[1], "comparable": not reasons, "reasons": reasons}
        if not reasons:
            gains = sorted(k for k in a if not a[k] and b[k])
            losses = sorted(k for k in a if a[k] and not b[k])
            improved += bool(gains)
            regressed += bool(losses)
            comparable += 1
            row.update(improved=gains, regressed=losses, baseline_passed=all(a.values()),
                       candidate_passed=all(b.values()))
        rows.append(row)
    return {"source": "provided_results", "total": len(rows), "comparable": comparable,
            "pairs_with_gains": improved, "pairs_with_regressions": regressed,
            "inconclusive": len(rows) - comparable, "pairs": rows}


OFFLINE = {"lab_compare": _compare}


def _select(data, keys):
    return {k: data[k] for k in keys if k in data}


def _project_result(name, data, params):
    if name == "lab_skills":
        return [_select(s, ("id", "name", "version", "enabled", "activation", "roles", "engines"))
                for s in data["skills"]]
    if name == "lab_candidates":
        if cid := params.get("candidate_id"):
            item = next((c for c in data if c["id"] == cid), None)
            if not item:
                raise ValueError("当前项目没有此候选")
            return _select(item, ("id", "version", "status", "skill", "target_id", "active_evaluation",
                                  "evaluation_scope", "can_resume", "evaluations", "gate"))
        return [{**_select(c, ("id", "version", "status", "target_id", "active_evaluation", "can_resume")),
                 "name": c["skill"]["name"]} for c in data]
    if name == "lab_report":
        report = _select(data, ("id", "candidate_id", "engine", "status", "limits", "gate",
                                "derived_delivery", "expected", "finished_at"))
        report["trials"] = [_select(r, ("case", "arm", "repetition", "success", "skill_used", "run_status",
                                        "usage_complete", "error_type", "timed_out")) for r in data.get("records", [])]
        return report
    if name == "lab_failures":
        for pattern in data["patterns"]:
            pattern["evidence"] = [_select(row, ("run_id", "task_id", "source", "termination_reason", "at"))
                                   for row in pattern["evidence"]]
        return data
    if name in {"lab_from_failure", "lab_create", "lab_evaluate", "lab_resume"}:
        return _select(data, ("id", "version", "status", "skill", "target_id", "active_evaluation"))
    return data
