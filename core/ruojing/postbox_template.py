"""Local rules and replay scenarios shipped with the Mountain Post template."""
import json

from .example_regression import check
from .playtesting import PlayScenario

POSTBOX_TEMPLATE_ID = "tpl_00000000d311"
POSTBOX_OPTIONS = {"delivery_goal": ("3", "5"), "time_limit": ("45", "60")}
RULES_FILE = "src/rules.json"

KEYS = {"up": ("上", "ArrowUp"), "down": ("下", "ArrowDown"),
        "left": ("左", "ArrowLeft"), "right": ("右", "ArrowRight")}
PRESS_MS = 80
ARRIVAL_MS = 2230


def configure_postbox(files, values):
    rules = json.loads(files[RULES_FILE])
    updated = rules.copy()
    for key, choices in POSTBOX_OPTIONS.items():
        if value := values.get(key):
            if value not in choices:
                raise ValueError("请选择模板提供的送信目标和限时")
            updated[key] = int(value)
    if updated != rules:
        files[RULES_FILE] = (json.dumps(updated, indent=2) + "\n").encode("utf-8")
        suite_path = "playtests/rj-env.json"
        if suite_path in files:
            suite = json.loads(files[suite_path])
            routes = {route["name"]: route for route in suite["routes"]}
            routes["reference"]["expect"]["score"] = updated["delivery_goal"]
            routes["idle"]["repetitions"] = [round(updated["time_limit"] / suite["step_seconds"])]
            routes["idle"]["expect"]["time"] = updated["time_limit"]
            files[suite_path] = (json.dumps(suite, indent=2) + "\n").encode("utf-8")
    return updated


def postbox_scenarios(files, rules):
    route = json.loads(files["playtests/route.json"])
    goal = rules["delivery_goal"]
    limit = rules["time_limit"]
    scenarios = []
    for device, press in (("desktop", "click"), ("mobile", "touch")):
        mobile = device == "mobile"
        steps = [
            check("开始送信", "start", "phase", value="playing", capture=True,
                  action=press, selector="#start", duration_ms=80),
            check("本局送信目标", "start", "goal", value=goal),
            check("本局限时", "start", "timeLimit", value=limit),
        ]
        for number, leg in enumerate(route[:goal], start=1):
            for move in leg["moves"]:
                direction = move["direction"]
                label, key = KEYS[direction]
                action = ({"action": "key", "key": key} if device == "desktop"
                          else {"action": press, "selector": "#move-" + direction})
                step = dict(label="向" + label + "选路", duration_ms=PRESS_MS, **action)
                if number == 1:
                    step = check("离开邮局", "controls", "moving", value=True, **action, duration_ms=PRESS_MS)
                steps.append(step)
                if move.get("boost"):
                    steps.append(dict(action="wait", label="驶向泥地冲刺区", duration_ms=475))
                    boost = {"action": "touch", "selector": "#boost"} if mobile else {"action": "key", "key": "Space"}
                    steps.append(check("踩准泥地冲刺时机", "progress", "cleanShortcuts", value=1,
                                       capture=True, **boost, duration_ms=PRESS_MS))
                steps.append(check("抵达" + move["to"], "progress", "node", value=move["to"],
                                   action="wait", duration_ms=ARRIVAL_MS))
            steps.append(check("送达" + leg["name"], "progress", "delivered", value=number, duration_ms=0))
            if number == 3 and goal == 5:
                steps.append(check("送达三封后继续本局", "progress", "phase", value="playing", capture=True))
        steps.extend([
            check("达到目标后进入结算", "ending", "phase", value="won", capture=True),
            check("结算获得三星", "ending", "stars", value=3, duration_ms=0),
            check("重开后投递数归零", "restart", "delivered", value=0, capture=True,
                  action=press, selector="#restart", duration_ms=PRESS_MS),
            check("重开后冲刺充满", "restart", "charge", value=2, duration_ms=0),
            check("重开后回到邮局", "restart", "node", value="office", duration_ms=0),
            check("重开后计时恢复", "restart", "secondsLeft", value=limit, duration_ms=0),
            check("重开后可以继续送信", "restart", "phase", value="playing", duration_ms=0),
        ])
        scenarios.append(PlayScenario(name="山间邮差 · 投递与重开", device=device, seed=rules["seed"], steps=steps))
    return scenarios
