"""A screen-only, abstaining first-choice policy and a separate paired evaluator."""
import json
import re

from .player_strategies import hint_steps, read_first_screen
from .strategy_search import COSTS, RESOURCES, REWARDS, comparison


_GAP = re.compile(r"([\w]{1,10}?)(?:缺口|还缺|短缺|缺)\s*[:：]?\s*(\d{1,5})")
_GAIN = re.compile(r"([\w]{1,10}?)(?:容量)?\s*\+\s*(\d{1,5})")
_EFFECT = re.compile(r"[，,：:]\s*[^，。；]{0,10}(?:可以|可|能|会|获得|得到|增加|减少|解锁)[^，。；]{1,24}[。！!]?$")
_NEGATIVE = re.compile(r"不|别|勿|无效|失败|禁止|无法|避免|切忌|错误|没法|失去|扣除")
_RETRY = re.compile(r"下次|再试|重试|下回再|重新来")


def _gap_choices(lines, buttons):
    gaps = {}
    for line in lines:
        for clause in re.split(r"[，,。；;·｜|]", line):
            if match := _GAP.fullmatch(clause.strip()):
                if match[1] in gaps:
                    return set()
                gaps[match[1]] = int(match[2])
    gains, matched = {}, set()
    for button in buttons:
        offers = [match for part in button.get("parts", [button["text"]]) if (match := _GAIN.fullmatch(part))]
        if len(offers) != 1 or offers[0][1] not in gaps:
            continue
        resource, gain = offers[0].groups()
        matched.add(resource)
        gains[("point", button["x"], button["y"])] = min(gaps[resource], int(gain))
    if len(gaps) < 2 or matched != gaps.keys() or len(gains) < 2 or not max(gains.values()):
        return set()
    return {target for target, value in gains.items() if value == max(gains.values())}


def choose(screen, device, *, retry_lines=None):
    buttons = screen["buttons"]
    lines = screen["lines"] if retry_lines is None else retry_lines
    choices = _gap_choices(lines, buttons) if retry_lines is None else set()
    policy = "gap" if choices else "effect"
    for line in lines:
        if retry_lines is not None and (line in screen["lines"] or not _RETRY.search(line)):
            continue
        if _NEGATIVE.search(line) or not (effect := _EFFECT.search(line)):
            continue
        commands = hint_steps(dict(lines=[line[:effect.start()]], buttons=buttons), device)
        for step in commands:
            choices.add(("key", step.key) if step.action == "key" else ("point", step.x, step.y))
    if len(choices) != 1:
        return dict(policy="ambiguous" if choices else "no_cue")
    return dict(policy=policy, target=list(choices.pop()))


async def before_choice(cdp, device):
    screen = await read_first_screen(cdp, grouped_buttons=True)
    return dict(screen=screen, first=choose(screen, device), feedback=[])


async def after_choice(cdp, sample, device):
    lines = (await read_first_screen(cdp))["lines"]
    sample["feedback"].append(lines)
    sample["retry"] = choose(sample["screen"], device, retry_lines=[line for page in sample["feedback"] for line in page])


def _target(entry, screen):
    action = entry["action"]
    if action.get("hold") or entry.get("blocked_input"):
        return None
    if action["action"] == "key":
        return ["key", action["key"]]
    if action.get("button", "left") != "left" or action.get("end_x") is not None:
        return None
    point = entry.get("input_point")
    matches = [button for button in screen["buttons"] if point == [button["x"], button["y"]]]
    if len(matches) == 1:
        return ["point", *point]


def _grade(prediction, better, worse):
    if not prediction:
        return "unverified"
    if "target" not in prediction:
        return "unclear"
    if prediction["target"] == better:
        return "guided"
    return "misdirected" if prediction["target"] == worse else "unobserved"


def teaching_result(reference, alternate, start, original, other):
    if not original or not other:
        return None
    outcomes = comparison(original, other), comparison(other, original)
    if outcomes.count("different") != 1 or "unverified" in outcomes:
        return None
    winner = outcomes.index("different")
    pair = [report["steps"][start] for report in (reference, alternate)]
    left, right = [entry.get("teaching") or {} for entry in pair]
    screen = left.get("screen")
    if (not screen or not screen.get("lines") or screen != right.get("screen") or not left.get("first")
            or left["first"] != right.get("first")):
        return None
    targets = [_target(entry, screen) for entry in pair]
    if not all(targets) or targets[0] == targets[1]:
        return None
    better, worse = targets[winner], targets[1 - winner]
    results = [original["ending"], other["ending"]]
    deltas = {field: [state[field] for state in results] for field in REWARDS + RESOURCES + COSTS
              if field in results[0] and results[0][field] != results[1][field]}
    return dict(first=_grade(left["first"], better, worse), policy=left["first"]["policy"],
                retry=_grade((left, right)[1 - winner].get("retry"), better, worse),
                higher="alternate" if winner else "reference", outcomes=deltas,
                reference_id=reference["id"], alternate_id=alternate["id"])


def same_play(previous, current):
    def states(report):
        return [step.get("observation", {}).get("state") for step in report["steps"]]

    old, new = states(previous), states(current)
    return (all(isinstance(state, dict) for state in old) and len(old) == len(new)
            and json.dumps(old, sort_keys=True) == json.dumps(new, sort_keys=True))
