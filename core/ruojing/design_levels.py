"""Bounded layout search for the two reversible 3×3 rule sets in the design lab."""
from collections import Counter
from functools import lru_cache
from itertools import combinations, permutations

FULL = 511
CELLS = range(1, 10)


def neighbors(rule, cell):
    row, column = divmod(cell - 1, 3)
    result = []
    for other in CELLS:
        across, down = abs((other - 1) % 3 - column), abs((other - 1) // 3 - row)
        if cell == other or (across + down == 1 if rule == "cross" else across == down == 1):
            result.append(other)
    return result


@lru_cache(maxsize=18)
def _mask(rule, cell):
    return sum(1 << (other - 1) for other in neighbors(rule, cell))


def flip(rule, bits, cell):
    return bits ^ _mask(rule, cell)


def _opening(rule, solution):
    bits = FULL
    for cell in solution:
        bits = flip(rule, bits, cell)
    return bits


def puzzle(game, slot, level):
    solution = [10 - cell if slot else cell for cell in game.levels[level].presses]
    return _opening(game.rule, solution), solution


def _play_orders(rule, solution):
    initial = _opening(rule, solution)
    dark_only = 0
    orders = 0
    for order in permutations(solution):
        bits = initial
        pressed_lit = False
        for cell in order:
            if bits == FULL:
                raise ValueError("候选关卡提前解开")
            pressed_lit |= bool(bits & (1 << (cell - 1)))
            bits = flip(rule, bits, cell)
        if bits != FULL:
            raise ValueError("候选关卡无法按原规则解开")
        dark_only += int(not pressed_lit)
        orders += 1
    return dict(orders=orders, dark_only=dark_only)


def evolve_levels(game):
    """Keep the opening. Teach cancellation, then require a lit press on every shortest route."""
    selected = game.model_copy(deep=True)
    stages = []
    for index in (1, 2):
        original = game.levels[index].presses
        previous = set(selected.levels[index - 1].presses)
        eligible, rejected = [], Counter()
        orders = 0
        baseline = None
        for solution in combinations(CELLS, index + 1):
            played = _play_orders(game.rule, solution)
            orders += played["orders"]
            reason = None
            if previous.issubset(solution):
                reason = "previous_plus_one"
            elif {10 - cell for cell in solution} == set(solution):
                reason = "unchanged_after_rotation"
            elif index == 1:
                first, second = solution
                if not set(neighbors(game.rule, first)).intersection(neighbors(game.rule, second)):
                    reason = "no_overlap"
                elif not played["dark_only"]:
                    reason = "lit_too_early"
            elif played["dark_only"]:
                reason = "dark_only_shortcut"
            if reason:
                rejected[reason] += 1
            else:
                eligible.append((len(set(original) - set(solution)), solution, played))
            if tuple(sorted(original)) == solution:
                baseline = dict(presses=original, rejected=reason, **played)
        if not eligible or baseline is None:
            raise ValueError("没有符合教学顺序的候选，不生成邀请")
        distance, winner, played = min(eligible)
        presses = list(winner) if distance else original.copy()
        selected.levels[index].presses = presses
        stages.append(dict(level=index + 1, candidates=len(eligible) + sum(rejected.values()), orders=orders,
                           eligible=len(eligible), rejected=dict(rejected), original=baseline,
                           selected=dict(presses=presses, replacements=distance, **played)))
    return selected, dict(method="grid-contrast-v1", stages=stages)


def screen_game(game, axis):
    selected, evidence = evolve_levels(game)
    if axis != "finale":
        return selected, evidence
    if evidence["stages"][-1]["original"]["rejected"] != "dark_only_shortcut":
        raise ValueError("末关对照需要原布局有只点暗格的最短解，且通过其余筛选")
    control = selected.model_copy(deep=True)
    control.levels[2] = game.levels[2].model_copy(deep=True)
    return control, evidence
