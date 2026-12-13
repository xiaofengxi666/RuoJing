"""Build blinded, offline puzzle pairs and verify their real browser traces."""
import hashlib
import json
import secrets
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field

from . import benchmark_snapshot as snapshot
from .design_lab import AXES, Data, digest, load_generation
from .design_levels import FULL, evolve_levels, flip, neighbors, puzzle, screen_game
from .player_strategies import hint_steps
from .playtest_assets import read_json
from .playtesting import PlayScenario, run_scenario
from .storage import _write_json

ORDERS = ("A", "B")
DEVICES = ("desktop", "mobile")
TEMPLATE = "core/benchmarks/design-lab.html"
PROBE = "0" * 32
VARIATIONS = {"links": 1, "shape": 2, "story": 3, "feedback": 4}
DIMENSIONS = ("clarity", "feel", "art", "again")
MIN_EXPOSED = 3
Choice = Literal["A", "B", "tie"]
Move = Annotated[int, Field(ge=0, le=9)]
Trace = Annotated[list[Move], Field(max_length=80)]
Play = Annotated[list[Trace], Field(min_length=1, max_length=3)]


class Answers(Data):
    clarity: Choice
    feel: Choice
    art: Choice
    again: Choice


class Ballot(Data):
    study: str = Field(pattern=r"^[a-f0-9]{64}$")
    ticket: str = Field(pattern=r"^[a-f0-9]{32}$")
    traces: list[Play] = Field(min_length=2, max_length=2)
    answers: Answers


def paired_games(game, axis, order):
    if axis != "finale":
        return game, game
    if order not in ORDERS:
        raise ValueError("缺少末关对照顺序")
    variant, _ = evolve_levels(game)
    if variant.levels[:2] != game.levels[:2] or variant.levels[2] == game.levels[2]:
        raise ValueError("末关对照必须且只能改变第三关")
    return (variant, game) if order == "A" else (game, variant)


def performance(game, traces, axis=None, order=None):
    pair = paired_games(game, axis, order)
    results = []
    for slot, play in enumerate(traces):
        if not play[0]:
            raise ValueError("每篇至少需要一次操作")
        cleared = 0
        for level, moves in enumerate(play):
            initial, _ = puzzle(pair[slot], slot, level)
            bits = initial
            for index, cell in enumerate(moves):
                if bits == FULL or (not cell and (not index or not moves[index - 1])):
                    raise ValueError("答卷包含不可能的操作")
                bits = flip(game.rule, bits, cell) if cell else initial
            if bits == FULL:
                cleared += 1
            can_advance = bits == FULL and level < 2
            if can_advance != (level + 1 < len(play)):
                raise ValueError("关卡进度与操作不符")
        results.append(dict(first=play[0][0] == puzzle(game, slot, 0)[1][0], cleared=cleared,
                            moves=sum(bool(cell) for moves in play for cell in moves)))
        if axis == "finale":
            results[-1]["final_played"] = len(play) == 3 and bool(play[2])
    return results


def render(template, game, axis, study, ticket, order):
    pair = paired_games(game, axis, order)
    data = dict(study=study, ticket=ticket, title=game.title, sky=game.sky, emblem=game.emblem, rule=game.rule,
                chapters=[level.model_dump(exclude={"presses"}) for level in game.levels],
                links=[neighbors(game.rule, cell) for cell in range(1, 10)],
                boards=[[puzzle(item, slot, level)[0] for level in range(3)] for slot, item in enumerate(pair)],
                styles=[0, 0] if axis == "finale" else [VARIATIONS[axis] if label == order else 0 for label in ORDERS])
    if template.count("__STUDY_DATA__") != 1:
        raise ValueError("试玩模板无效")
    return template.replace("__STUDY_DATA__", json.dumps(data, ensure_ascii=False).replace("<", "\\u003c")).encode()


def route(game, device, axis=None, order=None):
    steps, traces = [], []

    def press(target, field, expected, *, area="progress", capture=False):
        steps.append(dict(action="touch" if device == "mobile" else "click", selector="#" + target,
                          label=f"{len(steps) + 1}-{target}", duration_ms=180, capture=capture,
                          expect=dict(area=area, path=field, value=expected)))

    press("start", "phase", "playing", area="start", capture=axis != "feedback")
    for slot, item in enumerate(paired_games(game, axis, order)):
        play = []
        for level in range(3):
            bits, solution = puzzle(item, slot, level)
            moves = []
            if not level:
                press("cell5", "bits", flip(game.rule, bits, 5), area="controls", capture=slot == 0 and axis == "feedback")
                press("reset", "bits", bits, area="restart")
                moves.extend((5, 0))
            for cell in solution:
                bits = flip(game.rule, bits, cell)
                press(f"cell{cell}", "bits", bits, area="controls", capture=level == 2 and bits == FULL)
                moves.append(cell)
            play.append(moves)
            if level < 2:
                press("next", "level", level + 1, capture=level == 1)
            else:
                press("next", "phase", "rating" if slot else "playing", area="ending", capture=not slot)
        traces.append(play)
    for index, dimension in enumerate(DIMENSIONS, 1):
        press(f"{dimension}-tie", "answered", index)
    press("seal", "phase", "done", area="ending")
    return PlayScenario(name="双篇实机回放", device=device, seed=123, standalone=True, steps=steps), traces


def audit(folder, report, game, device, study, axis=None, order=None):
    scenario, traces = route(game, device, axis, order)
    if (report.get("ok") is not True or report.get("device") != device or report.get("errors")
            or report.get("blocked_inputs") or report.get("blocked_requests")
            or report["scenario"] != scenario.model_dump() or len(report["steps"]) != len(scenario.steps)
            or len(report["checks"]) != len(scenario.steps)):
        raise ValueError("双篇试玩未通过或路线不符")
    states = []
    for index, step in enumerate(scenario.steps):
        row, check = report["steps"][index], report["checks"][index]
        observation = row["observation"]
        state = observation["state"]
        if (row["action"] != step.model_dump() or check["step"] != index or check["passed"] is not True
                or state[step.expect.path] != step.expect.value or observation["overflow"] or observation["ui_overlaps"]
                or observation["stateError"] or row.get("blocked_input")):
            raise ValueError(f"双篇试玩第 {index + 1} 步发生退化")
        states.append(state)
    expected = dict(study=study, ticket=PROBE, traces=traces, answers=dict.fromkeys(DIMENSIONS, "tie"))
    reply = Ballot.model_validate_json(states[-1]["reply"])
    if reply.model_dump() != expected or any(row["cleared"] != 3 for row in performance(game, reply.traces, axis, order)):
        raise ValueError("实测答卷与操作不符")
    frames = {}
    for index, shot in enumerate(report["screenshots"]):
        if shot["file"] != f"frame-{index:02}.png" or (shot["step_index"] >= 0 and shot["state"] != states[shot["step_index"]]):
            raise ValueError("截图与试玩步骤不符")
        frames[str(shot["step_index"])] = snapshot.file_hash(folder / shot["file"])
    if set(frames) != {"-1", *(str(index) for index, step in enumerate(scenario.steps) if step.capture), str(len(states) - 1)}:
        raise ValueError("缺少实测画面")
    result = dict(trace=digest(states), frames=frames, checks=len(states), report=digest(report))
    if axis == "finale":
        openings = [(index, states[index]) for index, step in enumerate(scenario.steps)
                    if step.selector in ("#start", "#next") and step.expect.value != "rating"]
        boards = [(slot, level, puzzle(item, slot, level)[0])
                  for slot, item in enumerate(paired_games(game, axis, order)) for level in range(3)]
        for (_, state), target in zip(openings, boards, strict=True):
            actual = (state.get("slot"), state.get("level"), state.get("bits"))
            if state.get("phase") != "playing" or any(type(value) is not int for value in actual) or actual != target:
                raise ValueError("双篇实测开局与分配的布局不一致")
        result["final_steps"] = [str(index) for index, state in openings if state["level"] == 2]
    return result


def comparison_step(run, axis):
    if axis == "finale":
        return run["final_steps"][0]
    return "1" if axis == "feedback" else "0"


def verify_pairs(runs, axis=None):
    for device in DEVICES:
        first, second = [runs[f"{device}-{order}"] for order in ORDERS]
        key = comparison_step(first, axis)
        if axis == "finale":
            if (first["trace"] == second["trace"] or first["final_steps"] != second["final_steps"]
                    or first["frames"]["0"] != second["frames"]["0"]
                    or any(first["frames"][step] == second["frames"][step] for step in first["final_steps"])):
                raise ValueError("末关对照的首关不同或末关未改变")
            if any(runs[f"desktop-{order}"]["trace"] != runs[f"mobile-{order}"]["trace"] for order in ORDERS):
                raise ValueError("末关对照双端轨迹不一致")
        elif first["trace"] != second["trace"] or first["frames"][key] == second["frames"][key]:
            raise ValueError("两种顺序改变了玩法轨迹或首局画面没有改变")
        if first.get("practice", {}).get("screen") != second.get("practice", {}).get("screen"):
            raise ValueError("两种顺序的首屏教学不一致")


def audit_practice(folder, report, game, device):
    if (report.get("ok") is not True or report.get("device") != device or report.get("errors")
            or report.get("blocked_requests") or report.get("blocked_inputs") or len(report["steps"]) != 1
            or len(report["screenshots"]) != 2):
        raise ValueError("仅凭首屏提示未能完成一次练习")
    screen = report["first_screen"]
    cues = hint_steps(screen, device)
    direction = "上下左右" if game.rule == "cross" else "斜角"
    text = "".join(screen["lines"])
    if (len(cues) != 1 or report["steps"][0]["action"] != cues[0].model_dump()
            or not all(term in text for term in ("同时亮起", direction, "暗的亮起，亮的熄灭"))):
        raise ValueError("首屏缺少可见的目标、联动规则或可执行的提示")
    frames = []
    observations = (report["initial"], report["steps"][0]["observation"])
    for index, (observation, expected) in enumerate(zip(observations, (flip(game.rule, FULL, 5), FULL))):
        state = observation["state"]
        if (observation["overflow"] or observation["ui_overlaps"] or observation["stateError"]
                or state["phase"] != "intro" or state["bits"] != 0 or state["practice"] != expected):
            raise ValueError("练习未按真实规则点亮九格，或影响正式棋盘")
        filename = f"frame-{index:02}.png"
        shot = report["screenshots"][index]
        if shot["file"] != filename or shot["step_index"] != index - 1 or shot["state"] != state:
            raise ValueError("练习画面与操作不符")
        frames.append(snapshot.file_hash(folder / filename))
    if frames[0] == frames[1]:
        raise ValueError("练习操作后画面没有变化")
    return dict(report=digest(report), screen=digest(screen), frames=frames)


def invitations(count):
    if not 6 <= count <= 100 or count % 2:
        raise ValueError("每款需要偶数份邀请，范围为 6–100")
    orders = list(ORDERS) * (count // 2)
    secrets.SystemRandom().shuffle(orders)
    return {secrets.token_hex(16): order for order in orders}


def protocol(axis, version=2):
    if type(version) is not int or version not in (1, 2, 3) or (version == 3) != (axis == "finale"):
        raise ValueError("未知的盲评版本")
    practice = dict(practice="optional-shared-first-screen-unscored") if version >= 2 else {}
    if version == 3:
        practice.update(layout="shared-first-two-original-vs-screened-final", preference_votes="exposed-only")
    return dict(version=version, scope="linked-grid-3x3", change=AXES[axis][0], primary=AXES[axis][1], **practice,
                min_exposed_per_order=MIN_EXPOSED, exposure="played-final-in-both" if version == 3 else "cleared-first-level-in-both",
                majority="strict-in-each-order-ties-included", first_move="first-version-only",
                require_first_gain=axis == "links", guardrails=[*DIMENSIONS, "first_correct", "cleared", "finished"],
                replications=["cross", "diagonal"], second_board="rotate-180")


def study_id(receipt, template, index, tickets, version=2, *, evolution=None):
    inputs = [protocol(receipt["axis"], version), receipt, digest(template), index, tickets]
    if evolution is not None:
        inputs.append(evolution)
    return digest(inputs)


def _commission(generation, feedback, compare_levels=False):
    source, games = load_generation(generation)
    receipt = source
    if type(feedback) is not bool or type(compare_levels) is not bool or feedback and compare_levels:
        raise ValueError("反馈实验标记无效")
    if compare_levels:
        receipt = dict(source, axis="finale", source_axis=source["axis"])
        for game in games:
            game.hypothesis = "末关需要尝试点亮格，玩家可能更愿意继续挑战。"
            game.risk = "玩家可能在最后一关反复点暗格而放弃。"
    elif feedback:
        receipt = dict(source, axis="feedback", source_axis=source["axis"])
        for game in games:
            game.hypothesis = "保留本次翻转的描边，玩家更容易看清操作后果。"
            game.risk = "上一步的描边可能被误认成下一步提示。"
    return source, receipt, games


async def prepare(generation, output, browser, count, *, evolve=False, feedback=False, compare_levels=False):
    if evolve and compare_levels:
        raise ValueError("末关对照与双篇共用优选布局不能同时启用")
    source, receipt, games = _commission(generation, feedback, compare_levels)
    version = 3 if compare_levels else 2
    snapshot.prepare_output(output)
    template = (snapshot.ROOT / TEMPLATE).read_text("utf-8")
    _write_json(output / "generation.json", source)
    studies = []
    for index, game in enumerate(games):
        evolution = None
        if evolve or compare_levels:
            game, evolution = screen_game(game, receipt["axis"])
            games[index] = game
        tickets = invitations(count)
        study = study_id(receipt, template, index, tickets, version, evolution=evolution)
        folder = output / f"game-{index + 1}"
        runs = {}
        for order in ORDERS:
            page = folder / order / "index.html"
            page.parent.mkdir(parents=True)
            page.write_bytes(render(template, game, receipt["axis"], study, PROBE, order))
            for device in DEVICES:
                name = f"{device}-{order}"
                target = folder / name
                rehearsal = folder / f"practice-{name}"
                opening = PlayScenario(name="只读首屏练习", device=device, standalone=True, seed=123,
                                       steps=[dict(action="inspect", label="观察首屏")])
                observed = await run_scenario(str(browser), page.parent, rehearsal, opening, first_screen_only=True)
                _write_json(rehearsal / "report.json", observed)
                practice = audit_practice(rehearsal, observed, game, device)
                scenario, _ = route(game, device, receipt["axis"], order)
                report = await run_scenario(str(browser), page.parent, target, scenario)
                report["scenario"] = scenario.model_dump()
                _write_json(target / "report.json", report)
                runs[name] = audit(target, report, game, device, study, receipt["axis"], order)
                runs[name]["practice"] = practice
                print(game.title, name, runs[name]["checks"], "checks", flush=True)
        verify_pairs(runs, receipt["axis"])
        studies.append(dict(id=study, tickets=tickets, runs=runs))
        if evolution:
            studies[-1]["evolution"] = evolution
    for index, (game, row) in enumerate(zip(games, studies), 1):
        outbox = output / "invitations" / f"game-{index}"
        outbox.mkdir(parents=True)
        for ticket, order in row["tickets"].items():
            page = render(template, game, receipt["axis"], row["id"], ticket, order)
            (outbox / f"play-{ticket[:12]}.html").write_bytes(page)
        (output / f"demo-{index}.html").write_bytes(render(template, game, receipt["axis"], row["id"], "", "A"))
    (output / "inbox").mkdir()
    _write_json(output / "trial.json", dict(protocol=protocol(receipt["axis"], version), feedback=feedback,
                                             studies=studies, **snapshot.provenance(output)))


def verified_studies(output: Path):
    trial = read_json(output / "trial.json")
    version = trial["protocol"]["version"]
    _, receipt, games = _commission(output / "generation.json", trial.get("feedback", False), version == 3)
    source = output / "source"
    manifest = read_json(source / "manifest.json", limit=16000000)
    if (trial["protocol"] != protocol(receipt["axis"], version) or trial["source_snapshot"]["sha256"] != manifest["sha256"]
            or len(trial["studies"]) != len(games)
            or manifest["sha256"] != hashlib.sha256(json.dumps(manifest["files"], sort_keys=True).encode()).hexdigest()
            or manifest["files"][TEMPLATE] != snapshot.file_hash(source / TEMPLATE)):
        raise ValueError("冻结版本不符")
    template = (source / TEMPLATE).read_text("utf-8")
    for index, (row, game) in enumerate(zip(trial["studies"], games)):
        tickets = row["tickets"]
        evolution = None
        if "evolution" in row or version == 3:
            game, evolution = screen_game(game, receipt["axis"])
            if version == 1 or digest(row.get("evolution")) != digest(evolution):
                raise ValueError("关卡筛选记录与规则复跑不符")
        study = study_id(receipt, template, index, tickets, version, evolution=evolution)
        if study != row["id"] or PROBE in tickets or any(list(tickets.values()).count(order) * 2 != len(tickets) for order in ORDERS):
            raise ValueError("匿名映射或实验版本不符")
        folder = output / f"game-{index + 1}"
        runs = {}
        for order in ORDERS:
            expected = render(template, game, receipt["axis"], study, PROBE, order)
            if (folder / order / "index.html").read_bytes() != expected:
                raise ValueError("试玩版本已改变")
            for device in DEVICES:
                name = f"{device}-{order}"
                target = folder / name
                runs[name] = audit(target, read_json(target / "report.json"), game, device, study, receipt["axis"], order)
                if version >= 2:
                    rehearsal = folder / f"practice-{name}"
                    runs[name]["practice"] = audit_practice(rehearsal, read_json(rehearsal / "report.json"), game, device)
        if runs != row["runs"]:
            raise ValueError("实测报告或截图已改变")
        verify_pairs(runs, receipt["axis"])
        for ticket, order in tickets.items():
            invited = output / "invitations" / folder.name / f"play-{ticket[:12]}.html"
            if invited.read_bytes() != render(template, game, receipt["axis"], study, ticket, order):
                raise ValueError("玩家收到的版本与试玩版本不符")
        yield study, game, receipt["axis"], tickets
