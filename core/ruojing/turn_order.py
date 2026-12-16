"""Bounded hypotheses about spending and replenishment on discrete player turns."""
import re
from dataclasses import dataclass

from .playtesting import DEVICE_INPUTS, KEYS
from .world_evidence import state_fields, world_input

RESOURCES = ("energy", "fuel", "stamina", "mana", "supplies")
DELIVERY_COUNTS = ("delivered", "deliveries", "sent")
OFFERS = ("offer", "reward", "payout", "current")


def delivery_count(fields):
    if any(type(fields.get(name)) in (int, float) for name in RESOURCES):
        return next((key for key in DELIVERY_COUNTS if type(fields.get(key)) in (int, float)), None)


@dataclass(frozen=True)
class Trade:
    spend: int
    refill: int
    resource: str
    cost: float
    gain: float
    potential: float | None


def _discrete(scenario, states, metric):
    steps = scenario.steps
    return (metric and len(states) == len(steps) + 1 and not scenario.visual_setup and not scenario.standalone
            and not any(s.at_ms is not None or s.hold or s.allow_blocked or s.end_x is not None for s in steps))


def trades(scenario, states, metric):
    """Derive hypotheses only. A reward from a reordered turn requires an actual replay."""
    if not _discrete(scenario, states, metric):
        return
    steps = scenario.steps
    inputs = []
    for i, step in enumerate(steps):
        if step.expect and step.expect.area in {"ending", "restart"}:
            break
        if step.action in DEVICE_INPUTS[scenario.device] and not (step.expect and step.expect.area == "start"):
            inputs.append(i)
        elif step.action not in {"wait", "inspect"}:
            inputs.clear()
    for left, right in zip(inputs, inputs[1:]):
        if world_input(steps[left].model_dump()) == world_input(steps[right].model_dump()):
            continue
        before, middle, after = states[left], states[right], states[right + 1]
        if any(s.get("phase") != middle.get("phase") for s in states[left:right]):
            continue
        for resource in RESOURCES:
            if not all(type(state.get(key)) in (int, float) for key in (metric, resource)
                       for state in (before, middle, after)):
                continue
            if any(state.get(key) != middle[key] for key in (metric, resource)
                   for state in states[left + 1:right]):
                continue
            if before[metric] < middle[metric] == after[metric] and before[resource] > middle[resource] < after[resource]:
                spend, refill = left, right
            elif before[metric] == middle[metric] < after[metric] and before[resource] < middle[resource] > after[resource]:
                spend, refill = right, left
            else:
                continue
            cost = states[spend][resource] - states[spend + 1][resource]
            if before[resource] < cost:
                continue
            gain = after[metric] - before[metric]
            # Use a matching offer only to order trials. Do not expose hidden
            # state to the visual reviewer as a claim about what a player saw.
            potential = next((states[refill][field] - gain for field in OFFERS
                              if all(type(states[i].get(field)) in (int, float) for i in (spend, refill))
                              and states[spend][field] == gain), None)
            yield Trade(spend, refill, resource, cost, gain, potential)
            break


@dataclass(frozen=True)
class TurnBudget:
    moves: list[int]
    spend: list[int]
    refill: list[int]
    offers: dict[int, int | float]
    initial: int
    cost: int
    amount: int
    limit: int
    capped: bool
    resource: str
    offer: str
    actions: tuple[str, str]

    def affordable(self, extra, skip=None, *, probe=False):
        # An observed high point need not be the real cap. If every refill was
        # uniform, consider at most one extra refill above it as a hypothesis.
        remaining = self.initial
        limit = self.limit + (self.amount if probe and not self.capped else 0)
        for i in self.moves:
            if i == extra or (i in self.spend and i != skip):
                remaining -= self.cost
                if remaining < 0:
                    return False
            else:
                remaining = min(limit, remaining + self.amount)
        return True


def _offer(states, moves, spend, gains, metric, resource):
    def matches(key):
        return (all(type(states[i].get(key)) in (int, float) and states[i][key] > 0 for i in moves)
                and all(states[i][key] == gains[i] for i in spend))

    named = [key for key in OFFERS if key in states[moves[0]]]
    if named:
        fields = [key for key in named if key not in (metric, resource) and matches(key)]
        if len(fields) == 1:
            return fields[0]
        return
    # Unnamed offers need distinct observed payouts, an unambiguous field, and
    # variation in both directions to rule out step counters and countdowns.
    if len({gains[i] for i in spend}) < 2:
        return
    found = []
    for key in states[moves[0]]:
        if "." in key or key in (metric, resource) or not matches(key):
            continue
        values = [states[i][key] for i in moves]
        if values != sorted(values) and values != sorted(values, reverse=True):
            found.append(key)
    if len(found) == 1:
        return found[0]


def turn_budget(scenario, states, metric):
    """Look for a stationary two-action round with consistent costs and rewards."""
    if not _discrete(scenario, states, metric):
        return
    moves = []
    for i, step in enumerate(scenario.steps):
        if step.action in DEVICE_INPUTS[scenario.device]:
            moves.append(i)
        elif step.action not in {"wait", "inspect"} or states[i] != states[i + 1]:
            return
    if len(moves) < 3:
        return
    phase = states[moves[-1]].get("phase")
    # The exploration copy has no assertions. A menu-to-play transition
    # still identifies the entry input, which is never a choice to change.
    first = moves[0]
    if ((scenario.steps[first].expect and scenario.steps[first].expect.area == "start")
            or (states[first].get("phase") != phase and states[first + 1].get("phase") == phase)):
        moves = moves[1:]
    if (not phase or len(moves) < 3 or any(states[i].get("phase") != phase for i in moves)
            or not states[-1].get("phase") or states[-1].get("phase") == phase):
        return
    if any(type(s.get(metric)) not in (int, float) for s in states[moves[0]:]):
        return
    gains = {i: states[i + 1][metric] - states[i][metric] for i in moves}
    spend = [i for i in moves if gains[i] > 0]
    refill = [i for i in moves if gains[i] == 0]
    if not spend or not refill or len(spend) + len(refill) != len(moves):
        return
    actions = {i: world_input(scenario.steps[i].model_dump()) for i in moves}
    if (len({actions[i] for i in spend}) != 1 or len({actions[i] for i in refill}) != 1
            or actions[spend[0]] == actions[refill[0]]):
        return
    initial = states[moves[0]]
    resources = [key for key in RESOURCES if key != metric and key in initial]
    if not resources and len(spend) >= 2 and len(refill) >= 2:
        resources = [key for key in initial if key != metric and "." not in key]
    budgets = []
    for key in resources:
        balance = [state.get(key) for state in states]
        if any(type(n) is not int or n < 0 for n in balance[moves[0]:]):
            continue
        cost = balance[spend[0]] - balance[spend[0] + 1]
        amount = max(balance[i + 1] - balance[i] for i in refill)
        limit = max(balance[moves[0]:])
        if (cost <= 0 or amount <= 0 or any(balance[i] - balance[i + 1] != cost for i in spend)
                or any(min(limit, balance[i] + amount) != balance[i + 1] for i in refill)):
            continue

        if offer := _offer(states, moves, spend, gains, metric, key):
            values = {i: states[i][offer] for i in moves}
            capped = any(balance[i + 1] - balance[i] < amount for i in refill)
            pair = actions[spend[0]][0], actions[refill[0]][0]
            budgets.append(TurnBudget(moves, spend, refill, values, initial[key], cost, amount, limit,
                                      capped, key, offer, pair))
    if len(budgets) == 1:
        return budgets[0]


def _itinerary(budget, limit):
    """One plan per remaining quantity, prefer fewer edits on equal predicted returns."""
    plans = {budget.initial: (0, 0, ())}
    for step in budget.moves:
        following = {}
        for balance, (total, penalty, choices) in plans.items():
            for spend in (False, True):
                remaining = balance - budget.cost if spend else min(limit, balance + budget.amount)
                if remaining >= 0:
                    earned = total + (budget.offers[step] if spend else 0)
                    value = (earned, penalty - (spend != (step in budget.spend)), choices + (spend,))
                    if remaining not in following or following[remaining] < value:
                        following[remaining] = value
        plans = following
    earned, _, choices = max(plans.values())
    return earned, {i: (budget.spend[0] if chosen else budget.refill[0])
                    for i, chosen in zip(budget.moves, choices) if chosen != (i in budget.spend)}


def _supported_plan(budget, earlier, edits):
    # A change confined to the last input has not tested a subsequent offer.
    # Previously unseen consecutive choices could also change the price.
    if (set(budget.spend) ^ set(earlier.spend)) == {budget.moves[-1]}:
        return False

    def pairs(spending):
        sequence = [i in spending for i in budget.moves]
        return set(zip(sequence, sequence[1:]))

    proposed = set(budget.spend) ^ edits.keys()
    return pairs(proposed) <= pairs(earlier.spend) | pairs(budget.spend)


def _second_plan(budget, earlier):
    if not earlier or not budget or not all(type(v) is int for v in budget.offers.values()):
        return
    if (earlier.actions != budget.actions or earlier.resource != budget.resource or earlier.offer != budget.offer
            or earlier.moves != budget.moves or earlier.offers != budget.offers or earlier.cost != budget.cost
            or earlier.initial != budget.initial or earlier.amount != budget.amount or earlier.spend == budget.spend
            or (earlier.capped or budget.capped) and earlier.limit != budget.limit):
        return
    limits = [max(budget.limit, earlier.limit)]
    if not earlier.capped and not budget.capped:
        limits.append(limits[0] + budget.amount)
    prior = max(sum(b.offers[i] for i in b.spend) for b in (budget, earlier))
    for limit in limits:
        predicted, edits = _itinerary(budget, limit)
        if predicted > prior and edits:
            return edits if _supported_plan(budget, earlier, edits) else None


def _spare_turns(budget):
    for i in budget.refill:
        for j in (None, *budget.spend):
            gain = budget.offers[i] - (budget.offers[j] if j is not None else 0)
            if gain <= 0 or not budget.affordable(i, j, probe=True):
                continue
            edit = {i: budget.spend[0]} if j is None else {i: j, j: i}
            yield (budget.affordable(i, j), gain), edit


def _playable(control):
    return (control.get("tag") == "button" and control.get("clipped") is False
            and all(control.get(k) is True for k in ("visible", "enabled", "interactable", "in_viewport")))


def _labeled_move(control, action):
    """Only a rendered single-key hint, or a literal, unique button id."""
    name, text = control.get("id"), control.get("text")
    if (not isinstance(name, str) or not re.fullmatch("[a-zA-Z][a-zA-Z0-9_-]{0,47}", name)
            or not isinstance(text, str) or not text.strip()):
        return
    if action == "touch":
        return "#" + name
    caps = re.findall(r"(?<![a-zA-Z0-9])[A-Z](?![a-zA-Z0-9])", text.partition("\n")[0])
    if action == "key" and len(caps) == 1 and "Key" + caps[0] in KEYS:
        return "Key" + caps[0]


def _priced_alternative(step, observations, states, reserves):
    """Require a visible fixed price and a varying quantity across the whole round."""
    if step.selector_index is not None or len(observations) < 3 or step.action not in ("key", "touch"):
        return
    current = step.key if step.action == "key" else step.selector
    if not current:
        return
    offers = []
    for observed in observations:
        controls = [c for c in observed.get("controls") or () if isinstance(c, dict)]
        buttons = [c for c in controls if _playable(c)]
        moves = [_labeled_move(c, step.action) for c in buttons]
        if moves.count(current) != 1:
            return
        source = buttons[moves.index(current)]["id"]
        priced = []
        for c, move in zip(buttons, moves):
            if not move:
                continue
            amounts = re.findall(r"(?<![.0-9])([+\-−]?)\s*([1-9][0-9]{0,5})(?![.0-9])", c["text"])
            if len(amounts) == 2 and amounts[0][0] in ("-", "−") and amounts[1][0] in ("", "+"):
                if moves.count(move) != 1 or move == current:
                    return
                priced.append((source, c["id"], move, int(amounts[0][1]), int(amounts[1][1])))
        if len(priced) != 1 or sum(c.get("id") in priced[0][:2] for c in controls) != 2:
            return
        offers.append(priced[0])
    if len({p[:4] for p in offers}) != 1 or len({p[-1] for p in offers}) < 2:
        return
    _, _, target, cost, _ = offers[-1]
    # Distinguish an observed resource plateau from a turn counter. Check
    # the price against it and the other number against a changing field.
    if len([n for n in reserves if n >= cost]) != 1:
        return
    if any(all(type(s.get(k)) is int and s[k] == o[-1] for s, o in zip(states, offers)) for k in states[0]):
        return target


def _numbered_alternative(step, controls):
    numbered = []
    for control in controls:
        if not isinstance(control, dict):
            continue
        name = control.get("id")
        if (not isinstance(name, str) or len(name) != 2 or name[0] != "k" or name[1] not in "123456789"):
            continue
        if not _playable(control):
            return
        if step.action == "key":
            # A DOM id does not prove a key binding. Require a visible matching keycap too.
            text = control.get("text")
            if not isinstance(text, str) or text.partition("\n")[0].strip() != name[1] or "Digit" + name[1] not in KEYS:
                return
            numbered.append("Digit" + name[1])
        elif step.action == "touch" and step.selector_index is None:
            numbered.append("#" + name)
        else:
            return
    current = step.key if step.action == "key" else step.selector
    if len(numbered) == len(set(numbered)) == 2 and current in numbered:
        alternate, = set(numbered) - {current}
        return alternate


def _visible_alternative(scenario, states, metric, report):
    """For a whole round of one zero-gain move, try its visible peer once."""
    rows = report.get("steps", ())
    if len(rows) != len(scenario.steps):
        return
    moves = [i for i, step in enumerate(scenario.steps) if step.action in DEVICE_INPUTS[scenario.device]]
    if len(moves) < 3 or not moves[-1]:
        return
    phase = states[moves[-1]].get("phase")
    if not phase or states[-1].get("phase") == phase:
        return
    if states[moves[0]].get("phase") != phase:
        moves = moves[1:]  # never change the entry
    first, last = moves[0], moves[-1]
    if (any(states[i].get("phase") != phase for i in moves)
            or any(step.action not in DEVICE_INPUTS[scenario.device] and
                   (step.action not in {"wait", "inspect"} or states[i] != states[i + 1])
                   for i, step in enumerate(scenario.steps))
            or any(type(s.get(metric)) not in (float, int) or s[metric] != 0 for s in states[first:])
            or len({world_input(scenario.steps[i].model_dump()) for i in moves}) != 1):
        return
    reserves = {key: states[-1][key] for key in states[first] if "." not in key
                and all(type(state.get(key)) is int and state[key] >= 0 for state in states[first:])
                and all(states[i + 1][key] >= states[i][key] for i in moves)
                and states[-1][key] > states[first][key]}
    if not reserves:
        return
    step = scenario.steps[last]
    observed = [report.get("initial") if not i else rows[i - 1].get("observation") for i in moves]
    if any(o is not None and not isinstance(o, dict) for o in observed):
        return
    target = None
    if any(key in reserves for key in RESOURCES):
        target = _numbered_alternative(step, (observed[-1] or {}).get("controls") or ())
    if not target and all(observed):
        stable = [n for key, n in reserves.items() if all(states[i][key] == n for i in moves[-2:])]
        target = _priced_alternative(step, observed, [states[i] for i in moves], stable)
    if target:
        steps = scenario.steps.copy()
        field = "key" if step.action == "key" else "selector"
        steps[last] = step.model_copy(update={field: target, "label": target})
        return steps


def order_variants(scenario, states, metric, report=None, *, budget=None, earlier=None):
    if not _discrete(scenario, states, metric):
        return
    if budget:
        edits = list(_spare_turns(budget))
        if plan := _second_plan(budget, earlier):
            edits.insert(0, ((True, float("inf")), plan))
    else:
        edits = [((True, t.potential or 0), {t.spend: t.refill, t.refill: t.spend})
                 for t in trades(scenario, states, metric) if t.potential is None or t.potential > 0]
    if not edits and report and (alternative := _visible_alternative(scenario, states, metric, report)):
        yield alternative
    for _, replacements in sorted(edits, key=lambda edit: edit[0], reverse=True):
        steps = scenario.steps.copy()
        for target, source in replacements.items():
            # Keep the original time slots, waits and seed.
            steps[target] = scenario.steps[source].model_copy(update=dict(duration_ms=steps[target].duration_ms))
        yield steps


def maker_trade(scenario, report):
    """Give the maker one observed trade-off, without using a page or changing the QA route."""
    if not report.get("ok") or report.get("blocked_inputs") or report.get("blocked_requests"):
        return
    metric = next((s.expect.path for s in scenario.steps if s.expect and s.expect.check_id == "positive"
                   and s.expect.source == "state"), None)
    if not metric:
        return
    states = [state_fields(report.get("initial") or {})]
    for row in report["steps"]:
        if row.get("reloaded") or row.get("blocked_input") or row.get("error"):
            return
        states.append(state_fields(row.get("observation") or {}))
    if trade := max(trades(scenario, states, metric), key=lambda item: item.potential or 0, default=None):
        return dict(spend_step=trade.spend, refill_step=trade.refill, resource=trade.resource,
                    cost=trade.cost, metric=metric, gain=trade.gain)
