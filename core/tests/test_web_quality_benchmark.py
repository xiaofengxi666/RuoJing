import asyncio
import hashlib
import json

import pytest

from ruojing.benchmark import save
from ruojing.web_quality_benchmark import (
    SUITE, calibration, case_prompt, compare_choices, observed_choice, read_json, route_specs, rubric_pass, verified_scores,
)

from conftest import FakeModel, call, reply, tool_results


def test_quality_suite_has_independent_observable_choices():
    spec = read_json(SUITE)
    cases = spec["cases"]
    assert len(cases) == len({c["id"] for c in cases}) == 10
    assert {c["dimension"] for c in cases} == {"2d", "3d"}
    for case in cases:
        assert case["metric"] in case_prompt(case) and case["choice"] in case_prompt(case)
        assert case["relation"] in {"different", "greater", "less"}
    assert compare_choices(["story-a", "story-b"], "different")
    assert not compare_choices([2, 4], "greater")
    assert not compare_choices([True, 2], "less")
    assert not compare_choices([None, None], "different")


def test_quality_routes_require_real_choice_markers(tmp_path):
    routes = {device: {branch: [dict(action="inspect", label="choice-result", capture=True,
        expect=dict(area="progress", path="wrong", operator="changed"))] for branch in ("A", "B")}
        for device in ("desktop", "mobile")}
    save(tmp_path / "quality-routes.json", routes)
    with pytest.raises(ValueError, match="cargoShield"):
        route_specs(tmp_path, {"metric": "cargoShield"}, seed=55)


def test_rooftop_choices_require_the_expected_route_at_delivery():
    case = next(case for case in read_json(SUITE)["cases"] if case["id"] == "rooftop-platformer")
    marker = dict(label="choice-result", area="progress", passed=True, step=0, actual=5)
    ending = dict(label="deliver-letter", area="ending", passed=True, step=1)
    state = dict(route="safe", delivered=True, deliveryTime=18)
    record = dict(checks=[marker, ending], steps=[{}, {"observation": {"state": state}}])

    assert "delivered=true" in case_prompt(case)
    assert observed_choice(record, case, "B") == (18, "")
    seconds, error = observed_choice(record, case, "A")
    assert seconds == 18 and "express" in error
    state.update(route="express", deliveryTime=15)
    assert observed_choice(record, case, "A") == (15, "")
    assert compare_choices([15, 18], case["relation"])
    state["delivered"] = False
    assert observed_choice(record, case, "A")[0] is None
    ending["passed"] = False
    assert observed_choice(record, case, "A")[0] is None


def test_judge_requires_evidence_and_keeps_unverified_items():
    rubric = read_json(SUITE)["rubric"]
    scores = {k: dict(score=2, frame="screen", reason="visible") for k in rubric}
    assert rubric_pass(verified_scores(scores, rubric, {"screen"}))
    with pytest.raises(ValueError, match="帧标签"):
        verified_scores(scores, rubric, {"another"})
    scores["assets"]["score"] = None
    assert rubric_pass(verified_scores(scores, rubric, {"screen"})) is None
    scores["assets"]["score"] = 0
    assert rubric_pass(verified_scores(scores, rubric, {"screen"})) is False
    scores["assets"]["score"] = True
    with pytest.raises(ValueError):
        verified_scores(scores, rubric, {"screen"})


def test_calibration_checks_number_of_distinct_samples_and_human_adjudication(tmp_path):
    rubric = read_json(SUITE)["rubric"]
    labels = []
    for i in range(20):
        folder = tmp_path / str(i)
        folder.mkdir()
        content = str(i).encode()
        (folder / "review.jpg").write_bytes(content)
        score = 2 if i < 10 else 0
        save(folder / "result.json", dict(review_sha256=hashlib.sha256(content).hexdigest(),
             review_frames=["frame"], scores={k: dict(score=score, frame="frame", reason="fixture") for k in rubric}))
        vote = i < 14
        labels.append(dict(result=f"{i}/result.json", reviewers={"a": vote, "b": vote}))
    path = tmp_path / "labels.json"
    save(path, labels[:19])
    assert not calibration(path, rubric)["accepted"]
    save(path, labels)
    result = calibration(path, rubric)
    assert result["accepted"] and result["agreement"] == .8 and result["false_block"] == 4
    labels[0]["reviewers"]["b"] = False
    save(path, labels)
    with pytest.raises(ValueError, match="裁决"):
        calibration(path, rubric)
    labels[0]["adjudicated"] = True
    save(path, [*labels, labels[0]])
    with pytest.raises(ValueError, match="重复"):
        calibration(path, rubric)


def test_live_arm_replays_the_saved_game_and_attaches_judge_to_its_frames(tmp_path, monkeypatch):
    from ruojing import web_quality_benchmark as bench
    from ruojing.runtime.team import Team
    from ruojing.services import Services

    calls = [call("engine_validate"), call("engine_run")]
    for device in bench.DEVICES:
        calls.append(call("play_game", **bench.scenarios(device, ["core"])[0].model_dump()))

    def script(messages, _tools):
        count = len(tool_results(messages))
        return reply("", calls[count]) if count < len(calls) else reply("完成")

    folder = tmp_path / "arm"
    svc = Services.create(folder / "home", model=FakeModel(script))
    case = dict(id="grid-control", dimension="2d", prompt="制作一个完整小游戏", choice="比较两条路线的横坐标",
                metric="x", relation="greater")
    project = svc.storage.create_project(case["id"], "web", "2d")
    pid = project["id"]
    browser = svc.engine_for(project).browser()
    if not browser:
        pytest.skip("Chromium unavailable")
    svc.ensure_scaffold(pid)
    game = svc.storage.game_dir(pid)
    bench.seed_game(game, "base")
    bench.fixture_routes(game)
    rubric = read_json(SUITE)["rubric"]

    class ScriptedJudge:
        async def chat(self, messages):
            assert messages[0]["content"][1]["image_url"]["url"].startswith("data:image/jpeg;base64,")
            return reply(json.dumps({k: dict(score=2, frame="desktop-A/frame-00.png", reason="fixture")
                                     for k in rubric}))

    async def check():
        team = Team(svc)
        run = team.start(pid, case_prompt(case), mode="agent", creation_stage="deliver")
        await team.active[run["id"]]
        generated = dict(status=run["status"], run_id=run["id"], final_revision=svc.storage.game_revision(pid),
                         game=game.relative_to(folder).as_posix(), run_file=f"home/projects/{pid}/runs/{run['id']}.json")
        monkeypatch.setattr(bench, "run_generator", lambda *_: generated)
        row = await bench.evaluate_arm(folder, dict(browser=browser, seed=42), case, tmp_path, rubric, ScriptedJudge())
        assert all(row["gates"][gate] is True for gate in ("validate", "desktop", "mobile", "choice", "visual")), row
        # The playable grid has no production design, tuning, or measured gameplay route.
        assert not row["passed"]
        assert row["gates"]["production_design"] is False
        assert row["gates"]["production_input"] is None
        assert row["choices"] == {"desktop": [1, 0], "mobile": [1, 0]}
        assert row["review_sha256"] == hashlib.sha256((folder / "review.jpg").read_bytes()).hexdigest()
    try:
        asyncio.run(check())
    finally:
        svc.preview.close()


def test_template_routing_on_generation_suite_and_theme_contrasts():
    from ruojing.web_quality_benchmark import routing_report

    report = routing_report(read_json(SUITE))
    assert (report["correct"], report["total"]) == (23, 23), report["cases"]
    assert report["matches"] == report["matching_cases"] == 12
    assert report["false_matches"] == 0


def test_blind_review_uses_public_slots_and_keeps_ties_and_missing_votes_in_denominator(tmp_path):
    from ruojing.playtest_assets import source_revision
    from ruojing.quality_blind_review import prepare_blind, score_blind

    report, package = tmp_path / "live", tmp_path / "blind"
    arms = ("baseline", "candidate")
    cases, records = [], []
    for index in range(20):
        case = f"game-{index}"
        cases.append(dict(case=case, repeat=1, comparable=True))
        for arm in arms:
            folder = f"{case}-{arm}"
            game = report / folder / "game"
            game.mkdir(parents=True)
            (game / "index.html").write_text(f"<title>Game {index}</title>", encoding="utf-8")
            records.append(dict(case=case, repeat=1, arm=arm, folder=folder, cost=0,
                                generation=dict(game="game", final_revision=source_revision(game))))
    source = report / "report.json"
    save(source, dict(mode="live", completed=True, planned=40, records=records, pairs=cases))
    assert prepare_blind(source, package, 220) == 20
    public = read_json(package / "review/pairs.json")
    key = package / "blind-key.json"
    private = read_json(key)
    assert {pair["candidate_slot"] for pair in private} == {"A", "B"}
    for row in public:
        assert set(row) == {"id", "case", "games"}
        assert all((package / "review" / entry).is_file() for entry in row["games"].values())

    path = package / "votes.json"
    votes = {pair["id"]: dict(first="tie", second=pair["candidate_slot"], third=pair["candidate_slot"])
             for pair in private[:14]}
    votes.update({pair["id"]: dict(first="A", second="B", third="tie") for pair in private[14:-1]})
    save(path, votes)
    grade = score_blind(key, path)
    assert (grade["win_rate"], grade["tie"], grade["unreviewed"], grade["accepted"]) == (.7, 5, 1, False)
    votes[private[-1]["id"]] = dict(first="tie", second="A", third="B")
    save(path, votes)
    assert score_blind(key, path)["accepted"]
