"""Recheck the same walk and contrasting pushes after each puzzle repair."""
import json

from ..llm import ToolCall
from ..playtesting import PlayScenario
from ..starter_push import PUSH_KEY, PushCheck, replay_targets
from ..tools.playtest import PLAYTEST_PAGE_LIMIT, used_playtest_pages
from .route_verification import _feedback
from .strategy_search import _entries, _matching, _play, _verified


REVERSE = {"ArrowUp": "ArrowDown", "ArrowDown": "ArrowUp", "ArrowRight": "ArrowLeft", "ArrowLeft": "ArrowRight"}
COUNTERS = ("steps", "position", "energy", "pushes", "parked")


def _state(step):
    state = (step.get("observation") or {}).get("state")
    if (isinstance(state, dict) and all(type(state.get(key)) is int for key in COUNTERS)
            and state.get("phase") in {"playing", "lost"} and not step.get("blocked_input")):
        counters = {key: state[key] for key in (*COUNTERS, "phase")}
        if type(state.get("charge")) is int:
            counters["charge"] = state["charge"]
        return counters


def _clean(report):
    return (report and not any(report.get(key) for key in ("errors", "blocked_inputs", "blocked_requests", "nonfinite_state"))
            and report.get("device") == "desktop" and report.get("entry", "index.html") == "index.html")


def _inputs(report):
    if not _clean(report) or report.get("evidence_scope"):
        return
    scenario = report.get("scenario") or {}
    if scenario.get("visual_setup") or scenario.get("standalone"):
        return
    started = False
    for step in report.get("steps", ()):
        action = step.get("action") or {}
        if action.get("hold") or step.get("blocked_input"):
            return
        if action.get("action") in ("inspect", "wait"):
            continue
        if not started and action.get("action") == "click" and action.get("selector") == "#start":
            key = "#start"
            started = True
        elif started and action.get("action") == "key" and action.get("key") in REVERSE:
            key = action["key"]
        else:
            return
        if not (state := _state(step)):
            return
        yield dict(key=key, state=state)


def _witness(report, squares, spent=None):
    if isinstance(spent, str):
        spent = {spent: 0}
    inputs = []
    path = ""
    for item in _inputs(report):
        state = item["state"]
        if state["phase"] != "playing" or state["energy"] <= 0:
            break
        if inputs:
            path += item["key"].removeprefix("Arrow")[0]
            previous = inputs[-1]["state"]
            stride = state["position"] - previous["position"]
            tandem = "charge" in previous and state.get("charge") == previous["charge"] - 1
            destination = state["position"] + stride * (2 if tandem else 1)
            trapped = destination in squares or (spent and path in spent and state.get("charge") == spent[path])
            if state["pushes"] == previous["pushes"] + 1 and trapped:
                state["phase"] = "lost"
                return dict(seed=report["scenario"].get("seed"), inputs=[*inputs, item])
        inputs.append(item)


def _remember_replay(ctx, trial, revision):
    if not trial.get("require_replay") or trial.get("replay"):
        return
    if revision == trial["original"] and "replay_squares" not in trial:
        squares, spent = replay_targets(ctx.services.storage.game_dir(ctx.project_id), trial["puzzle"])
        trial.update(replay_squares=sorted(squares), spent_path=spent)
    squares, spent = trial.get("replay_squares"), trial.get("spent_path", "")
    if not squares and not spent:
        return
    examined = trial.setdefault("examined", [])
    for entry in _entries(ctx, trial["original"]):
        if entry["id"] in examined or entry["id"] not in ctx.state["playtests"] or entry["device"] != "desktop":
            continue
        if report := _verified(ctx, entry):
            examined.append(entry["id"])
            if witness := _witness(report, squares, spent):
                trial["replay"] = witness
                return


def replay_issue(ctx, revision, witness):
    expected = witness["inputs"]
    for entry in _entries(ctx, revision):
        if entry["id"] not in ctx.state["playtests"] or not entry.get("ok"):
            continue
        report = _verified(ctx, entry)
        if (report and report["scenario"].get("seed") == witness["seed"]
                and list(_inputs(report))[:len(expected)] == expected):
            return ""
    sequence = "、".join(item["key"] for item in expected[1:])
    return f"缺少当前版本原死局的桌面复走：从 #start 按 {sequence}，核对原来的移动、推箱、体力和最后一步 lost。"


def photographed_outcomes(report, witness):
    if (not report.get("ok") or report.get("evidence_scope")
            or (report.get("scenario") or {}).get("seed") != witness["seed"]):
        return False
    steps = report.get("steps", [])
    frames = [frame.get("step_index") for frame in report.get("screenshots", []) if not frame.get("sequence")]
    expected = [item["state"] for item in witness["inputs"]]
    won = lost = False
    for index in frames:
        if type(index) is not int or not 0 <= index < len(steps):
            continue
        phase = ((steps[index].get("observation") or {}).get("state") or {}).get("phase")
        if phase == "won":
            won = True
        if phase == "lost" and index + 1 >= len(expected):
            segment = steps[index + 1 - len(expected):index + 1]
            actions = [step["action"] for step in segment]
            press = "touch" if report["device"] == "mobile" else "click"
            if (actions[0].get("action") == press and actions[0].get("selector") in {"#start", "#restart"}
                    and [_state(step) for step in segment] == expected
                    and all(not action.get("hold") and all(action.get(key) == value for key, value in move.items())
                            for action, move in zip(actions[1:], _loss_moves(report["device"], witness), strict=True))):
                lost = True
    return won and lost


def _loss_moves(device, witness):
    for item in witness["inputs"][1:]:
        key = item["key"]
        if device == "mobile":
            yield dict(action="touch", selector="#" + key.removeprefix("Arrow").lower())
        else:
            yield dict(action="key", key=key)


def outcome_route(report, witness):
    """Replay an observed win, restart and perform the witnessed losing push on the same device."""
    scenario = report["scenario"]
    if (not report.get("ok") or report.get("evidence_scope") or scenario.get("standalone")
            or scenario.get("visual_setup") or scenario.get("seed") != witness["seed"]):
        return None
    observed = report["steps"]
    states = [(step.get("observation") or {}).get("state") or {} for step in observed]
    won = next((index for index, state in enumerate(states) if state.get("phase") == "won"), None)
    if not won or won + 1 >= len(observed):
        return None
    mobile = report["device"] == "mobile"
    press = "touch" if mobile else "click"
    restart = observed[won + 1]
    original = witness["inputs"]
    if (restart["action"].get("action") != press or restart["action"].get("selector") != "#restart"
            or _state(restart) != original[0]["state"] or _state(observed[0]) != original[0]["state"]):
        return None
    core = next((index for index in range(1, won + 1) if observed[index]["action"].get("purpose") == "core"
                 and observed[index]["action"].get("action") in {"key", "click", "touch"}
                 and type(states[index - 1].get("pushes")) is int
                 and states[index].get("pushes") == states[index - 1]["pushes"] + 1), None)
    if core is None:
        return None
    captures = {0, core - 1, core, won, won + 1}
    steps = [dict(action, capture=index in captures, burst=False, framing=[])
             for index, action in enumerate(scenario["steps"][:won + 2])]
    steps[won]["expect"] = dict(area="ending", value="won")
    steps[-1]["expect"] = dict(area="restart", value="playing")
    for index, move in enumerate(_loss_moves(report["device"], witness), 1):
        steps.append(dict(**move, label=f"原路线复走 {index}", duration_ms=100, capture=index >= len(original) - 2,
                          expect=dict(area="ending", value="lost") if index == len(original) - 1 else None))
    try:
        return PlayScenario(name="推箱胜负反馈对照", device=report["device"], seed=witness["seed"],
                            width=scenario.get("width"), height=scenario.get("height"), steps=steps)
    except ValueError:
        return None


async def review_outcomes(agent, revision, options, witness):
    ctx = agent.ctx
    if combined := next((row for row in options if photographed_outcomes(row, witness)), None):
        return combined
    if ("play_game" not in agent._call_scope() or used_playtest_pages(ctx.state) >= PLAYTEST_PAGE_LIMIT
            or agent.max_task_seconds - agent._elapsed() < 60):
        return None
    for report in options:
        if not (route := outcome_route(report, witness)):
            continue
        key = f"delivery-outcomes:{revision}:{route.device}"
        attempts = agent.execution.setdefault("delivery_outcome_attempts", [])
        if key in attempts:
            return None
        ok, output = await agent._call(ToolCall(key, "play_game", route.model_dump_json(exclude_defaults=True)), key)
        attempts.append(key)
        agent.result.artifacts.extend(item for item in output.artifacts if item not in agent.result.artifacts)
        agent._checkpoint()
        if (not ok or agent._has_steering(interrupt_only=False)
                or ctx.services.storage.game_revision(ctx.project_id) != revision):
            return None
        paired = _matching(ctx, revision, route)
        if paired and photographed_outcomes(paired, witness):
            return paired
        return None


def walk_route(report):
    inputs = _inputs(report)
    start, move = next(inputs, None), next(inputs, None)
    if not start or not move:
        return None
    key = move["key"]
    before, after = start["state"], move["state"]
    if (before["phase"] != "playing" or after["phase"] != "playing"
            or before["steps"] != 0 or after["steps"] != 1 or before["position"] == after["position"]
            or before["pushes"] or after["pushes"] or before["parked"] != after["parked"]):
        return None
    cost = before["energy"] - after["energy"]
    if cost <= 0 or not 3 <= (count := (before["energy"] + cost - 1) // cost) <= 39:
        return None
    steps = [dict(action="click", selector="#start", label="开始", duration_ms=60, capture=True)]
    steps.extend(dict(action="key", key=key if index % 2 else REVERSE[key], label=f"往返 {index}",
                      duration_ms=40, capture=index in {1, count - 1, count}) for index in range(1, count + 1))
    return PlayScenario(name="空走消耗对照", seed=(report.get("scenario") or {}).get("seed"), steps=steps)


def walk_result(report, route):
    if (not _clean(report) or not report.get("ok") or report.get("evidence_scope") != "choice_preview"
            or len(report.get("steps", ())) != len(route.steps)):
        return None
    positions = []
    for index, (step, instruction) in enumerate(zip(report["steps"], route.steps, strict=True)):
        action = step.get("action") or {}
        state = _state(step)
        if (not state or action.get("action") != instruction.action or action.get("hold")
                or (action.get("key") != instruction.key if index else action.get("selector") != "#start")
                or state["pushes"] or state["steps"] != index):
            return None
        if index == 0:
            initial = state
        if index == 1:
            cost = initial["energy"] - state["energy"]
            if cost <= 0 or state["position"] == initial["position"]:
                return None
        if index < 2:
            positions.append(state["position"])
        if (state["position"] != positions[index % 2] or state["parked"] != initial["parked"]
                or state.get("charge") != initial.get("charge")
                or index and state["energy"] != max(0, initial["energy"] - index * cost)):
            return None
        if state["phase"] == "lost":
            if index < 1 or not state["energy"] and index != len(route.steps) - 1:
                return None
            return dict(initial=initial, positions=positions, cost=cost, step=index, energy=state["energy"])


async def _push_report(agent, revision, puzzle):
    if "check_game_rules" in agent._call_scope():
        key = PUSH_KEY + revision
        args = PushCheck(revision=revision, puzzle=puzzle)
        ok, output = await agent._call(ToolCall(key, "check_game_rules", args.model_dump_json()), key)
        if ok:
            try:
                report = json.loads(output.text)
            except (ValueError, RecursionError):
                report = None
            if (isinstance(report, dict) and report.get("revision") == revision and report.get("puzzle") == puzzle
                    and report.get("status") in ("passed", "failed", "unsupported")):
                return report
    return dict(revision=revision, status="unverified")


def _push_issue(report):
    if report["status"] == "passed":
        return ""
    if report["status"] != "failed":
        return "推箱规则未能复验，不能确认当前版本保留了地图、调参和原有接口。"
    issue = report["failures"][0]
    paths = report["paths"]
    switch = "关" if issue["case"].endswith("disabled") else "开"
    if report.get("kind") == "train":
        prefix = "last_" if issue["case"].startswith("last_") else ""
        pair = {key: paths[prefix + key] for key in ("spent", "fresh", "rescue", "escape")}
        return (f"连推回归（原图内存复走，死局判定{switch}）：方向 U/R/D/L，{paths[issue['case']]} 的 "
                f"{issue['field']} 应为 {issue['expected']}，实测 {issue['actual']}。"
                f"{pair['spent']} 与 {pair['fresh']} 的人、箱位置相同，前者连推次数不足已无解，后者仍可经 "
                f"{pair['rescue']} 通关；前者最后一步之前可改走 {pair['escape']}。检查推演与实际行动规则是否一致。")
    removed, added = report["dock"]
    return (f"双箱回归（仅内存模拟，未改工程）：货位从格 {removed} 移至 {added}（从 0 计），死局判定{switch}。"
            f"方向 U/R/D/L，{paths[issue['case']]} 的 {issue['field']} 应为 {issue['expected']}，实测 {issue['actual']}。"
            f"{paths['joint']} 让两箱贴同一面墙却只有一个货位；{paths['recover']} 可通关。"
            "检查工人能站到哪里、所有箱子能否同时入位，保留调参开关。")


def _walk_issue(row, route, result, original):
    if not result or not original or any(original[key] != result[key] for key in ("initial", "positions", "cost")):
        return "空走回归无法核对初态、位置、体力消耗及结算，请检查实际行为与观测接口。"
    row.update(step=result["step"], energy=result["energy"])
    if result == original:
        row["status"] = "preserved"
        return ""
    row["status"] = "early_loss"
    return (f"空走回归：从开始交替按 {route.steps[1].key}、{route.steps[2].key}，没有推箱。"
            f"旧版第 {original['step']} 步体力耗尽才失败；新版第 {result['step']} 步还有 {result['energy']} 点就判负。"
            "保留原消耗结算，区分布局无解与资源耗尽。")


async def check_walk(agent):
    ctx = agent.ctx
    trial = agent.execution["starter_walk"]
    if (not ctx.state.get("playtests") or ctx.verification_revision is not None
            or agent._has_steering(interrupt_only=False)):
        return
    revision = ctx.services.storage.game_revision(ctx.project_id)
    _remember_replay(ctx, trial, revision)
    if revision == trial.get("checked"):
        return
    baseline = "route" not in trial
    if baseline:
        if revision != trial["original"] or trial.get("done"):
            return
        for entry in _entries(ctx, revision):
            if entry["id"] in ctx.state["playtests"] and (route := walk_route(_verified(ctx, entry))):
                break
        else:
            return
    else:
        route = PlayScenario.model_validate(trial["route"])
    if (used_playtest_pages(ctx.state) >= PLAYTEST_PAGE_LIMIT - 4 or agent.max_task_seconds - agent._elapsed() < 60
            or "play_game" not in agent._call_scope()):
        if not baseline:
            trial.update(blocked=True, failure="当前版本缺少解谜复验所需的时间、试玩页或工具权限，不能交付。")
        return
    report = await _play(agent, revision, route)
    if agent._has_steering(interrupt_only=False) or ctx.services.storage.game_revision(ctx.project_id) != revision:
        return
    push = None
    if trial.get("puzzle"):
        push = await _push_report(agent, revision, trial["puzzle"])
        if agent._has_steering(interrupt_only=False) or ctx.services.storage.game_revision(ctx.project_id) != revision:
            return
        if baseline:
            agent.result.diagnostics["starter_push_baseline"] = push
        else:
            agent.result.diagnostics.setdefault("starter_push", []).append(push)
    trial["checked"] = revision
    trial.pop("blocked", None)
    evidence = agent.result.diagnostics.setdefault("starter_walk", [])
    row = dict(revision=revision, status="unverified", id=report.get("id") if report else None,
               after_step=agent.execution["step"] - 1)
    evidence.append(row)
    result = walk_result(report, route)
    if baseline:
        if not result or result["energy"] != 0:
            trial["done"] = True
            return
        trial["route"] = route.model_dump(exclude_defaults=True)
        row.update(status="baseline", step=result["step"], energy=0)
        return
    original = walk_result(_matching(ctx, trial["original"], route), route)
    issues = [_walk_issue(row, route, result, original)]
    if push:
        issues.append(_push_issue(push))
        prior = agent.result.diagnostics.get("starter_push_baseline", {})
        if (prior.get("status") in {"passed", "failed"} and push.get("status") == "failed"
                and prior.get("paths") == push.get("paths")):
            failed_before = {item["case"] for item in prior["failures"]}
            introduced = [push["paths"][item["case"]] for item in push["failures"] if item["case"] not in failed_before]
            if introduced:
                issues.append("开工版通过、本版新失败的路线：" + "、".join(introduced) + "。")
    if revision == trial["original"]:
        issues.append("已回到开工版本，原问题尚未修复。")
    if any(issues):
        detail = (f"第 {len(evidence) - 1} 次解谜复验未通过（非 QA）。" + "".join(issues)
                  + "先用 edit_file 只修 src/main.js 的通用逻辑，不能按位置或路线写特例。"
                  "新版本会重查全部对照；通过后复走原问题并完成双端验收。")
        trial.update(failure=detail, repair=True)
        agent._release_web_wrap_up()
        agent.execution.setdefault("web_wrap_up_ignored_revisions", []).append(revision)
        _feedback(agent, detail)
    elif trial.pop("failure", None):
        _feedback(agent, "当前版本的解谜回归已通过（非 QA）。请在本版做工程校验、运行检查，复走原问题并验收双端通关重开。")
    agent._checkpoint()
