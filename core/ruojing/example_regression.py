"""Browser scenarios shipped with the copied Neon Breakout example."""

from .playtesting import PlayScenario


def check(label, area, path, *, operator="equals", value=None, **step):
    return {"action": "inspect", "label": label, **step,
            "expect": {"area": area, "path": path, "operator": operator, "value": value}}


def neon_breakout_scenario(device):
    mobile = device == "mobile"
    press = "touch" if mobile else "click"
    start = {"action": press, "selector": "#start", "duration_ms": 180}
    if mobile:
        control = {"action": "touch", "x": 355, "y": 640, "duration_ms": 220}
        # 窄屏反弹可能让挡板接到球。多留两次发球机会，落点避开结算界面的重开按钮。
        serves = [
            {"action": "touch", "label": f"发球并把挡板移到{side}", "x": x, "y": 640, "duration_ms": 220}
            for side, x in (("左边", 46), ("右边", 355), ("左边", 46), ("右边", 355))
        ]
        launch = []
    else:
        control = {"action": "key", "key": "ArrowLeft", "duration_ms": 140}
        launch = [{"action": "key", "label": "发球并将挡板移到右边", "key": "Space", "hold": ["ArrowRight"], "duration_ms": 1420}]
        serves = [
            {"action": "key", "label": "从右边发球并把挡板移到左边", "key": "Space", "hold": ["ArrowLeft"], "duration_ms": 2450},
            {"action": "key", "label": "从左边发球并把挡板移到右边", "key": "Space", "hold": ["ArrowRight"], "duration_ms": 2450},
        ]
    waits = []
    for direction in serves:
        waits.extend([direction, {"action": "wait", "label": "等待本次球落地", "duration_ms": 5000},
                      {"action": "wait", "label": "继续等待落地结算", "duration_ms": 2100}])
    steps = [
        check("开始游戏", "start", "phase", value="playing", capture=True, **start),
        check("控制挡板", "controls", "paddle.x", operator="changed", **control),
        *launch,
        check("击中砖块并得分", "progress", "score", operator="greater_than", value=0, capture=True,
              action="wait", duration_ms=2650 if mobile else 2000),
        {"action": "wait", "label": "等第一颗球落地", "duration_ms": 5000},
        *waits,
        check("生命耗尽后进入结算", "ending", "phase", value="lost", capture=True),
        check("重开后分数归零", "restart", "score", value=0, capture=True, **start),
    ]
    return PlayScenario(name="霓虹打砖块 · 一局与重开", device=device, seed=123, steps=steps).model_dump()


def example_scenarios(project):
    if project.get("example_id") == "neon-breakout" and project["engine"] == "web":
        return [{"id": "neon-breakout-" + device, "revision": revision, "source": "example",
                 "scenario": neon_breakout_scenario(device)} for device, revision in (("desktop", 1), ("mobile", 2))]
    return []
