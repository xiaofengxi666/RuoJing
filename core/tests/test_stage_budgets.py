import asyncio
from types import SimpleNamespace

import pytest

from conftest import call, reply, tool_results
from ruojing.runtime.budget import RunBudgetPause, RunTokenBudget
from ruojing.runtime.rollout import RecoveryRequired
from ruojing.runtime.team import Team


@pytest.fixture(autouse=True)
def fixed_estimate(monkeypatch):
    monkeypatch.setattr("ruojing.runtime.budget.estimate_tokens", lambda *a, **kw: 100)


def test_run_and_stage_share_reservations_usage_and_cached_responses(tmp_path):
    calls = []
    async def chat(*args, **kwargs):
        calls.append(kwargs["max_tokens"])
        response = reply("ok")
        response.usage = dict(prompt_tokens=100, completion_tokens=300)
        return response
    async def scenario():
        budget = RunTokenBudget(tmp_path, 1000)
        budget.add_stage("style", 450)
        budget.add_stage("build", 600)
        provider = SimpleNamespace(chat=chat)
        await budget.chat(provider, [], identity="style-one", stage_id="style", max_tokens=700)
        assert calls == [350]
        with pytest.raises(RunBudgetPause) as error:
            await budget.chat(provider, [], identity="style-two", stage_id="style", max_tokens=700)
        assert error.value.budget["stage_id"] == "style"
        await budget.chat(provider, [], identity="build-one", stage_id="build", max_tokens=700)
        assert budget.snapshot()["used"] == 800  # Not double-counted across stage and run.
        assert budget.snapshot()["stages"]["style"]["used"] == 400
        restored = RunTokenBudget(tmp_path, 999999)
        restored.add_stage("style", 999999)
        assert restored.snapshot("style")["limit"] == 450
        restored.increase(1000, "style")
        with pytest.raises(RunBudgetPause) as error:
            await restored.chat(provider, [], identity="style-two", stage_id="style", max_tokens=700)
        assert "stage_id" not in error.value.budget and restored.data["blocked"]
        restored.increase(2000)
        await restored.chat(provider, [], identity="style-one", stage_id="style", max_tokens=700)
        assert len(calls) == 2  # Original stage response is replayed, with no charge.
        await restored.chat(provider, [], identity="style-two", stage_id="style", max_tokens=700)
        assert len(calls) == 3 and restored.snapshot("style")["used"] == 800
    asyncio.run(scenario())


def test_concurrent_stage_wait_does_not_overdraw_or_reset_after_crash(tmp_path):
    async def scenario():
        entered, release, waiting = asyncio.Event(), asyncio.Event(), asyncio.Event()
        requests = []
        async def chat(*args, **kwargs):
            requests.append(kwargs)
            entered.set()
            await release.wait()
            result = reply("missing usage")
            result.usage = {}
            return result
        budget = RunTokenBudget(tmp_path, 0)
        budget.add_stage("asset", 500)
        original = budget.condition.wait
        async def wait():
            waiting.set()
            return await original()
        budget.condition.wait = wait
        provider = SimpleNamespace(chat=chat)
        first = asyncio.create_task(budget.chat(provider, [], identity="one", stage_id="asset", max_tokens=400))
        await entered.wait()
        second = asyncio.create_task(budget.chat(provider, [], identity="two", stage_id="asset", max_tokens=400))
        await waiting.wait()
        assert budget.snapshot("asset")["reserved"] == 500 and len(requests) == 1
        release.set()
        await first
        with pytest.raises(RunBudgetPause):
            await second
        restored = RunTokenBudget(tmp_path, 0)
        assert restored.snapshot("asset")["estimated_tokens"] == 500
        assert restored.snapshot("asset")["used"] == restored.snapshot()["used"] == 500
    asyncio.run(scenario())


def test_stage_pause_api_contract_restart_and_resume_no_duplicate_writes(services):
    def script(messages, tools):
        return reply("done") if tool_results(messages) else reply("", call("write_file", path="stage.txt", content="once"))
    svc = services(script)
    pid = svc.storage.create_project("stage-budget", "web", "2d")["id"]
    async def scenario():
        team = Team(svc)
        run = team.start(pid, "阶段预算", mode="expert", role="designer")
        task = team._task("style", "designer", "风格", "写 stage.txt")
        task["max_stage_tokens"] = 1
        run.update(phase="tasks", tasks=[task])
        team._save(run)
        await team.active[run["id"]]
        assert run["status"] == "interrupted" and not svc.model.requests
        assert run["token_budget"]["stages"]["style"]["blocked"]
        restored = Team(svc)
        await restored.restore()
        with pytest.raises(RecoveryRequired):
            restored.resume(run["id"], max_run_tokens=100000)
        with pytest.raises(RecoveryRequired):
            restored.resume(run["id"], stage_tokens={"unknown": 1000})
        resumed = restored.resume(run["id"], stage_tokens={"style": 100000})
        await restored.active[run["id"]]
        assert resumed["status"] == "completed", resumed["error"]
        assert (svc.storage.game_dir(pid) / "stage.txt").read_text("utf-8") == "once"
        assert resumed["token_budget"]["stages"]["style"]["used"] > 0
        assert resumed["token_budget"]["limit"] == 0
    asyncio.run(scenario())


def test_controlled_phase_failure_cannot_escape_limit_through_replanning(services):
    svc = services(lambda *_: pytest.fail("must not replan a controlled graph"))
    pid = svc.storage.create_project("controlled", "web", "2d")["id"]
    task = Team._task("build", "web_engineer", "build", "build")
    task.update(status="incomplete", max_stage_tokens=100)
    run = dict(tasks=[task], project_id=pid)
    asyncio.run(Team(svc)._recover(run, svc.storage.get_project(pid)))


def test_stage_cli_and_validation():
    from pydantic import ValidationError
    from ruojing.cli import execute, parser
    from ruojing.submissions import ResumeIn
    sent = []
    execute(parser().parse_args(["resume", "r", "--stage-tokens", "style=1000", "--stage-tokens", "build=2000"]),
            SimpleNamespace(request=lambda *args: sent.append(args) or {}))
    assert sent[-1][2]["stage_tokens"] == {"style": 1000, "build": 2000}
    for invalid in (True, 0, 1.5, "1000", 100000001):
        with pytest.raises(ValidationError):
            ResumeIn(stage_tokens={"style": invalid})


PRICED = {"input": 2.0, "output": 8.0, "cache_read": 0.2, "currency": "CNY"}


def _visual_options(call):
    return dict(identity=["s", "tool", call, "id", "review_playtest"], role="agent",
                phase="verify", max_tokens=2000, review_eligible=lambda: True)


@pytest.mark.parametrize("weighted", [False, True])
def test_review_reserve_once_including_concurrency_replay_and_restart(tmp_path, monkeypatch, weighted):
    from ruojing.llm import LLMError

    monkeypatch.setattr("ruojing.runtime.budget.estimate_tokens", lambda *a, **kw: 400)

    async def scenario():
        ledger = RunTokenBudget(tmp_path, 10000, baseline=dict(prompt_tokens=8200), cost_weighted=weighted,
                                verification_reserve=.2, repair_reserve=.15)
        sent = []

        async def chat(*args, **kwargs):
            assert "review_eligible" not in kwargs
            sent.append(kwargs["max_tokens"])
            await asyncio.sleep(0)
            return reply("ok")

        provider = SimpleNamespace(chat=chat)
        outcomes = await asyncio.gather(*(ledger.chat(provider, [], **_visual_options(i)) for i in ("1", "2")),
                                        return_exceptions=True)
        assert isinstance(outcomes[1], LLMError) and outcomes[1].code == "build_budget"
        assert sent == [650] and ledger.data["entries"][0]["verified_review"]
        restored = RunTokenBudget(tmp_path, 10000)
        assert restored._phase_hold("verify", 40000, raw=True, verified_review=True) == 3000
        await restored.chat(provider, [], **_visual_options("1"))
        with pytest.raises(LLMError, match="验证阶段"):
            await restored.chat(provider, [], **_visual_options("3"))
        assert sent == [650] and len(restored.data["entries"]) == 1
        assert restored.snapshot()["phase_used"] == dict(build=0, repair=0, verify=15)
        assert not restored.data["blocked"] and restored.snapshot()["limit"] == 10000

    asyncio.run(scenario())


@pytest.mark.parametrize("reason", ["stage", "caller", "role", "unknown", "repair", "optional", "rejected", "half"])
def test_visual_review_guard_keeps_existing_limits(tmp_path, monkeypatch, reason):
    from ruojing.llm import LLMError
    from ruojing.runtime.budget import OptionalRequestSkipped

    monkeypatch.setattr("ruojing.runtime.budget.estimate_tokens", lambda *a, **kw: 900 if reason == "half" else 400)

    async def scenario():
        ledger = RunTokenBudget(tmp_path, 10000, baseline=dict(prompt_tokens=8200),
                                verification_reserve=.2, repair_reserve=.15)
        opts = _visual_options("1")
        if reason == "stage":
            ledger.add_stage("qa", 9000)
            opts["stage_id"] = "qa"
        elif reason == "caller":
            opts["identity"][-1] = "view_image"
        elif reason == "role":
            opts["role"] = "playtester"
        elif reason in ("unknown", "repair"):
            ledger.data["entries"].append(dict(key="prior", phase="repair" if reason == "repair" else "build",
                status="unknown" if reason == "unknown" else "completed", prompt_tokens=10, completion_tokens=10))
        elif reason == "optional":
            opts["optional"] = True
        elif reason == "rejected":
            opts["review_eligible"] = lambda: False
        with pytest.raises(OptionalRequestSkipped if reason == "optional" else LLMError):
            await ledger.chat(_cached_chat(0, 0, 0), [], **opts)
        assert all(not e.get("verified_review") for e in ledger.data["entries"])
        assert not ledger.data["blocked"]

    asyncio.run(scenario())


def test_priced_review_respects_raw_half_and_only_checks_evidence_on_shortage(tmp_path, monkeypatch):
    async def scenario():
        ledger = RunTokenBudget(tmp_path, 10000, cost_weighted=True, reference_price=PRICED,
                                verification_reserve=.2, repair_reserve=.15)
        rates = dict(PRICED, input=0, cache_read=0, output=0)
        monkeypatch.setattr("ruojing.runtime.budget.estimate_tokens", lambda *a, **kw: 100)
        opts = _visual_options("1")
        opts["review_eligible"] = lambda: pytest.fail("ordinary allowance sufficed")
        await ledger.chat(_cached_chat(35700, 100, 0), [], accounting=rates, **opts)
        assert not ledger.data["entries"][0].get("verified_review")
        await ledger.chat(_cached_chat(100, 1100, 0), [], accounting=rates, **_visual_options("2"))
        assert ledger.data["entries"][-1]["output_limit"] == 1100
        assert ledger.snapshot()["raw_used"] == 37000 and ledger.snapshot()["used"] == 0

    asyncio.run(scenario())


def _cached_chat(prompt, completion, cached):
    async def chat(*args, **kwargs):
        response = reply("ok")
        response.usage = dict(prompt_tokens=prompt, completion_tokens=completion,
                              prompt_tokens_details={"cached_tokens": cached})
        return response
    return SimpleNamespace(chat=chat)


def test_cost_weighted_ledger_charges_input_cache_and_output_at_model_prices(tmp_path):
    async def scenario():
        budget = RunTokenBudget(tmp_path, 10000, cost_weighted=True, reference_price=PRICED)
        await budget.chat(_cached_chat(1000, 100, 900), [], identity="one", accounting=PRICED, max_tokens=500)
        snap = budget.snapshot()
        assert snap["used"] == 100 + 90 + 4 * 100 and snap["raw_used"] == 1100 and snap["raw_limit"] == 40000
        assert (snap["uncached_input_tokens"], snap["cached_input_tokens"], snap["output_tokens"]) == (100, 900, 100)
        raw = RunTokenBudget(tmp_path / "raw", 10000)
        (tmp_path / "raw").mkdir(exist_ok=True)
        await raw.chat(_cached_chat(1000, 100, 900), [], identity="one", accounting=PRICED, max_tokens=500)
        assert raw.snapshot()["used"] == 1100
        restored = RunTokenBudget(tmp_path, 10000)  # Rules persist with the ledger.
        assert restored.snapshot()["used"] == 590
    (tmp_path / "raw").mkdir()
    asyncio.run(scenario())


def test_unpriced_cache_hits_fall_back_to_raw_tokens(tmp_path):
    async def scenario():
        budget = RunTokenBudget(tmp_path, 10000, cost_weighted=True, reference_price=PRICED)
        await budget.chat(_cached_chat(1000, 100, 900), [], identity="one", accounting=None, max_tokens=500)
        assert budget.snapshot()["used"] == 1100
    asyncio.run(scenario())


def test_raw_token_cap_still_pauses_cost_weighted_runs(tmp_path):
    async def scenario():
        budget = RunTokenBudget(tmp_path, 1000, cost_weighted=True, reference_price=PRICED)
        free = {**PRICED, "cache_read": 0.0, "output": PRICED["input"]}
        for index in range(4):
            await budget.chat(_cached_chat(1000, 0, 1000), [], identity=index, accounting=free, max_tokens=300)
        assert budget.snapshot()["used"] == 0 and budget.raw_used() == 4000
        with pytest.raises(RunBudgetPause):
            await budget.chat(_cached_chat(1000, 0, 1000), [], identity="over", accounting=free, max_tokens=300)
    asyncio.run(scenario())


def test_verification_reserve_stops_build_requests_but_admits_qa(tmp_path):
    from ruojing.llm import LLMError

    async def scenario():
        budget = RunTokenBudget(tmp_path, 1000, verification_reserve=0.4)
        provider = _cached_chat(100, 300, 0)
        await budget.chat(provider, [], identity="build-1", role="web_engineer", max_tokens=300)
        with pytest.raises(LLMError) as error:  # 600 left, 400 reserved, 356 needed.
            await budget.chat(provider, [], identity="build-2", role="web_engineer", max_tokens=300)
        assert error.value.code == "build_budget" and not budget.data["blocked"]
        await budget.chat(provider, [], identity="qa-1", role="qa", max_tokens=300)
        assert budget.snapshot()["used"] == 800 and budget.snapshot()["verification_reserve"] == 400
    asyncio.run(scenario())


def test_build_budget_stop_unlocks_verification_dependents():
    from ruojing.runtime.scheduler import dependency_satisfied

    assert dependency_satisfied({"status": "incomplete", "termination_reason": "build_budget"})
    assert not dependency_satisfied({"status": "incomplete", "termination_reason": "task_token_budget"})


def test_team_playtester_runs_after_engineer_stops_at_reserve(services):
    from ruojing.acceptance import fallback_contract

    def script(messages, tools):
        names = {spec["function"]["name"] for spec in tools}
        if "report_experience" in names:
            response = reply("", call("report_experience", passed=False, summary="需要完成玩法后复验",
                issues=[dict(severity="major", owner="human", detail="固定夹具没有可试玩入口，需确认制作成果")]))
        else:
            response = reply("", call("read_file", path="index.html"))
            response.usage = dict(prompt_tokens=2400, completion_tokens=100)
        return response

    svc = services(script)
    pid = svc.storage.create_project("verification-reserve", "web", "2d")["id"]

    async def scenario():
        team = Team(svc)
        run = team.start(pid, "检查项目", mode="team", max_run_tokens=4000)
        build = Team._task("build", "web_engineer", "制作", "修改工程")
        verify = Team._task("verify", "playtester", "验证", "检查当前工程", ["build"])
        run.update(phase="tasks", tasks=[build, verify], final_playtest_id="verify",
                   acceptance=fallback_contract("检查项目", "web"))
        team._save(run)
        await team.active[run["id"]]
        assert build["status"] == "incomplete" and build["termination_reason"] == "build_budget"
        assert verify["status"] == "completed" and verify["experience"]["passed"] is False
        assert run["token_budget"]["phase_used"]["verify"] > 0
        assert run["status"] == "incomplete" and run.get("pause_reason") is None

    asyncio.run(scenario())


def test_default_validation_hook_applies_only_to_native_agents():
    from ruojing.runtime.hooks import hooks
    from ruojing.runtime.harness import load_harness

    rules = load_harness().content["hooks"]
    rule = next(r for r in rules if r["handler"] == "require_validation")
    assert rule["options"] == {"native_only": True, "source_only": True} and "agent" in rule["roles"]
    ctx = SimpleNamespace(project_id="p", run_id="r", task_id="t", role="web_engineer", session_id="s",
                          active_call_id=None, emit=lambda *args, **kwargs: None)
    def run(**data):
        return asyncio.run(hooks.dispatch(rules, "before_finish", ctx, data)).blocked
    assert run(changed_files=["a.js"], validation_current=False, native=True)
    assert not run(changed_files=["README.md"], validation_current=False, native=True)
    assert not run(changed_files=["a.js"], validation_current=False)  # CLI runtime
    assert not run(changed_files=["a.js"], validation_current=True, native=True)


def test_phases_split_build_verify_and_repair_ceilings(tmp_path):
    from ruojing.llm import LLMError

    async def scenario():
        budget = RunTokenBudget(tmp_path, 2000, verification_reserve=0.2, repair_reserve=0.15)
        provider = _cached_chat(100, 1100, 0)
        await budget.chat(provider, [], identity="b1", role="agent", max_tokens=1200)
        with pytest.raises(LLMError) as error:  # 800 left, of which 700 are reserved.
            await budget.chat(provider, [], identity="b2", role="agent", max_tokens=300)
        assert error.value.code == "build_budget" and not budget.data["blocked"]
        verify = _cached_chat(100, 200, 0)
        await budget.chat(verify, [], identity="v1", role="agent", phase="verify", max_tokens=300)
        with pytest.raises(LLMError):  # 500 left, of which 300 are reserved for repair.
            await budget.chat(verify, [], identity="v2", role="agent", phase="verify", max_tokens=300)
        await budget.chat(verify, [], identity="r1", role="agent", phase="repair", max_tokens=300)
        snap = budget.snapshot()
        assert snap["phase_used"] == {"build": 1200, "verify": 300, "repair": 300}
        assert snap["repair_reserve"] == 300 and snap["verification_reserve"] == 400
        with pytest.raises(ValueError):
            await budget.chat(provider, [], identity="x", phase="polish", max_tokens=300)
    asyncio.run(scenario())


def test_early_review_is_not_held_twice_when_build_resumes(tmp_path, monkeypatch):
    from ruojing.llm import LLMError

    monkeypatch.setattr("ruojing.runtime.budget.estimate_tokens", lambda *args, **kwargs: 100)

    async def scenario():
        budget = RunTokenBudget(tmp_path, 2000, verification_reserve=.2, repair_reserve=.15)
        await budget.chat(_cached_chat(100, 800, 0), [], identity="build", phase="build", max_tokens=800)
        await budget.chat(_cached_chat(100, 200, 0), [], identity="review", phase="verify", max_tokens=200)
        await budget.chat(_cached_chat(100, 300, 0), [], identity="finish", phase="build", max_tokens=300)
        assert budget.snapshot()["phase_used"] == dict(build=1300, verify=300, repair=0)
        with pytest.raises(LLMError) as error:
            await budget.chat(_cached_chat(100, 1, 0), [], identity="extra", phase="build", max_tokens=1)
        assert error.value.code == "build_budget"
        assert budget._phase_hold("build", 2000, raw=True) == 400
        assert budget._phase_hold("verify", 2000) == 300
        budget.data["version"] = 1
        assert budget._phase_hold("build", 2000) == 700

    asyncio.run(scenario())


def test_admission_charges_expected_cache_hits_at_their_price(tmp_path, monkeypatch):
    monkeypatch.setattr("ruojing.runtime.budget.estimate_tokens", lambda *a, **kw: 2000)
    seen = []

    async def chat(*args, **kwargs):
        seen.append(kwargs["max_tokens"])
        response = reply("ok")
        response.usage = dict(prompt_tokens=2000, completion_tokens=10, prompt_tokens_details={"cached_tokens": 1800})
        return response

    async def scenario():
        budget = RunTokenBudget(tmp_path, 2600, cost_weighted=True, reference_price=PRICED)
        provider = SimpleNamespace(chat=chat)
        input_rates = {**PRICED, "output": PRICED["input"]}
        prefix = [{"role": "user", "content": "initial request"}]
        await budget.chat(provider, prefix, identity=["s1", "agent", 0], accounting=input_rates, max_tokens=500)
        # The same session and prefix qualify for the observed 1800 hits at a 0.1 weight.
        await budget.chat(provider, [*prefix, {"role": "assistant", "content": "ok"}],
                          identity=["s1", "agent", 1], accounting=input_rates, max_tokens=500)
        assert seen == [500, 500] and not budget.data["blocked"]
        # A replaced prefix is charged in full even in the same session.
        with pytest.raises(RunBudgetPause):
            await budget.chat(provider, [{"role": "user", "content": "another request"}],
                              identity=["s1", "agent", 2], accounting=input_rates, max_tokens=500)
    asyncio.run(scenario())


@pytest.mark.parametrize("weighted", [False, True])
def test_failed_route_repair_leaves_half_for_reverification_across_restart(tmp_path, weighted):
    from ruojing.llm import LLMError

    async def scenario():
        budget = RunTokenBudget(tmp_path, 10000, baseline=dict(prompt_tokens=7900), cost_weighted=weighted,
                                verification_reserve=.2, repair_reserve=.15)
        provider = _cached_chat(100, 900, 0)
        with pytest.raises(LLMError, match="修复阶段"):
            await budget.chat(provider, [], identity="ordinary", role="agent", phase="repair", max_tokens=900)
        await budget.chat(provider, [], identity="repair", role="agent", phase="repair", max_tokens=2000,
                          verified_repair=True)
        assert budget.data["entries"][0]["output_limit"] == 1000
        assert budget.data["entries"][0]["verified_repair"]
        restored = RunTokenBudget(tmp_path, 10000)
        assert restored._phase_hold("repair", 40000, raw=True, verified_repair=True) == 4000
        with pytest.raises(LLMError, match="修复阶段"):
            await restored.chat(provider, [], identity="again", role="agent", phase="repair", max_tokens=900,
                                verified_repair=True)
        assert restored.snapshot()["remaining"] == 1100 and not restored.data["blocked"]
        await restored.chat(_cached_chat(100, 400, 0), [], identity="verify", role="agent", phase="verify", max_tokens=400)
        assert restored.snapshot()["phase_used"] == dict(build=0, repair=1000, verify=500)
        assert restored.snapshot()["limit"] == 10000

    asyncio.run(scenario())


@pytest.mark.parametrize("reason", ["legacy", "stage", "build", "team", "spent"])
def test_checked_repair_cannot_relax_other_admissions(tmp_path, reason):
    from ruojing.llm import LLMError

    async def scenario():
        budget = RunTokenBudget(tmp_path, 10000, baseline=dict(prompt_tokens=7900),
                                verification_reserve=.2, repair_reserve=.15)
        if reason == "legacy":
            budget.data["version"] = 1
        if reason == "stage":
            budget.add_stage("editor", 10000)
        if reason == "spent":
            await budget.chat(_cached_chat(100, 1000, 0), [], identity="prior", role="agent", phase="verify", max_tokens=1000)
        with pytest.raises(LLMError) as error:
            await budget.chat(_cached_chat(100, 100, 0), [], identity="refused", verified_repair=True,
                              role="web_engineer" if reason == "team" else "agent", max_tokens=200,
                              phase="build" if reason == "build" else "repair", stage_id="editor" if reason == "stage" else None)
        assert error.value.code == "build_budget"
        assert len(budget.data["entries"]) == int(reason == "spent")

    asyncio.run(scenario())


def test_single_agent_preserves_verification_and_repairs_only_after_failure(services, monkeypatch):
    from ruojing.engines.base import BuildResult
    from ruojing.llm import ChatResult
    phases, tool_sets = [], []

    def script(messages, tools):
        names = {spec["function"]["name"] for spec in tools or ()}
        text = "\n".join(str(m.get("content", "")) for m in messages if m["role"] == "user")
        phase = "repair" if "进入修复阶段" in text else "verify" if "进入验证阶段" in text else "build"
        phases.append(phase)
        tool_sets.append(names)
        if phase == "verify":
            result = reply("", call("engine_validate")) if phases.count("verify") == 1 else reply("校验发现问题")
        elif phase == "repair":
            result = reply("已保留校验结果，待修复。")
        else:
            result = reply("", call("read_file", path=f"missing-{len(phases)}.txt"))
        return ChatResult(content=result.content, tool_calls=result.tool_calls,
                          usage={"prompt_tokens": 400, "completion_tokens": 100})

    svc = services(script)
    pid = svc.storage.create_project("phases", "web", "2d")["id"]

    async def fail_validation(*args, **kwargs):
        return BuildResult(False, "fixture failed validation")

    monkeypatch.setattr("ruojing.engines.web.WebEngine.validate", fail_validation)

    async def scenario():
        team = Team(svc)
        run = team.start(pid, "检查一下项目文件", mode="agent", max_run_tokens=4000)
        await team.active[run["id"]]
        return svc.storage.find_run(run["id"], include_events=False)

    run = asyncio.run(scenario())
    assert run.get("pause_reason") != "run_token_budget", run.get("error")
    assert phases[:5] == ["build"] * 5 and phases[5:] == ["verify", "verify", "repair"]
    verify_tools = tool_sets[phases.index("verify")]
    assert "engine_validate" in verify_tools and not verify_tools & {"write_file", "edit_file", "patch_files"}
    assert "write_file" in tool_sets[-1]
    assert run["token_budget"]["phase_used"]["verify"] > 0
