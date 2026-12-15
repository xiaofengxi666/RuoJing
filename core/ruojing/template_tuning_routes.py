"""Build the six initial replay baselines for a newly tuned template copy."""
import json

from .playtesting import ReplayScenario, ReplayStep
from .template_manifest import STRATEGY_FILE, TemplateStrategies
from .template_tuning import GLIDER, ICE, WIND

DIRECTION = {"left": "向左滑行", "right": "向右滑行", "up": "向上滑行", "down": "向下滑行",
             "west": "切换西渠风机", "east": "切换东渠风机", "middle": "切换中渠风机",
             "ahead": "向前滑翔", "open-sluice": "不部署风机直接开闸"}
WEAK_FIELD = {ICE: ("spent", None), GLIDER: ("integrity", "wing_strength"), WIND: ("shield", "shield_limit")}


def _json_bytes(value):
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode()


def _win(baseline, guide, row, values):
    identity = guide["id"]
    # Keep the original start, control assertion, climax capture, overflow and restart checks.
    steps = baseline.model_dump()["steps"]
    start, first, ending, tail = steps[0], steps[1], steps[-4], steps[-3:]
    actions = row["actions"]
    wave = 0
    result = [start]
    for index, action in enumerate(actions):
        if action == "open-sluice":
            wave += 1
        if index == 0:
            step = first
            if identity == ICE:
                step["expect"]["value"] = row["progress"]
                if values["glide_range"] == 1:
                    step["label"] = "向右滑行一格"
        elif index == len(actions) - 1:
            step = ending
        elif identity == GLIDER:
            step = steps[index + 1]
            if index == 1:
                step["expect"]["value"] = row["progress"]
        elif identity == WIND and action == "open-sluice":
            step = steps[3 if wave == 1 else 6]
            if wave == 2:
                step["expect"]["value"] = row["progress"]
        else:
            step = dict(label=f"第 {index + 1} 次操作 · {DIRECTION[action]}", duration_ms=75)
            if identity == ICE and index == 1:
                step.update(capture=True, expect=steps[2]["expect"])
        if baseline.device == "desktop":
            step.update(action="key", key=guide["keys"][action])
        else:
            step.update(action="touch", selector="#" + action)
        result.append(step)
    if identity == WIND:
        tail[1]["expect"]["value"] = values["shield_limit"]
    return baseline.trial_scenario([ReplayStep.model_validate(s) for s in [*result, *tail]])


def _weak(identity, row, values):
    field, initial = WEAK_FIELD[identity]
    steps = [dict(action="click", label=f"弱操作 {i} · {DIRECTION[action]}", selector="#" + action, duration_ms=75,
                  expect=dict(area="progress", path=field, value=value))
             for i, (action, value) in enumerate(row["weak"], 1)]
    # At the easiest settings even opening all sluices without a fan can win.
    steps.append(dict(action="inspect", label="核对弱操作结局", duration_ms=0,
                      expect=dict(area="ending", path="phase", value=row["ending"])))
    steps.append(dict(action="click", label="重开并核对初始值", selector="#restart", duration_ms=75,
                      expect=dict(area="restart", path=field, value=values[initial] if initial else 0)))
    return steps


def tuned_scenarios(record, files, scenarios, guide, row, values):
    """Run only when making a new project, never replace a creator's saved regressions."""
    strategy = json.loads(files[STRATEGY_FILE])
    strategy["weak"] = _weak(record.id, row, values)
    strategies = TemplateStrategies.model_validate(strategy)
    files[STRATEGY_FILE] = _json_bytes(strategy)
    if record.id == ICE and values["glide_range"] == 1:
        assets = json.loads(files["game-assets.json"])
        assets["slots"][0]["gameplay_label"] = "向右滑行一格"
        files["game-assets.json"] = _json_bytes(assets)
    result = [_win(base, guide, row, values) for base in scenarios[:2]]
    for base in tuple(result):
        for label, steps in (("弱操作", strategies.weak), ("挂机", strategies.idle)):
            if base.device == "mobile":
                steps = [s.model_copy(update={"action": "touch"}) if s.action == "click" else s for s in steps]
            result.append(ReplayScenario(name=f"{record.name} · {label}", device=base.device,
                                         seed=base.seed, steps=[base.steps[0], *steps]))
    return result
