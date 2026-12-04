"""Contract tests for Harness editing, evaluation and manual release."""
import asyncio
import json
from types import SimpleNamespace

import pytest

from ruojing import benchmark, harnessdev
from ruojing.harness_archive import HarnessArchive
from ruojing.harness_benchmark import conditions, provenance
from ruojing.harness_patch import HarnessPatch, check_patches
from ruojing.llm import ChatResult, LLMError
from ruojing.runtime.budget import RunTokenBudget
from ruojing.runtime.harness import digest, load_harness
from ruojing.runtime.team import Team
from ruojing.services import Services


def patch(base, changes):
    return HarnessPatch(base_sha=base.sha256, hypothesis="Verify the changed behavior first.",
                        failure_category="tool_failure", changes=changes)


def test_patch_composition_preserves_identity_permissions_and_history(tmp_path):
    base = load_harness()
    role = base.content["roles"]["web_engineer"]
    before = role["prompt"].splitlines()[0]
    role_edit = patch(base, [dict(kind="role_section", role="web_engineer", before=before, after=before + " Review.")])
    budget_edit = patch(base, [dict(kind="stage_budget", ratios=dict(verification_reserve=.25, repair_reserve=.1)),
                               dict(kind="web_route", route="html")])
    candidate, validation = check_patches(base, [role_edit, budget_edit])
    assert validation["ok"], validation["issues"]
    assert candidate.sha256 != base.sha256
    assert candidate.content["roles"]["web_engineer"]["tools"] == role["tools"]
    assert candidate.content["web_route"] == "html"
    assert candidate.content["stage_budget"] == {"verification_reserve": .25, "repair_reserve": .1}
    with pytest.raises(ValueError, match="重叠"):
        check_patches(base, [role_edit, role_edit])
    with pytest.raises(ValueError, match="SHA"):
        check_patches(candidate, [role_edit])
    with pytest.raises(ValueError):
        patch(base, [dict(kind="role_section", role="web_engineer", before=before, after=before, tools=["shell"])])

    services = Services.create(tmp_path)
    pid = services.storage.create_project("test", "web", "2d")["id"]
    archive = HarnessArchive(services.storage, pid)
    archive.remember(base)
    archive.remember(candidate)
    assert set(archive.variants()) == {"default", base.sha256, candidate.sha256}
    assert archive.baseline(candidate.sha256).to_dict() == candidate.to_dict()


def test_total_and_proposal_budget_are_enforced_before_provider_requests(tmp_path, monkeypatch):
    hits = []

    async def model(self, messages, **kwargs):
        hits.append(kwargs["max_tokens"])
        return ChatResult(content="ok", usage={"prompt_tokens": 20, "completion_tokens": 10})

    monkeypatch.setattr(harnessdev.OpenAICompatible, "chat", model)
    ledger = RunTokenBudget(tmp_path, 4000)
    ledger.add_stage("test", 1500)
    provider = harnessdev.BudgetedModel({"model": "test", "max_tokens": 1000}, ledger, "test")
    messages = [{"role": "user", "content": "one"}]
    asyncio.run(provider.chat(messages))
    with pytest.raises(LLMError, match="预留"):
        asyncio.run(provider.chat(messages, max_tokens=2000))
    assert hits == [1000]
    assert harnessdev.evaluation_usage(ledger, "test")["used"] == 30
    assert RunTokenBudget(tmp_path, 4000).raw_used() == 30


def test_run_uses_the_selected_harness_route_and_stage_budget(tmp_path, monkeypatch):
    async def model(self, messages, tools=None, **kwargs):
        return ChatResult(content="已检查工程。", usage={"prompt_tokens": 20, "completion_tokens": 5})

    monkeypatch.setattr(harnessdev.OpenAICompatible, "chat", model)
    base = load_harness()
    changes = patch(base, [dict(kind="stage_budget", ratios=dict(verification_reserve=.25, repair_reserve=.1)),
                           dict(kind="web_route", route="html")])
    candidate, _ = check_patches(base, [changes])
    services = Services.create(tmp_path)
    pid = services.storage.create_project("test", "web", "2d")["id"]
    services.ensure_scaffold(pid)
    team = Team(services)

    async def run():
        active = team.start(pid, "检查现有代码", mode="agent", max_run_tokens=80000,
                            harness_id=candidate.id, harness_snapshot=candidate)
        try:
            await team.active[active["id"]]
        finally:
            await team.shutdown()
        return active

    active = asyncio.run(run())
    assert active["status"] == "completed"
    assert active["harness_sha"] == candidate.sha256 and active["production_route"] == "html"
    assert active["token_budget"]["verification_reserve"] == 20000
    assert active["token_budget"]["repair_reserve"] == 8000
    services.preview.close()


@pytest.mark.parametrize("regression", [False, True])
def test_proposal_evaluation_archive_and_manual_publication(tmp_path, monkeypatch, regression):
    services = Services.create(tmp_path / "data")
    pid = services.storage.create_project("test", "web", "2d")["id"]
    archive = HarnessArchive(services.storage, pid)
    base = load_harness()
    proposal = patch(base, [dict(kind="tool_guide", tool="edit_file",
                                instructions="Confirm the current entry point before editing.")])
    config = {"model": "fixture", "api_key": "test-private-key", "max_tokens": 10000, "temperature": .2}
    args = SimpleNamespace(project=pid, holdout=["add-pause"], pattern=None, browser="fixture-browser", currency="CNY",
        input_price=None, output_price=None, cached_input_price=None, dev_tokens=100000, max_run_tokens=300000,
        dev_requests=15, max_requests=30, timeout=120, proposal_tokens=1000000,
        loop_tokens=2000000, aa_report=tmp_path / "aa.json")
    spec = benchmark.suite()
    runtime = provenance()
    aa = dict(aa=True, mode="live", status="completed", suite=spec, runtime=runtime,
              harnesses={"baseline": {"harness_sha": base.sha256}}, expected=[{"case": "add-pause"}],
              conditions_sha=digest(conditions(config, harnessdev.trial_options(args))),
              harness_comparison=dict(identical_content=True, complete=True, usage_complete=True,
                                      assertion_effect=dict(complete=True, pair_spread=0, matched_pairs=1)))
    args.aa_report.write_text(json.dumps(aa), encoding="utf-8")
    facts = dict(project_id=pid, patterns=[
        dict(id="fp_test", role="web_engineer", category="tool_failure", occurrences=3, draft={"enabled": True},
             digest="pattern-sha", evidence=[dict(run_id="run_fixture", detail="Evidence text, test-private-key.")])])
    monkeypatch.setattr(harnessdev.failure_patterns, "analyze", lambda *_: facts)
    calls = []

    async def model(self, messages, **kwargs):
        assert messages[0]["content"] == harnessdev.PROPOSER
        data = json.loads(messages[1]["content"])
        assert "add-pause" not in messages[1]["content"]
        assert "test-private-key" not in messages[1]["content"]
        assert data["reference"]["category"] == "tool_failure"
        return ChatResult(content=proposal.model_dump_json(), usage={"prompt_tokens": 20, "completion_tokens": 5})

    async def simulated_trial(case, spec, folder, browser, config, options, knowledge, **kwargs):
        harness = kwargs["harness"]
        is_base = harness.sha256 == base.sha256
        calls.append((case["id"], is_base))
        assert (options.max_run_tokens == args.dev_tokens) == (case["id"] == "fix-restart")
        checks = dict.fromkeys(sorted(benchmark.expected_check_names(case["acceptance"])), True)
        if (regression and not is_base and case["id"] == "fix-restart") or (is_base and case["id"] == "add-pause"):
            checks[next(iter(checks))] = False
        tools = [{"function": {"name": "edit_file", "description": harness.tool_guides["edit_file"]["instructions"]}}]
        used = kwargs["observe_request"]([], tools)
        model_call = dict(request_number=1, status="completed", network_attempts=1, configuration_inputs=used)
        kwargs["on_model_start"](model_call)
        kwargs["on_model_call"](model_call)
        passed = all(checks.values())
        return dict(case=case["id"], kind=case["kind"], engine="web", mode="live", knowledge_mode=knowledge,
                    model="fixture", conditions_sha=digest(conditions(config, options)), suite_sha=spec["sha256"],
                    harness_id=harness.id, harness_sha=harness.sha256, **runtime,
                    before_revision="seed", before={"checks": {"core": True}}, after={"checks": checks, "passed": passed},
                    static={"ok": True}, run_status="completed", success=passed, model_responses=1, model_requests=1,
                    model_calls=[model_call], usage_complete=True, usage={"prompt_tokens": 20, "completion_tokens": 5},
                    elapsed_seconds=1)

    monkeypatch.setattr(harnessdev.OpenAICompatible, "chat", model)
    monkeypatch.setattr(benchmark, "run_case", simulated_trial)
    report = asyncio.run(harnessdev.evaluate(services, archive, base, config, args))
    assert archive.report(report["id"], finalized=True) == report
    assert calls[:4] == [("fix-restart", True), ("fix-restart", False), ("fix-restart", False), ("fix-restart", True)]
    assert report["usage"]["proposal"]["requests"] == 1
    assert report["candidate_sha"] in archive.variants()
    if regression:
        assert report["status"] == "development_rejected"
        assert len(calls) == 4
        with pytest.raises(ValueError, match="发布门禁"):
            harnessdev.publish(services, archive, report["id"])
    else:
        assert report["status"] == "awaiting_publication", report["stages"]["holdout"].get("verdict")
        assert calls[4:] == [("add-pause", i in {0, 3, 4}) for i in range(6)]
        saved = archive.baseline(report["candidate_sha"])
        assert not (services.settings.path.parent / "harnesses" / saved.id).exists()
        receipt = harnessdev.publish(services, archive, report["id"])
        assert services.load_harness(receipt["harness_id"]).sha256 == saved.sha256
        trial = archive.evaluation(report["id"]) / "holdout/add-pause-1-baseline/result.json"
        trial.write_text("{}", encoding="utf-8")
        with pytest.raises(ValueError, match="产物已改变"):
            harnessdev.publish(services, archive, report["id"])
    services.preview.close()
