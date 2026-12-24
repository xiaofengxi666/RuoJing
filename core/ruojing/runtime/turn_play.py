"""Translate frozen, discrete gameplay predictions to ordinary bounded Web playtests."""
from ..playtesting import Expectation, PlayScenario, PlayStep
from .turn_model import Rules, State


TITLES = {"empty": "资源不足时再次操作", "locked": "少一把钥匙尝试进入", "early": "少等一回合尝试进入",
          "undo": "保留已有进度并撤回", "loss": "未达胜利分数", "full": "资源已满仍占回合",
          "alternative": "交替操作核对总收益", "optimum": "搜索最高收益路线", "opening": "换首步后争取最高收益"}
_LABELS = {"start": "开始游戏", "core": "执行主要操作", "undo": "撤回上一步", "wait": "等待一回合",
           "enter": "进入第二关", "skip": "跳过一回合", "charge": "补充资源", "restart": "开始新一局"}


def _predictions(rule, name):
    model = Rules(**rule["model"])
    actions = rule["paths"][name]
    previous = {}
    for i, (act, state, denied) in enumerate(model.trace(actions)):
        values = model.fields(state)
        field = {"start": "phase", "charge": "power", "enter": "level", "wait": "unlocked"}.get(
            act, "keys" if model.finish == "gate" else "score")
        if act == "skip" and state.done:
            field = "outcome"
        mark = "start" if not i else "core" if i == 1 else "peak" if i == len(actions) else None
        yield act, mark, field, values[field], denied
        # Verify all fields on denied actions and rollback. During legal moves check
        # every change, both sides of a resource exchange and both unlock boundaries.
        for key, value in values.items():
            if key == field or state.done and key == "phase":
                continue
            if (denied or act in {"start", "undo", "charge", "skip"} or key in {"power", "unlocked"}
                    or key == "phase" and model.rounds
                    or previous.get(key) != value):
                yield None, None, key, value, False
        previous = values
        if state.done:
            yield None, "ending", "phase", "done", False
    if name == "main":
        if not state.done:
            raise ValueError("主路线未能结算")
        yield "restart", "restart", "phase", "playing", False
        for key, value in model.fields(State(power=model.initial)).items():
            if key != "phase":
                yield None, None, key, value, False


def fits(rule):
    # Each denied touch has a second, absolute check after its unchanged assertion.
    return len(rule["paths"]) <= 5 and all(
        sum(1 + denied for *_, denied in _predictions(rule, name)) <= 40 for name in rule["paths"])


def _settle(rule, act, field):
    # Weighted deliveries can resolve after a flight animation. Check the phase
    # after the transition, without stretching a press or changing the expected result.
    return not act and field == "phase" and rule["model"]["finish"] == "total"


def walk_data(rule):
    steps = []
    for act, mark, field, value, denied in _predictions(rule, "main"):
        if denied:
            raise ValueError("主路线包含无效操作")
        step = dict(path=field, value=value, mark=mark, label=_LABELS.get(act, "核对" + field))
        if act:
            step["key"], step["touch"] = rule["bindings"][act]
        elif _settle(rule, act, field):
            step["wait"] = 800
        steps.append(step)
    return dict(steps=steps)


def _probe(rule, name, device):
    steps = []
    for act, _, field, value, denied in _predictions(rule, name):
        label = _LABELS.get(act, "核对" + field)
        target = dict(action="inspect")
        if act:
            key, button = rule["bindings"][act]
            target = dict(action="key", key=key) if device == "desktop" else dict(action="touch", selector=button)
        if denied:
            label += "应无效"
        blocked = denied and device == "mobile"
        expect = Expectation(area="feedback", path=field, value=value)
        if blocked:
            # A disabled button can establish lack of access, never a successful touch.
            expect = Expectation(area="feedback", path=field, operator="unchanged")
        if _settle(rule, act, field):
            target["action"] = "wait"
        duration = 800 if target["action"] == "wait" else 60
        steps.append(PlayStep(**target, duration_ms=duration, label=label, allow_blocked=blocked, expect=expect))
        if blocked:
            steps.append(PlayStep(action="inspect", label="核对" + field,
                                  expect=Expectation(area="feedback", path=field, value=value)))
    return PlayScenario(name=TITLES[name] + "-" + device, seed=123, device=device, steps=steps)


def probe_groups(rule, devices):
    return {name: [_probe(rule, name, device) for device in devices] for name in rule["paths"] if name != "main"}


def probes(rule, devices):
    return [route for group in probe_groups(rule, devices).values() for route in group]
