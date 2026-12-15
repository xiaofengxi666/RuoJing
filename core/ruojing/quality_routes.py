"""Saved player routes shared by Web production and the independent browser benchmark."""
import math
import re
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from .playtest_assets import read_json
from .playtesting import PlayScenario, gameplay_checks, scenario_key
from .preview import ordinary_file
from .slide_evidence import SLIDE_INSTRUCTIONS, slide_contract, slide_pair_problem, slide_problem, validate_slide_steps
from .storage import content_revision


ROUTE_FILE = "quality-routes.json"
DEVICES = ("desktop", "mobile")
RELATIONS = {"greater": "A > B", "less": "A < B", "different": "A ≠ B"}
CONTRACT_LINE = re.compile(r"^[ \t]*玩法验收契约[ \t]*[:：][ \t]*(.*)$", re.MULTILINE)
RouteId = Annotated[str, Field(pattern=r"^[\w.-]{1,64}$")]


class ChoiceContract(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    metric: str = Field(pattern=r"^[\w-]+(?:\.[\w-]+)*$", max_length=120)
    relation: Literal["greater", "less", "different"] = "different"
    seed: int = Field(123, ge=0, le=4294967295)
    wait_turn: bool = False
    delivery_routes: dict[Literal["A", "B"], RouteId] | None = Field(None, min_length=2)

    @model_validator(mode="after")
    def distinct_routes(self):
        if self.wait_turn and self.delivery_routes:
            raise ValueError("等待回合和送达结算不能使用同一个选择标记")
        if self.delivery_routes and len(set(self.delivery_routes.values())) != 2:
            raise ValueError("送达路线 A、B 必须不同")
        return self


def choice_instructions(requirement):
    metric = requirement.get("metric") or "同一玩法状态字段"
    relation = RELATIONS[requirement.get("relation", "different")]
    text = f"双端各自比较 {metric}，要求 {relation}，seed={requirement['seed']}。"
    if slide_contract(requirement):
        text += SLIDE_INSTRUCTIONS
    elif requirement.get("wait_turn"):
        text += "A 在相同操作前多等一回合（wait-turn），B 立即操作；在相同输入步骤取样。"
    if paths := requirement.get("delivery_routes"):
        text += (f"两路均在 ending 断言通过时读取 delivered=true、route（A={paths['A']}、B={paths['B']}）"
                 f"和正数最终用时 {metric}。")
    return text


def requested_routes(prompt):
    declarations = CONTRACT_LINE.findall(prompt)
    if declarations:
        if len(declarations) != 1:
            raise ValueError("仅允许一条玩法验收契约")
        try:
            contract = ChoiceContract.model_validate_json(declarations[0])
        except ValidationError as exc:
            issue = exc.errors(include_input=False, include_url=False)[0]
            field = ".".join(map(str, issue["loc"]))
            raise ValueError(f"玩法验收契约 {field} 无效：{issue['msg']}") from None
        return contract.model_dump(exclude_none=True)
    text = prompt.casefold()
    if (not re.search(r"desktop|桌面|电脑|pc\b", text)
            or not re.search(r"mobile|手机|移动端|触屏", text)
            or not re.search(r"(?<![a-z])a\s*(?:[/／、,，&和与]|and)\s*b(?![a-z])", text)
            or not re.search(r"quality-routes\.json|路线|回放|routes?\b|replays?\b", text)):
        return None
    match = re.search(r"""expect\.path\s*=\s*["'`“]([\w.-]{1,120})["'`”]""", prompt, re.I)
    requirement = {"metric": match[1] if match else None, "seed": 123}
    if requirement["metric"] == "tileId" and "wait-turn" in text:
        requirement.update(wait_turn=True, relation="different")
    return requirement


def _finite_number(value):
    return type(value) is int or (type(value) is float and math.isfinite(value))


def choice_relation(values, relation="different"):
    """Only a measured, comparable pair can demonstrate a violated relation."""
    if len(values) != 2 or any(type(value) not in (int, float, str) or value == "" for value in values):
        return None
    left, right = values
    if all(_finite_number(value) for value in values):
        return {"greater": left > right, "less": left < right, "different": left != right}.get(relation)
    if relation == "different" and type(left) is type(right) is str:
        return left != right
    return None


def compare_choices(values, relation="different"):
    return choice_relation(values, relation) is True


def decision_keys(routes, requirement):
    keys = {}
    for name, scenario in routes.items():
        prefix = scenario
        if not requirement.get("delivery_routes"):
            end = next(index for index, step in enumerate(scenario.steps) if step.label == "choice-result")
            prefix = scenario.model_copy(update={"steps": scenario.steps[:end + 1]})
        keys[name] = content_revision(scenario_key(prefix.model_dump()).encode())
    return keys


def comparison_problem(device, values, requirement, *, records=()):
    if slide_contract(requirement) and (problem := slide_pair_problem(records)):
        return f"{device} {problem}"
    relation = requirement.get("relation", "different")
    if compare_choices(values, relation):
        return ""
    metric = requirement.get("metric") or "玩法结果"
    expected = RELATIONS.get(relation, "有效的比较关系")
    return f"{device} choice-result 要求 {metric} 满足 {expected}，实测 A={values[0]!r}，B={values[1]!r}"


def observed_choice(record, requirement, branch, *, scenario=None):
    """Read the marked observation or the actual delivery event from a full browser report."""
    checks = gameplay_checks(record)
    if scenario is not None:
        index = next(index for index, step in enumerate(scenario.steps) if step.label == "choice-result")
        metric = scenario.steps[index].expect.path
        marker = next((check for check in checks if check.get("step") == index and check.get("source") == "state"
                       and check.get("path") == metric and check.get("label") == "choice-result" and check.get("passed")), None)
        frame = any(shot.get("step_index") == index and shot.get("label") == "choice-result"
                    for shot in record.get("screenshots", []))
        if not marker or not frame:
            return None, f"步骤 {index} choice-result 缺少 {metric} 的通过断言或实机截图"
    else:
        marker = next((check for check in checks if check.get("label") == "choice-result" and check.get("passed")), None)
    if marker and slide_contract(requirement):
        return marker.get("actual"), slide_problem(record, branch, marker)
    if not (routes := requirement.get("delivery_routes")):
        return (marker.get("actual"), "") if marker else (None, "缺少 choice-result 通过断言")
    ending = next((check for check in reversed(checks) if check.get("area") == "ending" and check.get("passed")), None)
    steps = record.get("steps", [])
    position = ending.get("step") if ending else None
    if type(position) is not int or not 0 <= position < len(steps):
        return None, "缺少通过的送达结算断言或对应观测"
    state = (steps[position].get("observation") or {}).get("state")
    if not isinstance(state, dict):
        return None, "结算时缺少有效的游戏状态"
    seconds = state
    for key in requirement["metric"].split("."):
        seconds = seconds.get(key) if isinstance(seconds, dict) else None
    if state.get("delivered") is not True or not _finite_number(seconds) or seconds <= 0:
        return None, "结算时缺少送达状态或最终用时"
    if state.get("route") != routes[branch]:
        return seconds, f"实际送达路线为 {state.get('route')!r}，预期 {routes[branch]!r}"
    return seconds, ""


def _player_input(step):
    if step.action == "key":
        target = step.key
    elif step.action in {"click", "touch"}:
        position = (step.selector, step.selector_index) if step.selector else (step.x, step.y)
        gesture = (step.end_x, step.end_y) if step.end_x is not None and step.end_y is not None else None
        target = (position, step.button if step.action == "click" else gesture)
    else:
        target = None
    return step.action, target, step.hold, step.at_ms, step.duration_ms


def _check_wait_inputs(device, first, second):
    mismatch = f"{device}: setup and slide inputs must match except for wait-turn"
    if len(first) != len(second):
        raise ValueError(f"{mismatch}；去掉 wait-turn 后，开局至 choice-result 的输入数 A={len(first)}，B={len(second)}")
    for number, (left, right) in enumerate(zip(first, second), 1):
        if left == right:
            continue
        where = "choice-result" if number == len(first) else f"开局第 {number} 个输入"
        if left[:-1] == right[:-1]:
            raise ValueError(f"{device} {where} 的 duration_ms 不一致：A={left[-1]}，B={right[-1]}。"
                             "请统一两路按住时长，不要按动画时长分别设置。")
        raise ValueError(f"{mismatch}；请统一{where}的操作、目标和组合键")


def route_specs(game, case, seed, *, devices=DEVICES, allow_partial=False):
    if not (game / ROUTE_FILE).is_file():
        raise ValueError(f"缺少 {ROUTE_FILE}，请在工程根目录写入可回放的桌面与手机 A/B 玩家操作")
    try:
        raw = read_json(ordinary_file(game.resolve(), ROUTE_FILE), limit=256_000)
    except ValueError as exc:
        raise ValueError(f"{ROUTE_FILE} 读取失败：{exc}") from exc
    if (not isinstance(raw, dict) or not raw or set(raw) - set(DEVICES)
            or not allow_partial and not set(devices) <= raw.keys()):
        raise ValueError(f"{ROUTE_FILE} 需要 {'、'.join(devices)} 路线")
    routes = {}
    metric = case.get("metric")
    for device in devices:
        if device not in raw:
            continue
        if not isinstance(raw[device], dict) or set(raw[device]) != {"A", "B"}:
            raise ValueError(f"{device} 缺少 A/B 路线")
        choices = []
        matched_inputs = []
        for branch in ("A", "B"):
            name = f"{device}-{branch}"
            spec = raw[device][branch]
            if isinstance(spec, list):
                spec = {"steps": spec}
            if not isinstance(spec, dict) or set(spec) - {"steps", "audio_check"}:
                raise ValueError(f"{name} 需要步骤数组或含 steps、可选 audio_check 的对象")
            try:
                scenario = PlayScenario(name=name, device=device, seed=seed, **spec)
            except ValidationError as exc:
                issue = exc.errors(include_input=False, include_url=False)[0]
                path = ".".join(str(part) for part in issue["loc"])
                raise ValueError(f"{name} {path}：{issue['msg']}") from None
            for index, step in enumerate(scenario.steps):
                if (device == "mobile" and (step.action in {"key", "click"} or step.hold)
                        or device == "desktop" and step.action == "touch"):
                    raise ValueError(f"{name} 步骤 {index} 需要使用{'触屏' if device == 'mobile' else '键鼠'}输入")
            markers = [i for i, step in enumerate(scenario.steps) if step.label == "choice-result"]
            marker = scenario.steps[markers[0]] if len(markers) == 1 else None
            if (not marker or not marker.capture or not marker.expect or marker.expect.source != "state"
                    or not marker.expect.path or (metric and marker.expect.path != metric)):
                raise ValueError(f"{name} 需要唯一 choice-result 关键帧与 {metric or '同一玩法字段'} 的状态断言")
            metric = marker.expect.path
            if case.get("wait_turn"):
                prefix = [step for step in scenario.steps[:markers[0]] if step.action != "inspect"]
                if marker.action not in {"key", "touch", "click"}:
                    raise ValueError(f"{name}: choice-result must capture the slide input")
                if slide_contract(case):
                    validate_slide_steps(scenario, branch, markers[0])
                waits = [index for index, step in enumerate(prefix) if step.label == "wait-turn"]
                if branch == "A":
                    if not prefix or waits != [len(prefix) - 1]:
                        raise ValueError(f"{name}: expected wait-turn immediately before sliding")
                    prefix.pop()
                elif waits:
                    raise ValueError(f"{name}: expected immediate slide")
                matched_inputs.append([_player_input(step) for step in [*prefix, marker]])
            choices.append([_player_input(s) for s in scenario.steps[:markers[0] + 1] if s.action != "inspect"])
            routes[name] = scenario
        if matched_inputs:
            _check_wait_inputs(device, *matched_inputs)
        if choices[0] == choices[1]:
            raise ValueError(f"{device} 两条路线在选择结果前的玩家操作完全相同")
    return routes


def match_saved_choice(scenario, routes):
    """Apply a saved route's defaults before a matching manual playtest actually runs."""
    if scenario.visual_setup or scenario.standalone or scenario.entry != "index.html":
        return scenario
    for saved in routes.values():
        if saved.device != scenario.device:
            continue
        seed = saved.seed if scenario.seed is None else scenario.seed
        candidate = scenario.model_copy(update={"name": saved.name, "seed": seed})
        # Use the same typed comparisons as delivery. In particular, True is not numeric 1.
        if scenario_key(candidate.model_dump()) == scenario_key(saved.model_dump()):
            return candidate
    return scenario
