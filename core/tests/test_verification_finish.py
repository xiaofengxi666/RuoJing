"""A local verification refusal can offer one text reply, never a verdict."""
import asyncio
from copy import deepcopy
from types import SimpleNamespace

import pytest

from conftest import call, reply
from ruojing.llm import LLMError
from ruojing.runtime.budget import PhaseBudgetExceeded, RunTokenBudget
from ruojing.runtime.verification_finish import finish_messages


def test_verification_batch_only_executes_presented_tools_including_after_resume():
    from ruojing.runtime.tool_scope import ToolScope

    scope = SimpleNamespace(allowed_tools=["read_file", "play_game"], deferred_mcp=False,
                            _read_focus=ToolScope._read_focus)
    state = dict(budget_phase="verify", step=6)
    ToolScope.present(scope, [dict(function=dict(name="play_game"))], state)
    restored = deepcopy(state)
    assert ToolScope.call_scope(scope, scope.allowed_tools, restored) == ["play_game"]
    assert ToolScope.call_scope(scope, ["read_file"], restored) == []
    ToolScope.present(scope, [], restored)
    assert ToolScope.call_scope(scope, scope.allowed_tools, restored) == []
    restored["step"] += 1
    assert ToolScope.call_scope(scope, scope.allowed_tools, restored) == scope.allowed_tools


def test_short_view_preserves_history_failures_images_and_unconfirmed_reads():
    from test_verify_context import available, context, exchange, history

    messages = history()
    messages[2:2] = [
        *exchange("read_project", {}, "旧工程" * 500),
        *exchange("read_file", dict(path="bad"), "原样保留错误" * 80, ok=False),
        *exchange("read_file", dict(path="changed"), "原样保留变动" * 80),
    ]
    messages[7]["content"] += "!"
    messages += exchange("play_game", dict(device="desktop"), "实测记录")
    messages[-1]["_images"] = [dict(path="画面")]
    original = deepcopy(messages)
    view = finish_messages(messages, available(), context(), {"verification_finish": {"step": 3}})
    assert view[:2] == original[:2] and view[4:8] == original[4:8] and view[-4:] == original[-4:]
    assert all(word not in str(view) for word in ("旧工程", "旧版", "内容内容", "可用 read_file"))
    view[-1]["_images"].clear()
    assert messages == original


@pytest.mark.parametrize("interrupted", [False, True])
def test_one_handoff_survives_restart_without_recharging_or_reissuing(tmp_path, interrupted):
    sent = []

    async def chat(*args, **kwargs):
        sent.append(kwargs["max_tokens"])
        if interrupted:
            raise asyncio.CancelledError
        return reply("已有实测。")

    async def run():
        budget = RunTokenBudget(tmp_path, 5000, verification_reserve=.2, repair_reserve=.15)
        provider = SimpleNamespace(chat=chat)
        opts = dict(phase="verify", role="agent", identity=["session", "agent", 4, "task"],
                    max_tokens=1024, verification_finish=True)
        if interrupted:
            with pytest.raises(asyncio.CancelledError):
                await budget.chat(provider, [], **opts)
        else:
            await budget.chat(provider, [], **opts)
        restored = RunTokenBudget(tmp_path, 0)
        if not interrupted:
            assert (await restored.chat(provider, [], **opts)).content == "已有实测。"
            assert restored.snapshot()["used"] == 15
        else:
            assert restored.snapshot()["unknown_requests"] == 1
            with pytest.raises(LLMError, match="停止重复发送"):
                await restored.chat(provider, [], **opts)
        with pytest.raises(LLMError, match="停止重复发送"):
            await restored.chat(provider, [dict(role="user", content="已变化")], **opts)
        assert sent == [1024] and len(restored.data["entries"]) == 1

    asyncio.run(run())


def test_only_the_local_phase_refusal_has_a_phase(tmp_path, monkeypatch):
    async def run():
        budget = RunTokenBudget(tmp_path, 5000, verification_reserve=.2, repair_reserve=.15)
        monkeypatch.setattr("ruojing.runtime.budget.estimate_tokens", lambda *a, **kw: 4200)
        with pytest.raises(PhaseBudgetExceeded) as error:
            await budget.chat(None, [], phase="verify", identity="regular", max_tokens=300)
        assert error.value.code == "build_budget" and error.value.phase == "verify"
        assert not budget.data["entries"] and not budget.data["blocked"]

    asyncio.run(run())


def _after_play(monkeypatch, short_input=19000):
    # Hold the ledger just below the regular request after a real browser test.
    def cost(messages, tools, **kwargs):
        if not tools:
            return short_input
        played = any(c["function"]["name"] == "play_game" for m in messages for c in m.get("tool_calls") or ())
        return 21000 if played else 1000

    monkeypatch.setattr("ruojing.runtime.budget.estimate_tokens", cost)


@pytest.mark.parametrize("case", ["ok", "missing_mobile", "too_large", "empty", "length", "tool"])
def test_handoff_still_requires_complete_text_and_both_current_devices(services, monkeypatch, case):
    from test_free_delivery import GAME, route, run_game

    _after_play(monkeypatch, 21000 if case == "too_large" else 19000)
    turns = []

    def script(messages, tools):
        turns.append(tools)
        if len(turns) == 1:
            result = reply("", call("write_file", path="src/main.js", content=GAME),
                           call("write_file", path="style.css", content="button{margin:30px;padding:25px}"))
            result.usage = dict(prompt_tokens=4800, completion_tokens=60100)
            return result
        if len(turns) == 2:
            return reply("", route("desktop")) if case == "missing_mobile" else reply("", route("desktop"), route("mobile"))
        assert not tools and "简短交稿" in messages[-1]["content"]
        if case == "tool":
            return reply("完成", call("write_file", path="src/main.js", content="wrong"))
        result = reply("" if case == "empty" else "已试玩点灯与重开。")
        result.finish_reason = "length" if case == "length" else "stop"
        return result

    service = services(script)
    service.settings.update(dict(llm=dict(model="deepseek-v4.1-flash-1017", vision_model="", max_tokens=65536,
                                          base_url="https://api.modelarts-maas.com/v2"),
                                 agent=dict(budget_cost_weighted=False)))
    run = run_game(service, max_run_tokens=100000, generation_options=dict(image=False, model3d=False))
    task, = run["tasks"]
    diag = task["diagnostics"]
    assert service.storage.read_game_file(run["project_id"], "src/main.js") == GAME
    assert run["token_budget"]["phase_used"]["repair"] == 0
    assert len(turns) == (2 if case in {"missing_mobile", "too_large"} else 3), (task.get("error"), diag)
    assert ("verification_finish" in diag) == (case != "missing_mobile")
    if len(turns) == 3:
        short = service.model.requests[-1]
        assert short["reasoning_effort"] == "off" and short["max_tokens"] == 1085
    if case == "ok":
        assert run["status"] == "completed" and task["termination_reason"] == "verified_delivery"
        candidate, = diag["candidates"]
        assert candidate["revision"] == diag["verification_finish"]["revision"]
        assert candidate["delivery_eligible"] and len(candidate["evidence"]) == 2
    else:
        assert run["status"] == "incomplete" and not diag.get("candidates")
        assert task["termination_reason"] == ("build_budget" if len(turns) == 2 else "verification_finish")


@pytest.mark.parametrize("case", ["ok", "missing_review", "changed"])
def test_existing_game_requires_the_increment_gate_before_and_after_handoff(services, monkeypatch, case):
    from test_candidate_review import edit, execute, start_route

    _after_play(monkeypatch)
    controls, turns = {}, []
    change = edit(">开始</button>", ">出发</button>")
    change.usage = dict(prompt_tokens=4800, completion_tokens=60100)
    actions = iter([reply("", call("read_file", path="index.html")), change,
                    reply("", call("engine_validate"), call("engine_run")), start_route()])

    def script(messages, tools):
        turns.append(tools)
        if tools:
            return next(actions)
        assert "简短交稿" in messages[-1]["content"]
        if case == "changed":
            entry = service.storage.game_dir(controls["pid"]) / "index.html"
            entry.write_bytes(entry.read_bytes() + b"\n<!-- another edit -->")
        return reply("已实测开局。")

    service = services(script)
    service.settings.update(dict(llm=dict(model="deepseek-flash", vision_model="", max_tokens=65536),
                                 agent=dict(budget_cost_weighted=False)))
    run = execute(service, "修复桌面开始游戏的操作逻辑", stage="deliver", controls=controls, max_run_tokens=100000,
                  require_visual_review=case == "missing_review")
    task, = run["tasks"]
    diag = task["diagnostics"]
    assert run["maker_plan"]["scope"] == "iteration" and not run.get("agent_game_gate")
    assert len(turns) == (4 if case == "missing_review" else 5), (task.get("error"), diag)
    assert ("verification_finish" in diag) == (case != "missing_review")
    assert run["token_budget"]["phase_used"]["repair"] == 0
    if case == "ok":
        assert run["status"] == "completed" and task["termination_reason"] == "verified_delivery"
        assert diag["candidates"][0]["evidence"] == task["experience"]["evidence_ids"]
    else:
        assert run["status"] == "incomplete" and not diag.get("candidates")
