import json

import pytest

from ruojing.benchmark import save
from ruojing.playtest_assets import read_json
from ruojing.product_comparison import Limits, PRODUCTS, plan, prepare, score


def test_product_plan_freezes_plain_prompts_and_requires_the_entire_budget_log(tmp_path):
    root = tmp_path / "plan"
    assert plan(root, Limits(seconds=90, cost=5, currency="CNY")) == 80
    prompts = read_json(root / "prompts.json")
    assert len(prompts) == 10 and all("验收契约" not in prompt and "index.html" in prompt for prompt in prompts.values())
    with pytest.raises(ValueError, match="不完整"):
        prepare(root, tmp_path / "unrun")
    runs = read_json(root / "runs.json")
    runs.popitem()
    save(root / "runs.json", runs)
    with pytest.raises(ValueError, match="不能删行"):
        prepare(root, tmp_path / "filtered")
    save(root / "prompts.json", {})
    with pytest.raises(ValueError, match="题目"):
        prepare(root, tmp_path / "different")


def test_single_case_pilot_keeps_all_four_products_and_rejects_case_changes(tmp_path):
    root, package = tmp_path / "pilot", tmp_path / "review"
    limits = Limits(case="frozen-lake", repeats=1, seconds=1500, cost=5, currency="CNY")
    assert plan(root, limits) == 4
    prompts = read_json(root / "prompts.json")
    assert list(prompts) == ["frozen-lake"]
    assert not any(word in prompts["frozen-lake"] for word in ("play_game", "__ruojing", "验收契约", "quality-routes"))
    runs = read_json(root / "runs.json")
    assert set(runs) == {f"frozen-lake-1-{product}" for product in PRODUCTS}
    for record in runs.values():
        record.update(status="failed", seconds=90, cost=3, version="test", model="fixture", evidence="timeout")
    save(root / "runs.json", runs)
    assert prepare(root, package) == 0
    result = score(package)
    assert all(item["planned"] == 1 for item in result["delivery"].values())
    assert all(item["pairs"] == item["ties"] == 1 for item in result["opponents"].values())
    save(root / "limits.json", limits.model_dump(exclude={"case"}))
    with pytest.raises(ValueError, match="题目"):
        prepare(root, tmp_path / "changed")
    with pytest.raises(ValueError, match="不含指定题目"):
        plan(tmp_path / "bad", limits.model_copy(update=dict(case="non-existent")))
    assert not (tmp_path / "bad").exists()


def test_transfer_pilot_has_a_separate_frozen_denominator_and_no_private_protocol(tmp_path):
    root, package = tmp_path / "input", tmp_path / "package"
    limits = Limits(suite="web-transfer-v1", seconds=90, cost=5, currency="CNY")
    assert plan(root, limits) == 48
    prompts = read_json(root / "prompts.json")
    assert len(prompts) == 6 and all("index.html" in prompt for prompt in prompts.values())
    assert not any(word in str(prompts) for word in ("play_game", "__ruojing", "验收契约", "quality-routes", "seed="))
    records = read_json(root / "runs.json")
    for row in records.values():
        row.update(status="failed", seconds=90, cost=3, version="test", model="fixture", evidence="timeout")
    save(root / "runs.json", records)
    assert prepare(root, package, seed=123) == 0
    report = score(package)
    assert report["limits"]["suite"] == "web-transfer-v1"
    assert all(row["pairs"] == row["ties"] == 12 for row in report["opponents"].values())
    key = read_json(package / "blind-key.json")
    key["limits"]["suite"] = "web-quality-v1"
    save(package / "blind-key.json", key)
    with pytest.raises(ValueError, match="对照表"):
        score(package)


@pytest.fixture
def comparison(tmp_path):
    root, package = tmp_path / "input", tmp_path / "package"
    plan(root, Limits(repeats=1, seconds=90, cost=5, currency="CNY"))
    records = read_json(root / "runs.json")
    for name, row in records.items():
        row.update(status="failed", seconds=88, cost=3, version="test", model="fixture", evidence="timeout")
    for case, product in [("frozen-lake", product) for product in PRODUCTS] + [("garden-match", "codex")]:
        name = f"{case}-1-{product}"
        records[name].update(status="submitted", desktop=True, mobile=True, choice=True, evidence="offline replay")
        game = root / "runs" / name / "game"
        game.mkdir(parents=True)
        (game / "index.html").write_text(f"<title>{case}</title>", encoding="utf-8")
    records["frozen-lake-1-claude-code"]["cost"] = 5.1
    records["frozen-lake-1-gemini-cli"]["seconds"] = 91
    save(root / "runs.json", records)
    assert prepare(root, package, seed=123) == 1
    return package


def test_budget_failures_ties_and_player_preferences_have_separate_denominators(comparison):
    public = read_json(comparison / "review/pairs.json")
    assert len(public) == 1 and not any(product in json.dumps(public) for product in PRODUCTS)
    assert set(public[0]["games"]) == {"A", "B"}
    assert not (comparison / "review/blind-key.json").exists()
    results = score(comparison)
    assert not results["complete"]
    assert results["delivery"]["ruojing"]["passed"] == 1
    assert results["delivery"]["codex"]["passed"] == 2
    for product in ("gemini-cli", "claude-code"):
        assert results["delivery"][product]["over_budget"] == 1
        assert results["opponents"][product]["win_rate"] == .1
        assert results["opponents"][product]["both_playable"]["win_rate"] is None
    pair = next(row for row in read_json(comparison / "blind-key.json")["pairs"] if "candidate_slot" in row)
    identity, slot = pair["id"], pair["candidate_slot"]
    save(comparison / "votes.json", {identity: {"one": slot, "two": slot}})
    assert score(comparison)["opponents"]["codex"]["win_rate"] is None
    save(comparison / "votes.json", {identity: {"one": slot, "two": slot, "three": "tie"}})
    results = score(comparison)
    group = results["opponents"]["codex"]
    assert results["complete"] and group["wins"] == group["losses"] == 1 and group["ties"] == 8
    assert group["win_rate"] == .1 and group["both_playable"]["win_rate"] == 1


def test_blind_review_rejects_unknown_votes_and_modified_games(comparison):
    save(comparison / "votes.json", {"unseen": {"one": "A"}})
    with pytest.raises(ValueError, match="已知配对"):
        score(comparison)
    save(comparison / "votes.json", {})
    game = read_json(comparison / "review/pairs.json")[0]["games"]["A"]
    (comparison / "review" / game).write_text("changed", encoding="utf-8")
    with pytest.raises(ValueError, match="已变化"):
        score(comparison)
