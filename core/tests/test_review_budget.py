import json
import sqlite3
from contextlib import closing
from types import SimpleNamespace

import pytest

from ruojing.runtime import review_budget as budget
from ruojing.runtime.harness import digest, experiment_config, web_runtime_files, web_runtime_fingerprint
from ruojing.runtime.tool_execution import _event_preview
from ruojing.runtime.tools import ToolOutput


def maker(tmp_path, rid="run_a", effort="high"):
    cfg = dict(model="fixture", vision_model="vision", reasoning_effort=effort,
               api_key="do-not-store", base_url="https://provider.invalid")
    svc = SimpleNamespace(settings=SimpleNamespace(section=lambda _: cfg),
                          storage=SimpleNamespace(root=tmp_path / "projects"))
    reports = [dict(id="pt_" + device, device=device, revision="rev", contract_hash="contract",
                    capture_environment={"width": w}, screenshots=[{}, {}], ok=True,
                    run_id=rid, report_sha="ok", visual_review={"observations": "accepted"})
               for device, w in zip(budget.DEVICES, [1440, 390])]
    ctx = SimpleNamespace(services=svc, run_id=rid,
                          state={"game_production": {"game_mind": True},
                                 "playtests": {row["id"]: row for row in reports}})
    result = SimpleNamespace(diagnostics={}, model_calls=[])
    return SimpleNamespace(ctx=ctx, result=result), reports


def review(agent, forecast, row, **changes):
    record = dict(purpose="review_playtest", status="completed", model="vision", request_id=row["device"],
                  review_evidence_id=row["id"], prompt_tokens=15000, completion_tokens=2000, elapsed_ms=51000)
    agent.result.model_calls.append({**record, **changes})
    budget.observe(agent, forecast, row, True)


def test_prediction_is_frozen_before_first_device_and_survives_pause(tmp_path):
    for i in range(6):
        agent, rows = maker(tmp_path, f"run_{i}")
        f = budget.begin(agent, "rev", "contract", rows)
        assert f["samples"] == i
        assert f["method"] == ("history" if i == 5 else "fallback")
        assert f["estimate"]["tokens"] == (34000 if i == 5 else 24000)
        review(agent, f, rows[0])
        assert "actual" not in f
        agent.result.diagnostics = json.loads(json.dumps(agent.result.diagnostics))
        frozen = budget.begin(agent, "rev", "contract", rows[1:])
        assert frozen == f
        review(agent, frozen, rows[1])
        assert frozen["actual"] == dict(tokens=34000, output=4000, ms=102000)
        assert frozen["over"] == ([] if i == 5 else ["tokens", "output", "ms"])
        assert len(agent.result.diagnostics["review_forecasts"]) == 1
    # A fresh worker replaying the same evidence cannot train on it twice.
    agent, rows = maker(tmp_path, "run_5")
    f = budget.begin(agent, "rev", "contract", rows)
    assert f["samples"] == 5
    for row in rows:
        review(agent, f, row)
    agent, rows = maker(tmp_path)
    assert budget.begin(agent, "rev", "contract", rows)["samples"] == 6
    agent, rows = maker(tmp_path, effort="low")
    assert budget.begin(agent, "rev", "contract", rows)["samples"] == 0
    assert b"do-not-store" not in (tmp_path / "review-usage.sqlite3").read_bytes()


@pytest.mark.parametrize("change", ["failed", "unknown", "mixed", "duplicate", "stale", "missing", "incomplete", "replaced", "replay"])
def test_only_matched_verified_reviews_train_the_estimate(tmp_path, change):
    agent, rows = maker(tmp_path)
    assert budget.begin(agent, "rev", "contract", rows[:1]) is None
    assert budget.begin(agent, "rev", "contract", rows * 2) is None
    assert budget.begin(agent, "rev", "changed", rows) is None
    f = budget.begin(agent, "rev", "contract", rows)
    review(agent, f, rows[0])
    if change == "stale":
        rows[1]["revision"] = "stale"
    if change == "missing":
        rows[1].pop("visual_review")
    if change == "incomplete":
        agent.ctx.state["playtests"].pop(rows[0]["id"])
    if change == "replaced":
        rows[0]["report_sha"] = "new"
    review(agent, f, rows[1], **{"failed": dict(status="failed"), "unknown": dict(prompt_tokens=None),
                                "mixed": dict(model="other"), "duplicate": dict(request_id="desktop"),
                                "replay": dict(budget_replay=True)}.get(change, {}))
    assert f.get("ineligible") and "actual" not in f
    assert not (tmp_path / "review-usage.sqlite3").exists()


def test_corrupt_cache_has_no_effect_on_review_or_budget(tmp_path):
    (tmp_path / "review-usage.sqlite3").write_bytes(b"broken file")
    agent, rows = maker(tmp_path)
    f = budget.begin(agent, "rev", "contract", rows)
    assert f["cache_unavailable"] and f["method"] == "fallback"
    for row in rows:
        review(agent, f, row)
    assert f["actual"]["tokens"] == 34000 and agent.ctx.state["game_production"] == {"game_mind": True}


def test_joint_coverage_handles_disjoint_slow_or_large_reviews():
    history = [dict(tokens=30000, output=3200, ms=70000) for _ in range(10)]
    history[0]["tokens"] = 41000
    history[1]["ms"] = 120000
    f = budget.forecast(history)
    assert f["covered"] == 10 and f["estimate"] == dict(tokens=41000, output=3200, ms=120000)
    assert budget.forecast(history[:4])["estimate"] == dict(tokens=24000, output=3000, ms=40000)


def test_history_limits_profile_window_and_total_rows(tmp_path):
    agent, reports = maker(tmp_path)
    ctx = agent.ctx
    f = budget.begin(agent, "rev", "contract", reports)
    for report in reports:
        review(agent, f, report)
    path = tmp_path / "review-usage.sqlite3"
    with closing(sqlite3.connect(path)) as db, db:
        db.executemany("INSERT INTO pairs VALUES (?, ?, ?, ?, ?)",
                       [(str(i), f["profile"], 30000 + i, 3020, 89000) for i in range(1024)])
    budget._history(ctx, "other", "another profile", f["actual"])
    history = budget._history(ctx, f["profile"], "1023")
    assert [row["tokens"] for row in history] == list(range(31022, 30982, -1))
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("SELECT COUNT(*) FROM pairs").fetchone() == (1024,)
        assert not db.execute("SELECT 1 FROM pairs WHERE sample=?", (f["sample"],)).fetchone()


def test_event_output_is_explicitly_bounded():
    for length in (3999, 4000, 4001):
        row = _event_preview(ToolOutput("树" * length))
        assert row["output_truncated"] == (length > 4000)
        assert row["output_chars"] == length and len(row["output"]) == min(length, 4000)


def test_runtime_descriptor_does_not_include_provider_or_prompt_text():
    files = web_runtime_files()
    assert all(files.values()) and {"game_probe.js", "engines/scripts/web_navigation.cjs",
                                    "engines/vendor/ruojing-bootstrap.js"} <= files.keys()
    assert web_runtime_fingerprint(files) == digest(files)
    assert web_runtime_fingerprint(files) != web_runtime_fingerprint({**files, "game_probe.js": "changed"})
    assert web_runtime_fingerprint({**files, "game_probe.js": None}) is None
    assert web_runtime_fingerprint({}) is None
    cfg = experiment_config({"prompt": "private", "game_production": {"game_mind": True, "sample": "private"},
                             "runtime_settings": {"web_game_mind": True, "private": "private"}},
                            {"model": "fake", "base_url": "private", "api_key": "private"})
    assert "private" not in json.dumps(cfg)
    assert cfg["active"] == {"game_mind": True} and cfg["switches"]["web_game_mind"]
