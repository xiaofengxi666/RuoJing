import asyncio
import hashlib
import json
import shutil
from itertools import combinations, permutations

import pytest

from conftest import enable_shared_context, reply
from ruojing import benchmark_snapshot as snapshot, design_memory as memory, design_trial as trial
from ruojing.benchmark import MeteredModel
from ruojing.design_lab import Concept, OUTPUT_LIMIT, brief, credentials, digest, generate, load_generation
from ruojing.game_production import production_prompt
from ruojing.llm import LLMError
from ruojing.playtesting import planned_captures
from ruojing.runtime.team import Team
from ruojing.storage import _write_json


def concept(rule):
    cross = rule == "cross"
    return Concept(title="花灯" if cross else "天星", rule=rule, sky="jade" if cross else "plum",
                   emblem="lotus" if cross else "star", hypothesis="此句不能进入玩家包和制作提示", risk="也许过密",
                   levels=[dict(name="初雪", line="落雪点灯。", presses=[2 if cross else 1]),
                           dict(name="微光", line="灯影摇曳。", presses=[1, 3]),
                           dict(name="归家", line="一灯照家。", presses=[2, 4, 8])])


def generation(axis="links"):
    games = [concept(rule).model_dump() for rule in ("cross", "diagonal")]
    return dict(version=1, mode="live", status="completed", axis=axis, requests=1, attempts=1, responses=1,
                prompt_sha256=digest(brief(axis)), games=games, games_sha256=digest(games))


def test_credentials_are_data_and_meter_never_retries(tmp_path, monkeypatch):
    env = tmp_path / "config"
    env.write_text("RJ_TEST_URL=https://example.invalid/\nRJ_TEST_KEY='local-only'\nRJ_TEST_MODEL=tester\nOTHER=$(unused)")
    assert credentials(env) == dict(base_url="https://example.invalid/v1", api_key="local-only", model="tester")
    calls = []

    async def failed(self, messages, **kwargs):
        calls.append(messages)
        assert self.limit == 1 and self.config["max_tokens"] == OUTPUT_LIMIT and not self.retry_transient
        raise LLMError("local-only", status=500)

    monkeypatch.setattr(MeteredModel, "chat", failed)
    with pytest.raises(ValueError, match="不自动重试"):
        asyncio.run(generate(env, tmp_path / "pilot", "links"))
    text = (tmp_path / "pilot/generation.json").read_text("utf-8")
    assert len(calls) == 1 and "local-only" not in str(calls) + text and "example.invalid" not in text
    assert json.loads(text)["http_status"] == 500
    with pytest.raises(ValueError):
        load_generation(tmp_path / "pilot/generation.json")
    with pytest.raises(FileExistsError):
        asyncio.run(generate(env, tmp_path / "pilot", "links"))
    assert len(calls) == 1


@pytest.mark.parametrize("key,value", [("mode", "scripted"), ("attempts", 0), ("games_sha256", "fake"), ("axis", "story")])
def test_no_scripted_or_mixed_generation(tmp_path, key, value):
    record = generation()
    record[key] = value
    _write_json(tmp_path / "record", record)
    with pytest.raises(ValueError):
        load_generation(tmp_path / "record")


@pytest.mark.parametrize("rule", ["cross", "diagonal"])
def test_all_openings_have_unique_minimal_solution_and_no_code(rule):
    game = concept(rule)
    seen = set()
    for length in range(10):
        for sequence in combinations(range(1, 10), length):
            bits = trial.FULL
            for cell in sequence:
                bits = trial.flip(rule, bits, cell)
            assert bits not in seen
            seen.add(bits)
    assert len(seen) == 512
    for slot in range(2):
        for index in range(3):
            initial, solution = trial.puzzle(game, slot, index)
            assert initial != trial.FULL and len(solution) == index + 1
    for value in ("</script>", "消息\n网址", "https://example.invalid"):
        with pytest.raises(ValueError):
            Concept.model_validate(dict(game.model_dump(), title=value))


@pytest.mark.parametrize("trace", [[[]], [[0]], [[1, 0, 0]], [[2, 3]], [[2]], [[1], [1]], [[2], [1, 3]]])
def test_impossible_or_incomplete_actions_are_rejected(trace):
    with pytest.raises(ValueError):
        trial.performance(concept("cross"), [trace, [[1]]])


def test_early_exit_and_reset_are_not_wins():
    stats = trial.performance(concept("cross"), [[[5, 0, 2], []], [[1]]])
    assert stats == [dict(first=False, cleared=1, moves=2), dict(first=False, cleared=0, moves=1)]


@pytest.mark.parametrize("rule", ["cross", "diagonal"])
def test_evolution_keeps_the_lesson_and_checks_every_shortest_order(rule):
    game = concept(rule)
    saved = game.model_dump()
    revised, screening = trial.evolve_levels(game)
    assert game.model_dump() == saved and revised.levels[0] == game.levels[0]
    assert trial.evolve_levels(game) == (revised, screening)
    assert trial.evolve_levels(revised)[0] == revised
    assert [row["candidates"] for row in screening["stages"]] == [36, 84]
    assert [row["orders"] for row in screening["stages"]] == [72, 504]
    for row in screening["stages"]:
        assert row["eligible"] + sum(row["rejected"].values()) == row["candidates"]
        assert row["eligible"] > 0 and row["rejected"]["previous_plus_one"] > 0
    for level in (1, 2):
        assert trial.puzzle(revised, 0, level)[0] != trial.puzzle(revised, 1, level)[0]
        for slot in (0, 1):
            start, solution = trial.puzzle(revised, slot, level)
            assert not set(trial.puzzle(revised, slot, level - 1)[1]).issubset(solution)
            for order in permutations(solution):
                bits = start
                lit = []
                for cell in order:
                    lit.append(bool(bits & (1 << (cell - 1))))
                    bits = trial.flip(rule, bits, cell)
                assert bits == trial.FULL and any(lit) == (level == 2)


async def browser_fixture(browser, page, target, scenario, *, first_screen_only=False):
    target.mkdir(parents=True)
    data = json.JSONDecoder().raw_decode((page / "index.html").read_text("utf-8").split("const page = ")[1])[0]
    if first_screen_only:
        assert [step.action for step in scenario.steps] == ["inspect"]
        direction = "上下左右" if data["rule"] == "cross" else "斜角"
        screen = dict(lines=["让九格同时亮起", direction, "暗的亮起，亮的熄灭", "点击中间格"],
                      buttons=[dict(text="中间格", x=150, y=450)])
        action, = trial.hint_steps(screen, scenario.device)
        before = trial.flip(data["rule"], trial.FULL, 5)
        observations, frames = [], []
        for index, practice in enumerate((before, trial.FULL)):
            state = dict(phase="intro", bits=0, practice=practice)
            observations.append(dict(state=state, overflow=False, ui_overlaps=[], stateError=""))
            name = f"frame-{index:02}.png"
            (target / name).write_bytes(bytes([index]))
            frames.append(dict(file=name, step_index=index - 1, state=state))
        return dict(ok=True, device=scenario.device, first_screen=screen, initial=observations[0],
                    steps=[dict(action=action.model_dump(), observation=observations[1])], screenshots=frames)
    traces = [[] for _ in trial.ORDERS]
    for step in scenario.steps:
        if step.selector in ("#start", "#next") and step.expect.value != "rating":
            play = traces[int(len(traces[0]) == 3)]
            play.append([])
        elif step.selector.startswith("#cell") or step.selector == "#reset":
            play[-1].append(0 if step.selector == "#reset" else int(step.selector[5:]))
    ballot = dict(study=data["study"], ticket=data["ticket"], traces=traces, answers=dict.fromkeys(trial.DIMENSIONS, "tie"))
    report = dict(ok=True, device=scenario.device, steps=[], checks=[], screenshots=[])
    for index, step in enumerate(scenario.steps):
        state = {step.expect.path: step.expect.value}
        if step.selector in ("#start", "#next") and step.expect.value != "rating":
            if step.selector == "#start":
                slot, level = 0, 0
            elif level == 2:
                slot, level = 1, 0
            else:
                level += 1
            state.update(slot=slot, level=level, phase="playing", bits=data["boards"][slot][level])
        if index == len(scenario.steps) - 1:
            state["reply"] = json.dumps(ballot)
        report["steps"].append(dict(action=step.model_dump(), observation=dict(state=state, overflow=False, ui_overlaps=[], stateError="")))
        report["checks"].append(dict(step=index, passed=True))
    for number, index in enumerate([-1, *sorted(planned_captures(scenario.steps))]):
        name = f"frame-{number:02}.png"
        (target / name).write_bytes(bytes(data["styles"]) + str(report["steps"][index]["observation"]["state"]).encode())
        report["screenshots"].append(dict(file=name, step_index=index, state=report["steps"][index]["observation"]["state"]))
    return report


def prepare_experiment(tmp_path, monkeypatch, *, feedback=False, evolve=False, compare_levels=False):
    folder = tmp_path / "trial"
    source = folder / "source"
    template = source / trial.TEMPLATE
    template.parent.mkdir(parents=True)
    shutil.copyfile(snapshot.ROOT / trial.TEMPLATE, template)
    files = {trial.TEMPLATE: snapshot.file_hash(template)}
    _write_json(source / "manifest.json", dict(sha256=hashlib.sha256(json.dumps(files).encode()).hexdigest(), files=files))
    monkeypatch.setattr(snapshot, "ROOT", source)
    monkeypatch.setattr(trial, "run_scenario", browser_fixture)
    record = generation()
    if compare_levels:
        record["games"][0]["levels"][2]["presses"] = [4, 6, 8]
        record["games_sha256"] = digest(record["games"])
    _write_json(tmp_path / "fixture", record)
    asyncio.run(trial.prepare(tmp_path / "fixture", folder, "offline", 12, evolve=evolve, feedback=feedback,
                              compare_levels=compare_levels))
    return folder


@pytest.fixture
def experiment(tmp_path, monkeypatch):
    return prepare_experiment(tmp_path, monkeypatch)


def ballots(folder, count=3):
    for study, game, axis, tickets in trial.verified_studies(folder):
        for order in trial.ORDERS:
            play = [[trial.puzzle(item, slot, level)[1] for level in range(3)]
                    for slot, item in enumerate(trial.paired_games(game, axis, order))]
            if order == "B":
                play[0][0] = [5, 0, *play[0][0]]
            for ticket in [key for key in tickets if tickets[key] == order][:count]:
                yield dict(study=study, ticket=ticket, traces=play, answers=dict.fromkeys(trial.DIMENSIONS, order))


def submit(folder, items):
    for item in items:
        _write_json(folder / "inbox" / f"{item['ticket']}.json", item)


def test_evolved_feedback_trials_are_bound_to_inputs_and_only_learn_from_real_ballot_format(tmp_path, monkeypatch):
    folder = prepare_experiment(tmp_path, monkeypatch, feedback=True, evolve=True)
    assert json.loads((folder / "generation.json").read_bytes()) == generation()
    assert all(axis == "feedback" and "描边" in game.hypothesis for _, game, axis, _ in trial.verified_studies(folder))
    assert not memory.collect_ballots(folder, tmp_path)["lessons"]
    submit(folder, list(ballots(folder)))
    result = memory.collect_ballots(folder, tmp_path)
    assert result["lessons"][0]["axis"] == "feedback"
    assert "看清操作后的变化" in memory.player_lessons(tmp_path, "灯阵解谜")[0]
    assert memory.player_lessons(tmp_path, "赛车游戏") == []
    path = folder / "trial.json"
    record = json.loads(path.read_bytes())
    record["studies"][0]["evolution"]["stages"][0]["eligible"] += 1
    _write_json(path, record)
    with pytest.raises(ValueError, match="关卡筛选"):
        memory.collect_ballots(folder, tmp_path)


def test_blinding_and_zero_votes(experiment, tmp_path):
    result = memory.collect_ballots(experiment, tmp_path)
    assert all(row["outcome"] == "unreviewed" for row in result["studies"].values()) and not result["lessons"]
    pages = list((experiment / "invitations").rglob("*.html"))
    assert len(pages) == 24
    for page in pages:
        text = page.read_text("utf-8")
        data = json.JSONDecoder().raw_decode(text.split("const page = ")[1])[0]
        assert set(data) == {"study", "ticket", "title", "sky", "emblem", "rule", "chapters", "links", "boards", "styles"}
        assert all(value not in text for value in ("不能进入", "presses", "hypothesis", "RJ_TEST", "tokens", "baseline"))
        assert "default-src 'none'" in text


def test_only_the_final_layout_changes_and_only_players_who_tried_both_can_teach(tmp_path, monkeypatch):
    folder = prepare_experiment(tmp_path, monkeypatch, compare_levels=True)
    assert not memory.collect_ballots(folder, tmp_path)["lessons"]
    for study, game, axis, tickets in trial.verified_studies(folder):
        assert axis == "finale"
        first = trial.paired_games(game, axis, "A")
        assert first == tuple(reversed(trial.paired_games(game, axis, "B")))
        assert first[0].levels[:2] == first[1].levels[:2] and first[0].levels[2] != first[1].levels[2]
        for order in trial.ORDERS:
            _, traces = trial.route(game, "desktop", axis, order)
            assert all(entry["cleared"] == 3 for entry in trial.performance(game, traces, axis, order))
            other = "B" if order == "A" else "A"
            assert [entry["cleared"] for entry in trial.performance(game, traces, axis, other)] == [2, 2]
    items = list(ballots(folder, 4))
    for index in range(0, len(items), 4):
        items[index]["traces"] = [[*play[:2], []] for play in items[index]["traces"]]
        items[index]["answers"]["again"] = "tie"
    submit(folder, items[:-1])
    result = memory.collect_ballots(folder, tmp_path)
    assert not result["lessons"] and sum(sum(row["needed"].values()) for row in result["studies"].values()) == 1
    submit(folder, items[-1:])
    result = memory.collect_ballots(folder, tmp_path)
    assert sum(row["ballots"] for row in result["studies"].values()) == 16
    assert result["lessons"] == [dict(axis="finale", prefer="variant", studies=2, ballots=12,
                                      picks=dict(variant=12, control=0, tie=0))]
    assert "末关" in memory.player_lessons(tmp_path, "九宫格联动解谜")[0]
    assert not memory.player_lessons(tmp_path, "益智跑酷")


def test_finale_rejects_a_noncontrast_and_cannot_mix_two_variables(tmp_path, monkeypatch):
    with pytest.raises(ValueError, match="同时启用"):
        prepare_experiment(tmp_path, monkeypatch, compare_levels=True, evolve=True)
    with pytest.raises(ValueError, match="标记无效"):
        trial._commission(tmp_path / "fixture", True, True)
    with pytest.raises(ValueError, match="末关对照"):
        trial.screen_game(trial.evolve_levels(concept("cross"))[0], "finale")
    with pytest.raises(ValueError, match="版本"):
        trial.protocol("finale", 2)
    with pytest.raises(ValueError, match="不调用模型"):
        brief("finale")


def test_finale_audit_requires_the_assigned_board_on_both_devices(tmp_path, monkeypatch):
    folder = prepare_experiment(tmp_path, monkeypatch, compare_levels=True)
    path = folder / "game-1/mobile-A/report.json"
    raw = json.loads(path.read_bytes())
    step = next(row for row in raw["steps"] if row["observation"]["state"].get("level") == 2)
    step["observation"]["state"]["bits"] ^= 1
    for shot in raw["screenshots"]:
        if shot["state"].get("level") == 2 and shot["state"]["slot"] == 0:
            shot["state"]["bits"] ^= 1
    _write_json(path, raw)
    with pytest.raises(ValueError, match="实测开局"):
        memory.collect_ballots(folder, tmp_path)
    assert not (tmp_path / memory.BOOK).exists()


@pytest.mark.parametrize("change", ["ticket", "study", "personal", "probe", "conflict", "actions"])
def test_bad_vote_is_atomic(experiment, tmp_path, change):
    items = list(ballots(experiment))
    submit(experiment, items[:1])
    memory.collect_ballots(experiment, tmp_path)
    before = (tmp_path / memory.BOOK).read_bytes()
    modified = items[0]
    if change == "conflict":
        modified["answers"]["art"] = "tie"
    elif change == "actions":
        modified["traces"][0] = [[True]]
    elif change == "personal":
        modified["name"] = "not allowed"
    elif change == "study":
        modified["study"] = items[-1]["study"]
    else:
        modified["ticket"] = "f" * 32 if change == "ticket" else trial.PROBE
    submit(experiment, items)
    with pytest.raises(ValueError):
        memory.collect_ballots(experiment, tmp_path)
    assert (tmp_path / memory.BOOK).read_bytes() == before


@pytest.mark.parametrize("target", ["game-1/mobile-A/frame-01.png", "game-2/B/index.html", "source/core/benchmarks/design-lab.html",
                                    "game-2/practice-desktop-B/frame-00.png", "invitation"])
def test_changed_evidence_is_never_accepted(experiment, tmp_path, target):
    path = next((experiment / "invitations").rglob("*.html")) if target == "invitation" else experiment / target
    path.write_bytes(b"changed")
    with pytest.raises(ValueError):
        memory.collect_ballots(experiment, tmp_path)
    assert not (tmp_path / memory.BOOK).exists()


@pytest.mark.parametrize("fault", ["invisible", "rule", "wrong_input", "stalled", "leak", "overlap", "missing_frame"])
def test_practice_requires_visible_real_input_without_changing_play(experiment, fault):
    folder = experiment / "game-1/practice-mobile-A"
    report = json.loads((folder / "report.json").read_bytes())
    step = report["steps"][0]
    if fault == "invisible":
        report["first_screen"]["buttons"] = []
    elif fault == "rule":
        report["first_screen"]["lines"][1] = "斜角"
    elif fault == "wrong_input":
        step["action"]["action"] = "click"
    elif fault == "stalled":
        step["observation"]["state"]["practice"] = report["initial"]["state"]["practice"]
    elif fault == "leak":
        step["observation"]["state"]["bits"] = trial.FULL
    elif fault == "overlap":
        report["initial"]["ui_overlaps"] = [dict(a="#start", b="#try5")]
    else:
        report["screenshots"].pop()
    with pytest.raises(ValueError, match="首屏|练习"):
        trial.audit_practice(folder, report, concept("cross"), "mobile")


def test_unscored_practice_has_a_distinct_protocol():
    old = trial.protocol("links", 1)
    assert "practice" not in old
    assert trial.protocol("links") == dict(old, version=2, practice="optional-shared-first-screen-unscored")
    with pytest.raises(ValueError, match="版本"):
        trial.protocol("links", 3)


def test_repeat_order_bias_and_counterevidence(experiment, tmp_path):
    items = list(ballots(experiment))
    submit(experiment, items[:6])
    _write_json(experiment / "inbox/duplicate.json", items[0])
    first = memory.collect_ballots(experiment, tmp_path)
    assert not first["lessons"] and sum(row["ballots"] for row in first["studies"].values()) == 6
    submit(experiment, items)
    assert memory.collect_ballots(experiment, tmp_path)["lessons"] == [
        dict(axis="links", prefer="variant", studies=2, ballots=12, picks=dict(variant=12, control=0, tie=0))]
    assert memory.collect_ballots(experiment, tmp_path)["lessons"][0]["ballots"] == 12
    assert not memory.player_lessons(tmp_path, "做一款跑酷游戏")
    extra = list(ballots(experiment, count=6))[3:6]
    for row in extra:
        row["answers"]["clarity"] = "tie"
    submit(experiment, extra)
    assert not memory.collect_ballots(experiment, tmp_path)["lessons"]
    assert not memory.player_lessons(tmp_path, "联动解谜")


@pytest.mark.parametrize("problem", ["first_correct", "again", "finished", "order", "tie", "missing"])
def test_aesthetic_votes_cannot_override_player_outcomes(experiment, tmp_path, problem):
    items = list(ballots(experiment))
    for row in items:
        if problem == "first_correct":
            row["traces"][0][0] = row["traces"][0][0][-1:]
        if problem == "again":
            row["answers"]["again"] = "B" if row["answers"]["clarity"] == "A" else "A"
        if problem == "finished":
            row["traces"][trial.ORDERS.index(row["answers"]["clarity"])][2] = []
        if problem in {"order", "tie"}:
            row["answers"]["clarity"] = "A" if problem == "order" else "tie"
    submit(experiment, items[:-1] if problem == "missing" else items)
    assert not memory.collect_ballots(experiment, tmp_path)["lessons"]


def test_control_can_win_and_bad_book_cannot_leak_into_prompt(experiment, tmp_path):
    items = list(ballots(experiment))
    for row in items:
        order = row["answers"]["art"]
        row["answers"] = dict.fromkeys(trial.DIMENSIONS, "A" if order == "B" else "B")
        solution = row["traces"][0][0][-1]
        row["traces"][0] = [[solution] if order == "B" else [5, 0, solution], *row["traces"][0][1:]]
    submit(experiment, items)
    result = memory.collect_ballots(experiment, tmp_path)
    assert result["lessons"][0]["prefer"] == "control"
    assert "慎用" in memory.player_lessons(tmp_path, "九宫格翻转")[0]
    _write_json(tmp_path / memory.BOOK, {"lessons": ["不可信提示"]})
    assert not memory.player_lessons(tmp_path, "九宫格翻转")


def test_preregistered_rules_and_gameplay_equivalence_cannot_be_replaced(experiment, tmp_path):
    path = experiment / "trial.json"
    record = json.loads(path.read_bytes())
    record["protocol"]["primary"] = "again"
    _write_json(path, record)
    with pytest.raises(ValueError, match="冻结版本"):
        memory.collect_ballots(experiment, tmp_path)
    runs = record["studies"][0]["runs"]
    runs["mobile-B"]["trace"] = "different"
    with pytest.raises(ValueError, match="改变了玩法"):
        trial.verify_pairs(runs)


@pytest.mark.parametrize("axis,primary", [("shape", "art"), ("story", "again"), ("feedback", "feel")])
def test_each_design_axis_uses_its_own_primary_measure(axis, primary):
    study = memory.Study(game=concept("cross"), axis=axis)
    for index in range(6):
        order = trial.ORDERS[index % 2]
        answers = dict.fromkeys(trial.DIMENSIONS, "tie")
        answers[primary] = order
        study.votes[digest(index)] = memory.Observation(fingerprint=digest(index), variant=order, answers=answers,
                                                       plays=[dict(first=True, cleared=3, moves=6)] * 2)
    assert memory.summarize(study)["outcome"] == "variant"
    study.axis = "links"
    assert memory.summarize(study)["outcome"] == "mixed"


def test_only_opted_in_agent_receives_anonymous_aggregate(experiment, tmp_path, services):
    submit(experiment, list(ballots(experiment)))
    memory.collect_ballots(experiment, tmp_path)
    service = services(lambda messages, tools: reply("结束"))
    prompt = "制作一款九宫格联动解谜游戏"

    async def create(shared):
        first = len(service.model.requests)
        project = service.storage.create_project("点灯", "web", "2d")
        if shared:
            enable_shared_context(service, project["id"])
        team = Team(service)
        run = team.start(project["id"], prompt, mode="agent", creation_stage="deliver")
        await team.active[run["id"]]
        policy = run["game_production"]
        requests = service.model.requests[first:]
        assert requests
        expected = shared and service.settings.get("memory.enabled", True)
        assert bool(policy.get("player_lessons")) == expected
        for item in requests:
            text = str(item["messages"])
            assert "不能进入" not in text
            assert text.count("12 份匿名答卷") == int(expected)
        return production_prompt(policy)

    assert "匿名试玩经验" not in asyncio.run(create(False))
    text = asyncio.run(create(True))
    assert "12 份匿名答卷" in text and "格边缘" in text and "不能进入" not in text
    service.settings.update({"memory": {"enabled": False}})
    assert "匿名试玩经验" not in asyncio.run(create(True))
