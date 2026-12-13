"""Bounded selection among layout swaps and game-defined mechanic switches."""
from itertools import combinations
from random import Random

from pydantic import BaseModel, ConfigDict, Field

from .rule_batch import Action


class Level(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    layout: list[Action] = Field(min_length=2, max_length=24)
    mechanic: Action


def read_level(config, search):
    if not isinstance(config, dict) or search.key not in config:
        raise ValueError(f"src/rules.json 缺少关卡字段 {search.key}")
    level = Level.model_validate(config[search.key])
    if level.mechanic not in search.mechanics:
        raise ValueError("mechanics 必须包含原版机制")
    if any(index >= len(level.layout) for index in search.locked):
        raise ValueError("locked 索引超出 layout 长度")
    return level


def opening_stats(scores, patterns, seed):
    required = dict.fromkeys((route[0] for route in patterns), 0)
    examples = {}
    flexible = tied = 0
    fixed = [scores[f"fixed:{index}"] for index in range(len(patterns))]
    for offset, values in enumerate(zip(*fixed, strict=True)):
        won = [(route, value) for route, value in zip(patterns, values, strict=True) if value is not None]
        if not won:
            continue
        flexible += len({route[0] for route, _ in won}) > 1
        best = max(value for _, value in won)
        optimal = [route for route, value in won if value == best]
        if len({route[0] for route in optimal}) > 1:
            tied += 1
            continue
        first = optimal[0][0]
        required[first] += 1
        examples.setdefault(first, dict(seed=(seed + offset) & 0xffffffff, route=optimal[0], score=best))
    return dict(required=required, tied=tied, flexible=flexible, examples=examples,
                varied=sum(required.values()) - max(required.values()))


def contrast_routes(openings):
    examples = openings["examples"]
    starters = sorted(examples, key=openings["required"].get, reverse=True)[:2]
    if len(starters) < 2:
        return []
    routes = []
    for first, other in (starters, starters[::-1]):
        sample = examples[first]
        for action in (first, other):
            routes.append(dict(seed=sample["seed"], route=[action, *sample["route"][1:]]))
    return routes


def assess_improvement(before, after, seeds):
    if before.get("unfinished") or after["issues"]:
        return
    old, new = before["openings"], after["openings"]
    if new["varied"] <= old["varied"] or new["varied"] * 8 < seeds:
        after["issues"].append("opening_not_improved")
    if after["strategy"]["matched"] >= before["strategy"].get("matched", seeds):
        after["issues"].append("fixed_not_reduced")
    if new["flexible"] < old["flexible"]:
        after["issues"].append("fewer_winning_openings")
    if after["profiles"]["skilled"]["win"] < before["profiles"]["skilled"]["win"]:
        after["issues"].append("skilled_regression")


def _neighbors(level, search, random):
    modes = [mode for mode in search.mechanics if mode != level.mechanic]
    random.shuffle(modes)
    for mode in modes:
        yield Level(layout=level.layout, mechanic=mode)
    available = [index for index in range(len(level.layout)) if index not in search.locked]
    swaps = list(combinations(available, 2))
    random.shuffle(swaps)
    for left, right in swaps:
        layout = level.layout.copy()
        if layout[left] != layout[right]:
            layout[left], layout[right] = layout[right], layout[left]
            yield Level(layout=layout, mechanic=level.mechanic)


def _rank(case):
    openings = case["openings"]
    return (-len(case["issues"]), -case["strategy"].get("matched", float("inf")),
            openings["varied"], openings["flexible"])


async def evolve(plan, original, selection, play):
    search = plan.difficulty.evolution
    random = Random(plan.seed)
    baseline = selection["baseline"]
    parents = [(baseline, original)]
    seen = {(original.mechanic, tuple(original.layout))}
    selection["eligible"] = []
    winner = None
    for generation in range(1, search.generations + 1):
        batch = []
        for parent, level in sorted(parents, key=lambda pair: _rank(pair[0]), reverse=True):
            for child in _neighbors(level, search, random):
                fingerprint = (child.mechanic, tuple(child.layout))
                if fingerprint not in seen:
                    seen.add(fingerprint)
                    batch.append((parent.get("id", 0), child))
                    if len(batch) == search.width:
                        break
            if len(batch) == search.width:
                break
        if not batch:
            break
        cases = await play(plan.seed, [{search.key: child.model_dump()} for _, child in batch])
        parents = []
        for case, (parent_id, child) in zip(cases, batch, strict=True):
            selection["candidates"] += 1
            case.update(id=selection["candidates"], parent=parent_id, generation=generation)
            assess_improvement(baseline, case, plan.seeds)
            if "openings" in case:
                parents.append((case, child))
            summary = {key: case[key] for key in ("id", "parent", "generation", "changes", "issues", "error")
                       if key in case}
            summary["wins"] = {name: row["win"] for name, row in case.get("profiles", {}).items()}
            if "openings" in case:
                summary.update(matched=case["strategy"].get("matched"), varied=case["openings"]["varied"],
                               flexible=case["openings"]["flexible"])
            if case["issues"]:
                selection["rejected"].append(summary)
            else:
                selection["eligible"].append(summary)
                if winner is None or _rank(case) > _rank(winner):
                    winner = case
    return winner
