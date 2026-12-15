"""Advisory player decisions, independent of the delivery contract."""
import hashlib
import math
import random
import re

from .playtesting import PlayScenario, PlayStep, _state_value
from .quality_routes import ROUTE_FILE, _player_input, route_specs
from .web_artifact import is_public_web_file


_EXCLUDED = re.compile(
    r"原型|仅做|只做|纯展示|概念图|策划案|不(?:需要|要|用|允许|含|做|提供|能|包含)[^，。,.；;\n]{0,16}(?:选择|取舍|分支|路线|岔路|对照|或)|"
    r"无(?:分支|选择|岔路)|(?:无需|没有)(?:任何)?(?:分支|选择|岔路|取舍|对照)|\b(?:prototype|mockup|no choices?|no branching)\b", re.I)
_SETTING = re.compile(
    r"设置|画质|键鼠|触[摸屏]|键盘|手柄|鼠标|横[竖屏]|竖屏|桌面|移动端|手机|电脑|音量|静音|语言|中文|英文|"
    r"主题|配色|皮肤|背景图|美术|风格|难度模式|按键|按钮颜色|全屏|窗口模式|"
    r"\b(?:settings?|keyboard|touch|mouse|language|skin|theme|volume|color|style)\b", re.I)
_DECISIONS = (
    (r"(?:岔路|分岔|分叉|分道).{0,25}(?:风险|奖励|代价|捷径)|(?:捷径|绕路).{0,25}(?:绕路|捷径)|"
     r"\b(?:shortcut|fork)\b.{0,40}\b(?:risk|reward|detour)\b", "在分岔前能否读出风险，走法改变了什么收益或代价"),
    (r"(?:对话|选择|决定|回答|选项).{0,28}(?:影响|改变|决定|导致|不同|后续|结局)|"
     r"\b(?:choice|dialogue|decision)s?\b.{0,50}\b(?:affect|change|determine|ending)\w*", "比较下一场能见到谁、能做什么，不只看选项编号"),
    (r"(?:和|与|对比|相较).{1,18}(?:不同的?|改变|取决于|影响|决定).{0,16}(?:宽度|距离|落点|收益|得分|代价|奖励|伤害|资源)",
     "同一时机或位置偏一点，玩家付出什么代价，还能否恢复"),
    (r"(?:玩家|可以|能够|可选|选择|你能|可用|可在|能在|要么|是先|可(?=[\u4e00-\u9fff])).{1,46}(?:也可|也能|或[者是]?|还是|要么|与.{1,15}之间)|"
     r"(?:取舍|权衡|二选一)|\b(?:choose|decide|either|players? can)\b.{1,70}\b(?:or|between|versus)\b",
     "在同一局面改一次决定，比较后续的资源、进度或结局"),
)


def gameplay_revision(storage, pid, *, include_css=False):
    """Ignore plans and routes; a stylesheet can expose previously hidden teaching."""
    digest = hashlib.sha256()
    extensions = (".html", ".htm", ".js", ".mjs", ".wasm", ".json", ".csv", ".data", ".xml", ".bin")
    if include_css:
        extensions += (".css",)
    for path in storage.list_game_files(pid):
        name = path.lower()
        if (name not in {ROUTE_FILE, "game-design.json", "game-assets.json"} and is_public_web_file(path)
                and name.endswith(extensions)):
            digest.update(path.encode() + b"\0" + bytes.fromhex(storage.game_file_digest(pid, path)[0]))
    return digest.hexdigest()


def infer_decision(prompt):
    if _EXCLUDED.search(prompt):
        return None
    for sentence in re.split(r"[。；;！!?？\n]", prompt):
        for pattern, focus in _DECISIONS:
            match = re.search(pattern, sentence, re.I)
            if not match:
                continue
            excerpt = sentence[max(0, sentence.rfind("，", 0, match.start()) + 1):].strip()
            if not _SETTING.search(excerpt):
                return dict(source=excerpt[:240], focus=focus)
    return None


def strategy_window(scenario, *, allow_repeated=False):
    if (scenario.seed is None or scenario.visual_setup or scenario.standalone or scenario.entry != "index.html"
            or scenario.has_manual_audio() or any(step.label in {"choice", "wait-turn", "choice-result"}
                                                  for step in scenario.steps)):
        return None
    inputs = {"touch"} if scenario.device == "mobile" else {"key", "click"}
    actions = []
    start = None
    for index, step in enumerate(scenario.steps):
        if step.hold or step.allow_blocked or step.action not in inputs | {"inspect", "wait"}:
            return None
        check = step.expect
        if check and check.area == "restart":
            return None
        if check and check.area == "start":
            if (start is not None or step.action not in inputs or check.source != "state" or check.path != "phase"
                    or check.operator != "equals" or check.value != "playing"):
                return None
            start = index + 1
            continue
        if step.action in inputs:
            if start is None:
                return None
            actions.append(_player_input(step)[:2])
        if check and check.area == "ending":
            if (start is not None and check.source == "state" and check.path == "phase" and check.operator == "equals"
                    and check.value == "won" and (allow_repeated or len(set(actions)) >= 2)):
                return start, index, "phase"
            return None
    return None


def _strategy_variants(original, start, seed):
    positions = [index for index, step in enumerate(original) if index >= start and step.action in {"key", "click", "touch"}]
    inputs = [original[index] for index in positions]
    shuffled = inputs.copy()
    random.Random(seed).shuffle(shuffled)
    if all(_player_input(left)[:2] == _player_input(right)[:2] for left, right in zip(inputs, shuffled)):
        shuffled = inputs[1:] + inputs[:1]
    random_steps, idle = original.copy(), original.copy()
    for index, action in zip(positions, shuffled):
        duration = original[index].duration_ms
        random_steps[index] = action.model_copy(update={"duration_ms": duration})
        idle[index] = PlayStep(action="wait", label="无输入观察", duration_ms=duration)
    return [("random", random_steps), ("idle", idle)]


def decision_window(scenario):
    if scenario.seed is None or scenario.visual_setup or scenario.standalone or scenario.entry != "index.html":
        return None
    if window := strategy_window(scenario):
        return window
    steps = scenario.steps
    markers = [index for index, step in enumerate(steps) if step.label == "choice-result"]
    decisions = [index for index, step in enumerate(steps) if step.label in {"choice", "wait-turn"}]
    if len(markers) > 1 or len(decisions) > 1:
        return None
    inputs = {"touch"} if scenario.device == "mobile" else {"key", "click"}
    if not decisions:
        decisions = [index for index, step in enumerate(steps) if step.purpose == "core" and step.action in inputs
                     and (not markers or index <= markers[0])]
    if not decisions:
        return None
    start = decisions[-1] if markers else decisions[0]
    if steps[start].action not in inputs:
        return None
    if not markers:
        markers = [index for index, step in enumerate(steps) if index >= start and step.expect
                   and step.expect.source == "state" and step.expect.area in {"progress", "ending"}]
    if not markers or markers[0] < start:
        return None
    end = markers[0]
    metric = steps[end].expect
    if (not metric or metric.source != "state" or not metric.path
            or any(step.expect and step.expect.area == "restart" for step in steps[:end + 1])
            or any(step.allow_blocked or step.action not in inputs | {"wait", "inspect"} or scenario.device == "mobile" and step.hold
                   for step in steps[:end + 1])):
        return None
    return start, end, metric.path


def _inputs(steps):
    return [_player_input(step) for step in steps if step.action != "inspect"]


def wait_slide_pair(routes, window):
    start, end, metric = window
    original, other = routes.values()
    return (metric == "tileId" and end == start + 1 and original.steps[start].label == "wait-turn"
            and original.steps[end].label == "choice-result" and other.steps[-1].label == "choice-result"
            and _inputs(original.steps[:start] + original.steps[end:]) == _inputs(other.steps))


def _other_branch(game, scenario, original, metric):
    if not (game / ROUTE_FILE).is_file():
        return None
    try:
        routes = route_specs(game, {"metric": metric}, scenario.seed, devices=(scenario.device,))
    except (OSError, ValueError):
        return None
    branches = []
    for route in routes.values():
        end = next(index for index, step in enumerate(route.steps) if step.label == "choice-result")
        branches.append(route.steps[:end + 1])
    for index, steps in enumerate(branches):
        if _inputs(steps) == _inputs(original):
            return branches[1 - index]
    return None


def decision_routes(game, scenario, window):
    """Keep the observed prefix; never carry a success assertion into a counterfactual."""
    start, end, metric = window
    original = scenario.steps[:end + 1]
    prefix, action, tail = original[:start], original[start], original[start + 1:]
    candidates = [("original", original)]
    if window == strategy_window(scenario):
        candidates.extend(_strategy_variants(original, start, scenario.seed))
    else:
        other = _other_branch(game, scenario, original, metric)
        if other and _inputs(other[:start]) == _inputs(prefix):
            candidates.append(("alternate", other))
        candidates.append(("omit", prefix + tail))
        following = next((step for step in tail if step.action in {"key", "click", "touch"}), None)
        if following or original[-1].expect.area != "ending":
            repeated = [following, *tail] if following else [action, action, *tail]
            candidates.append(("repeat", prefix + repeated))
        candidates.append(("delay", [*prefix, PlayStep(action="wait", label="delay", duration_ms=250), action, *tail]))
    routes = {}
    for name, steps in candidates:
        if ((name != "idle" and not any(step.action in {"key", "click", "touch"} for step in steps[start:]))
                or any(step.allow_blocked for step in steps)
                or any(_inputs(steps) == _inputs(route.steps) for route in routes.values())):
            continue
        clean = [step.model_copy(update=dict(expect=None, purpose=None, burst=False,
                 capture=index in {start - 1, start, len(steps) - 1})) for index, step in enumerate(steps)]
        try:
            routes[name] = PlayScenario(name="decision-" + name, device=scenario.device, seed=scenario.seed,
                                        width=scenario.width, height=scenario.height, steps=clean)
        except ValueError:
            continue
        if len(routes) == 3:
            break
    return routes


def measured_outcome(report, index, metric):
    if (not report.get("ok") or report.get("errors") or report.get("blocked_requests") or report.get("blocked_inputs")
            or report.get("nonfinite_state") or index < -1 or len(report.get("steps", [])) <= index):
        return None
    observation = report.get("initial") if index == -1 else report["steps"][index].get("observation")
    # Use the same object keys and array offsets as the original play assertion.
    value = _state_value(observation or {}, metric)
    if (type(value) not in (bool, str, int, float) or value == "" or isinstance(value, str) and len(value) > 120
            or type(value) is float and not math.isfinite(value)):
        return None
    return value


def strategy_observation(trial, reports):
    outcomes = {name: row["value"] for name, row in trial["routes"].items()}
    if outcomes["original"] != "won":
        return {"strategy_signal": "reference_changed"}
    if outcomes["idle"] == "won":
        return {"strategy_signal": "idle_won"}
    if outcomes["random"] != "won":
        return {"strategy_signal": "reference_only"}
    result = {"strategy_signal": "random_won"}
    if metric := trial.get("progress_metric"):
        end = min(len(reports[name]["steps"]) for name in ("original", "random"))
        for index in range(trial["decision_step"], end):
            original = measured_outcome(reports["original"], index, metric)
            shuffled = measured_outcome(reports["random"], index, metric)
            if original is not None and shuffled is not None and original != shuffled:
                result["progress_difference"] = dict(step=index, original=original, random=shuffled)
                break
    return result
