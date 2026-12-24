"""Read-only strategy analysis of the small deterministic model frozen from a user's brief."""
from collections import Counter
from dataclasses import replace

from .turn_model import Rules, State


def search(rules: Rules, *, step_limit=None, state_limit=512, depth_limit=128):
    """Count distinct forward input sequences, retaining one witness per first move and endpoint.

    Fixed turns include the clock in State, so merging equal states preserves all
    continuations. For a shortest path, later arrivals at the same state cannot
    improve the answer. Never use undo, rejected input or a restart as a move.
    """
    timed = bool(rules.rounds)
    metric = "score" if timed else "steps"
    start = State(power=rules.initial)
    # state -> opening action -> (number of paths, representative path)
    layer = {start: {"": (1, ())}}
    seen = {start}
    depth = 0

    def limited(reason):
        return dict(status="limited", metric=metric, reason=reason, states=len(seen), depth=depth)

    while layer:
        finished = [s for s in layer if s.done]
        if finished:
            break
        if depth >= depth_limit:
            return limited("depth")
        following = {}
        for state, choices in layer.items():
            for action in rules.actions:
                child = rules.advance(state, action)
                if child is None or (child in seen and child not in following):
                    continue
                if child not in following:
                    if len(seen) >= state_limit:
                        return limited("states")
                    seen.add(child)
                    following[child] = {}
                for first, (count, path) in choices.items():
                    opening = first or action
                    total, witness = following[child].get(opening, (0, (*path, action)))
                    following[child][opening] = (total + count, witness)
        layer = following
        depth += 1
    else:
        return dict(status="unreachable", metric=metric, states=len(seen), reason="no_finish")

    scores, openings = Counter(), {}
    for state in finished:
        value = state.points if timed else depth
        for action, (count, path) in layer[state].items():
            scores[value] += count
            best = openings.get(action)
            if best is None or value > best["value"]:
                openings[action] = dict(value=value, count=count, path=list(path))
            elif value == best["value"]:
                best["count"] += count

    best = max(scores)
    example = next(row["path"] for row in openings.values() if row["value"] == best)
    result = dict(status="solved", metric=metric, states=len(seen), best=best, path=example,
                  optimal_paths=scores[best], openings=openings)
    if not timed:
        if step_limit is not None:
            result.update(limit=step_limit, margin=step_limit - best)
            if best > step_limit:
                result.update(status="unreachable", reason="step_limit")
        return result

    result.update(paths=sum(scores.values()), distribution=[[v, scores[v]] for v in sorted(scores)])
    if rules.finish == "verdict":
        result.update(target=rules.target, margin=best - rules.target,
                      winning_paths=sum(n for v, n in scores.items() if v >= rules.target))
        if rules.cost and not rules.full_turn:
            result["excludes_full_charge"] = True
        if best < rules.target:
            result.update(status="unreachable", reason="score_limit")
    if len(openings) > 1:
        result["opening_gap"] = best - min(row["value"] for row in openings.values())
    # Test constant inputs independently: a merged endpoint may hide a tied sequence.
    repeated = []
    for action in rules.actions:
        trace = list(rules.trace([action] * rules.rounds))
        if any(denied for _, _, denied in trace):
            continue
        final = trace[-1][1]
        if final.done and final.points == best and result["status"] == "solved":
            repeated.append(action)
    if repeated and result["paths"] > 1:
        result.update(repeat_best=repeated, repeat_unique=scores[best] == 1)
    return result


def analysis(model, *, step_limit=None):
    """One-variable comparisons are hypothetical. Never replace the original rules or checks."""
    result = search(model, step_limit=step_limit)
    if result["status"] == "limited" or model.finish != "verdict":
        return result
    changes = []
    for key, amount, maximum in (("target", -1, 99), ("target", 1, 99), ("initial", 1, model.capacity),
                                 ("refill", 1, model.capacity), ("cost", -1, model.capacity), ("rounds", 1, 8)):
        old = getattr(model, key)
        new = old + amount
        if not 1 <= new <= maximum or (key == "rounds" and model.rewards):
            continue
        other = search(replace(model, **{key: new}))
        if other["status"] == "limited" or "winning_paths" not in other:
            continue
        if (other["winning_paths"], other["paths"], other["best"]) != (
                result.get("winning_paths"), result.get("paths"), result.get("best")):
            changes.append(dict(field=key, before=old, after=new, best=other["best"],
                                wins=other["winning_paths"], paths=other["paths"]))
    result["sensitivity"] = changes
    return result


def comparison(model, paths, result):
    """At most one additional pair. Keep existing controls, boundaries and route priority."""
    if result["status"] != "solved" or not model.rounds or len(paths) >= 5:
        return None
    tried = {tuple(path) for path in paths.values()}
    best = tuple(result["path"])
    if best not in tried:
        return "optimum", best
    for opening, candidate in result["openings"].items():
        path = tuple(candidate["path"])
        if opening != best[0] and path not in tried:
            return "opening", path
    return None


def brief(result):
    """Short design advice. Keep inferred limits and player behaviour separate."""
    if result["status"] == "limited":
        return "回合推演达到搜索上限，可解性尚未确定。"
    if result.get("reason") == "no_finish":
        return "按题面推演，合法操作无法到达结算。请核对约束，保留用户指定的规则。"
    if result["metric"] == "steps":
        note = f"按题面推演，最少需要 {result['best']} 次局内操作。"
        if result["status"] == "unreachable":
            note += f"超过题定的 {result['limit']} 步，按这些条件无法通关。请说明冲突，勿自行改变限制。"
        return note
    note = "按题面推演，只算向前推进的操作。"
    if result.get("excludes_full_charge"):
        note += "未明确资源已满时能否继续补充，这类操作未计入。"
    note += (f"{result['paths']} 种合法走法中，"
             f"{result['optimal_paths']} 种能取得最高收益 {result['best']}。")
    if result.get("opening_gap"):
        note += f"不同首步能达到的最高收益相差 {result['opening_gap']}。"
    if result.get("reason") == "score_limit":
        note += f"胜利需要 {result['target']} 分，仍差 {-result['margin']} 分。请说明冲突，勿自行降低目标。"
    elif "winning_paths" in result:
        if result["winning_paths"] == result["paths"]:
            note += "在这些走法中，所有路线都能获胜，无法验证失败结算。"
        else:
            note += f"其中 {result['winning_paths']} 种获胜。"
        note += "走法占比不能代表真人胜率。"
        if result["margin"] == 0:
            note += "获胜必须达到最高分。"
    if result.get("repeat_best"):
        note += "重复同一操作可独占最高分。" if result["repeat_unique"] else "重复同一操作可并列最高分。"
    if result.get("sensitivity") and result["status"] == "solved":
        change = result["sensitivity"][0]
        field = {"target": "胜利门槛", "initial": "初始资源", "rounds": "回合数",
                 "refill": "单次恢复量", "cost": "单次消耗"}[change["field"]]
        note += (f"仅作对照，若只把{field}从 {change['before']} 改为 {change['after']}，"
                 f"{change['paths']} 种走法中有 {change['wins']} 种获胜。请保持原要求。")
    return note + "实际结果需试玩核对。"
