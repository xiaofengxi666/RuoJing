import asyncio
import json

import pytest

from scripts import benchmark_restart_pilot as pilot
from ruojing import skill_trials
from ruojing.benchmark import expected_check_names
from ruojing.harness_benchmark import conditions
from ruojing.runtime.harness import digest


@pytest.mark.parametrize("settled", [True, False])
def test_resume_after_first_holdout_preserves_evidence_and_spend(tmp_path, monkeypatch, settled):
    cfg = dict(model="controlled-restart", max_tokens=4096, temperature=.2)
    runtime = dict(runtime_sha="runtime", tool_schema_sha="tools")
    monkeypatch.setattr(pilot, "provenance", lambda: runtime)
    attempts = []

    async def runner(case, spec, folder, browser, config, args, *, harness, on_model_start, on_model_call, **kwargs):
        attempts.append((folder.name, args.max_requests, args.max_run_tokens))
        call = dict(request_number=1, status="completed", prompt_tokens=50, completion_tokens=10,
                    configuration_inputs=dict(guide=harness.id in {"composed", "guide"}, role=harness.id in {"composed", "role"}))
        on_model_start(call)
        if settled or len(attempts) != 6:
            on_model_call(call)
        if len(attempts) == 6:
            raise asyncio.CancelledError
        checks = dict.fromkeys(expected_check_names(case["acceptance"]), True)
        if case["id"] == "fix-mobile-layout":
            checks.update({"mobile/core/layout": False, "mobile/core/touch-targets": False})
        return dict(case=case["id"], mode="controlled", success=all(checks.values()), before_revision="same",
            after_revision="final", after=dict(evaluated=True, checks=checks), harness_sha=harness.sha256, **runtime,
            run_status="completed", model_responses=1, model_requests=1, model_calls=[call], usage_complete=True,
            usage=dict(prompt_tokens=50, completion_tokens=10), suite_sha=spec["sha256"], conditions_sha=digest(conditions(config, args)))

    monkeypatch.setattr(pilot, "run_case", runner)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(pilot.pilot(tmp_path, "browser", cfg, True))
    before = json.loads((tmp_path / "report.json").read_text("utf-8"))
    assert len(before["records"]) == 5 and before["delivery_effect"]["verdict"] == "证据不足"
    five = [tmp_path / r["evidence"] for r in before["records"]]
    journals = [p.with_name("calls.json").read_bytes() for p in five]
    final = asyncio.run(pilot.pilot(tmp_path, "browser", cfg, True, resume=True))
    assert [p.with_name("calls.json").read_bytes() for p in five] == journals
    assert final["records"][:5] == before["records"] and len(final["records"]) == len(final["expected"]) == 8
    assert len({(row["case"], row["arm"]) for row in final["records"]}) == 8
    mobile = final["records"][5]
    if settled:
        assert attempts[6] == ("fix-mobile-layout-1-candidate-attempt-2", 7, 79940)
        assert (mobile["requests"], mobile["total_tokens"]) == (2, 120)
        assert final["delivery_effect"]["verdict"] == "持平"
        assert final["pairs"][0]["candidate"]["failed_checks"] == ["mobile/core/layout", "mobile/core/touch-targets"]
    else:
        assert len(attempts) == 8 and attempts[6][0] == "extend-input-module-1-candidate"
        assert mobile["total_tokens"] is None and not mobile["observed"]
        assert final["delivery_effect"]["verdict"] == "证据不足"
    assert skill_trials.completed_trials(tmp_path, final, record_view=pilot.trial_summary) == final["records"]
    with pytest.raises(ValueError, match="计划"):
        asyncio.run(pilot.pilot(tmp_path, "browser", {**cfg, "model": "changed"}, True, resume=True))
    five[0].with_name("calls.json").write_text("[]", encoding="utf-8")
    with pytest.raises(ValueError, match="产物已改变"):
        asyncio.run(pilot.pilot(tmp_path, "browser", cfg, True, resume=True))
