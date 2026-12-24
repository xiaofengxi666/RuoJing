"""Independent black-box checks. Never import the maker's rule compiler or plans."""
import asyncio
import json
from pathlib import Path

BUTTONS = dict(begin="Enter", again="KeyR", ring="Space", fire="KeyF", snap="KeyP", pick="KeyF", skip="KeyS",
               send="KeyF", charge="KeyC", find="KeyF", wait="KeyW", enter="KeyE", one="Digit1", two="Digit2",
               take="KeyF", undo="KeyZ", double="KeyD", brake="KeyB")
DEVICES = ("desktop", "mobile")


def step(button, phase="playing", *, ms=None, blocked=False, wait=None, **state):
    return dict(button=button, state=dict(phase=phase, **state), ms=ms, wait=wait, blocked=blocked)


def timed(button, field, period, hits, early, first, repeat):
    def act(key, count, ms=None, phase="playing", wait=None):
        return step(key, phase, ms=ms, wait=wait, **{field: count})

    begin, restart = act("begin", 0, 0), act("again", 0)
    end = period * len(hits) + 500
    return {
        "full": [begin] + [act(button, n, t) for n, t in enumerate(hits, 1)]
                + [act(None, len(hits), phase="done", wait=end-hits[-1]), restart],
        "edge": [begin, act(button, 0, early), act(button, 1, first), act(button, 1, repeat),
                 act(None, 1, phase="done", wait=end-repeat), restart],
        "idle": [begin, act(None, 0, phase="done", wait=end), restart],
    }


def stories(first, second, endings):
    routes = {}
    for i, route in enumerate((first, second)):
        for j in (0, 1):
            routes[str(i+1) + str(j+1)] = [
                step("begin", route="", ending=""), step(("one", "two")[i], route=route, ending=""),
                step(("one", "two")[j], "done", route=route, ending=endings[2*i+j]),
                step("again", route="", ending="")]
    return routes


def edit(actions, cards):
    out = []
    for button, turn, score, extra in actions:
        blocked = button.endswith("?")
        out.append(step(button.rstrip("?"), "done" if turn == 4 else "playing",
                        blocked=blocked, turn=turn, score=score, card=cards[turn] if turn < 4 else "", **extra))
    return out


def suite():
    routes = {
        "bell": timed("ring", "chimes", 2000, [980, 3020], 300, 870, 1160),
        "kiln": timed("fire", "layers", 2500, [1180, 3650, 6210], 410, 1030, 1360),
        "star": timed("snap", "stars", 3000, [1710, 4790], 600, 1510, 1940),
        "stage": stories("front", "back", ["improv", "guest", "mend", "swap"]),
        "dive": stories("rope", "port", ["bell", "map", "log", "lens"]),
        "seed": stories("bee", "keeper", ["close", "trail", "share", "hide"]),
    }
    routes["dew"] = {}
    for pattern, result in (("10101", "won"), ("01010", "lost"), ("11111", "won")):
        path = [step("begin", score=0)]
        for n, key in enumerate(pattern, 1):
            path.append(step("pick" if key == "1" else "skip", "done" if n == 5 else "playing",
                             score=pattern[:n].count("1"), **(dict(outcome=result) if n == 5 else {})))
        routes["dew"][pattern] = path + [step("again", score=0)]
    routes["freight"] = {}
    for name, moves in {
        "mixed": [("send", 4, 0), ("charge", 4, 1), ("charge", 4, 2), ("send", 12, 1)],
        "empty": [("send", 4, 0), ("send?", 4, 0), ("charge", 4, 1), ("send", 10, 0), ("charge", 10, 1)],
        "full": [("charge", 0, 2), ("charge", 0, 2), ("send", 6, 1), ("send", 14, 0)],
    }.items():
        path = [step("begin", score=0, power=1)]
        for n, (key, score, power) in enumerate(moves, 1):
            path.append(step(key.rstrip("?"), "done" if n == len(moves) else "playing", score=score,
                             power=power, blocked=key.endswith("?")))
        routes["freight"][name] = path + [step("again", score=0, power=1)]
    rooms = [step("begin", level=1, keys=0, unlocked=False)]
    rooms.extend(step("find", level=1, keys=n, unlocked=False) for n in (1, 2, 3))
    exit_room = [step("wait", level=1, keys=3, unlocked=True), step("enter", "done", level=2),
                 step("again", level=1, keys=0, unlocked=False)]
    routes["vault"] = dict(open=rooms + exit_room, early=rooms[:3] + [
        step("enter", level=1, keys=2, unlocked=False, blocked=True), rooms[-1],
        step("enter", level=1, keys=3, unlocked=False, blocked=True)] + exit_room)
    for case, cards, scores in (("ink", ["春", "山", "入", "画"], [0, 2, 2, 5, 7]),
                                ("tea", ["晨雾", "松坡", "山泉", "日落"], [0, 1, 1, 2, 5]),
                                ("snow", ["杉林", "雪桥", "灯塔", "山顶"], [0, 3, 3, 5, 9])):
        base = [(key, i, score, {}) for i, (key, score) in enumerate(
            zip(["begin", "take", "skip", "take", "take"], scores, strict=True))]
        routes[case] = {"base": edit(base + [("again", 0, 0, {})], cards)}
        if case == "ink":
            actions = base[:3] + [("undo", 1, 2, {}), ("undo?", 1, 2, {}), ("take", 2, 3, {}),
                                  ("undo", 1, 2, {}), *base[2:], ("undo?", 4, 7, {}),
                                  ("again", 0, 0, {}), ("undo?", 0, 0, {})]
        elif case == "tea":
            fresh, active, spent = (dict(armed=a, used=u) for a, u in ((False, False), (True, True), (False, True)))
            actions = [("begin", 0, 0, fresh), ("take", 1, 1, fresh), ("double", 1, 1, active),
                       ("double?", 1, 1, active), ("skip", 2, 1, active), ("take", 3, 3, spent),
                       ("double?", 3, 3, spent), ("take", 4, 6, spent), ("again", 0, 0, fresh)]
        else:
            fresh, spent = dict(braked=False), dict(braked=True)
            actions = [("begin", 0, 0, fresh), ("take", 1, 3, fresh), ("brake", 1, 5, spent),
                       ("brake?", 1, 5, spent), ("skip", 2, 5, spent), ("take", 3, 7, spent),
                       ("take", 4, 11, spent), ("brake?", 4, 11, spent), ("again", 0, 0, fresh)]
        routes[case]["change"] = edit(actions, cards)
    return routes


def scenario(moves, device):
    from ruojing.playtesting import ReplayScenario
    steps = []
    for i, move in enumerate(moves):
        key = move["button"]
        args = dict(duration_ms=move["wait"] or 60, label=str(i) + "-" + (key or "settle"),
                    capture=i in (len(moves)-2, len(moves)-1))
        if not key:
            args.update(action="wait")
        elif device == "mobile":
            args.update(action="touch", selector="#" + key)
            if move["blocked"]:
                args.update(allow_blocked=True, expect=dict(area="feedback", path="phase", operator="unchanged"))
        else:
            args.update(action="key", key=BUTTONS[key])
        if move["ms"] is not None:
            args["at_ms"] = move["ms"]
        steps.append(args)
    return ReplayScenario(name="独立验收", device=device, seed=123, steps=steps)


def check(report, moves, device):
    problems = []
    if not report.get("ok") or report.get("errors") or report.get("blocked_requests") or not report.get("screenshots"):
        problems.append("browser")
    if ("touch" if device == "mobile" else "key") not in report.get("input_actions", []):
        problems.append("input")
    measured = {s["step"]: s for s in report.get("input_timing", [])}
    steps = report.get("steps", [])
    if len(steps) != len(moves):
        problems.append("length")
    for i, (actual, move) in enumerate(zip(steps, moves)):
        obs = actual.get("observation") or {}
        if obs.get("stateError") or obs.get("nonfinite") or (actual.get("blocked_input") and not move["blocked"]):
            problems.append(f"{i}:observation")
        if move["ms"] is not None:
            sample = measured.get(i, {})
            if sample.get("target_ms") != move["ms"] or not 0 <= sample.get("actual_ms", -1)-move["ms"] < 150:
                problems.append(f"{i}:timing")
        state = obs.get("state")
        for field, expected in move["state"].items():
            value = state.get(field) if isinstance(state, dict) else None
            if type(value) is not type(expected) or value != expected:
                problems.append(f"{i}:{field}")
    return dict(ok=not problems, faults=problems[:8])


async def verify(browser, game, out, key, revision):
    from ruojing.playtest_assets import source_revision
    from ruojing.playtesting import run_scenario
    if source_revision(game) != revision:
        raise ValueError("Game changed before replay")
    results = {}
    for name, moves in suite()[key].items():
        for device in DEVICES:
            dest = out / device / name
            dest.mkdir(exist_ok=False, parents=True)
            spec = scenario(moves, device)
            report = await run_scenario(browser, game, dest, spec)
            (dest / "report.json").write_text(json.dumps(report, ensure_ascii=False), encoding="utf8")
            results[name + "/" + device] = check(report, moves, device)
    if source_revision(game) != revision:
        raise ValueError("Game changed during replay")
    return dict(revision=revision, routes=results, ok=all(r["ok"] for r in results.values()))
