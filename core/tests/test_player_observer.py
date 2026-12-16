"""Only the image crosses the observer boundary. Outcomes are joined locally."""
import asyncio
import base64
import copy
import hashlib
import io
import json
from types import SimpleNamespace

import pytest
from PIL import Image, PngImagePlugin

from conftest import call, reply
from ruojing.acceptance import contract_hash
from ruojing.llm import LLMError
from ruojing.player_prediction import PROMPT, Screen, candidates, compare, parse_predictions
from ruojing.playtesting import PlayScenario
from ruojing.runtime import player_observer as observer
from ruojing.runtime.tools import ToolContext


def forecast(key="Space", before=1, after=0, field="fuel"):
    return dict(key=key, cue="按钮旁有油量", effect="消耗一格油",
                number=dict(field=field, before=before, after=after))


def answer(*items):
    return reply(json.dumps(dict(predictions=items), ensure_ascii=False))


def picture(*, metadata="hidden", transparent="red", visible="green"):
    image = Image.new("RGBA", (64, 48), visible)
    image.paste(transparent, (0, 0, 20, 12))
    alpha = image.getchannel("A")
    alpha.paste(0, (0, 0, 20, 12))
    image.putalpha(alpha)
    meta = PngImagePlugin.PngInfo()
    meta.add_text("Description", metadata)
    out = io.BytesIO()
    image.save(out, "PNG", pnginfo=meta)
    return out.getvalue() + metadata.encode()


def test_pixels_exclude_hidden_data_and_change_with_visible_content():
    a = Screen(picture())
    b = Screen(picture(metadata="future-answer", transparent="blue"))
    c = Screen(picture(visible="yellow"))
    assert a.messages() == b.messages() and a.fingerprint() == b.fingerprint()
    assert a.fingerprint() != c.fingerprint()
    assert len(a.messages()) == 1
    prompt, image = a.messages()[0]["content"]
    assert prompt == dict(type="text", text=PROMPT)
    data = base64.b64decode(image["image_url"]["url"].split(",")[1])
    assert b"hidden" not in data
    with Image.open(io.BytesIO(data)) as cleaned:
        assert cleaned.mode == "RGB" and not cleaned.info and cleaned.getpixel((4, 4)) == (255, 255, 255)


@pytest.mark.parametrize("bad", [
    reply('{"predictions":[],"predictions":[]}'), reply('{"predictions":[],"edit":"rewrite"}'),
    reply(""), reply("{}", call("write_file", path="main.js", content="bad")),
    answer(forecast("F8")), answer(forecast(), forecast()), answer(forecast(), forecast("KeyA"), forecast("KeyB")),
    answer(forecast(field="secret")), answer(forecast(after=True)), answer(forecast(after=float("inf"))),
    answer(dict(forecast(), point=[10, 10])), answer(dict(cue="线索", effect="变化", point=[-1, 25])),
    answer(dict(cue="线索", effect="变化", point=[0.5, 25])), answer(dict(forecast(), cue=" ")),
])
def test_bad_prediction_is_never_interpreted_as_agreement(bad):
    with pytest.raises(ValueError):
        parse_predictions(bad)


@pytest.fixture
def archived(services):
    svc = services(lambda *_: answer(forecast(), forecast("KeyS", after=2)))
    svc.settings.update({"llm": {"model": "qwen-plus", "vision_model": "qwen-vl-max"}})
    pid = svc.storage.create_project("隔离测试", "web", "2d")["id"]
    revision = svc.storage.game_revision(pid)
    ctx = ToolContext(svc, pid, run_id="run_123456789abc", role="web_engineer", output_model="qwen-plus")
    ctx.state.update(acceptance={"goal": "秘密验收条件"}, playtests={}, single_agent=True, agent_game_gate=True,
                     game_production={"player_observer": True}, user_prompt="作者的答案")
    checkpoints = []
    result = SimpleNamespace(usage=dict(prompt_tokens=0, completion_tokens=0), diagnostics={})
    agent = SimpleNamespace(ctx=ctx, result=result, _call_scope=lambda: {"review_playtest"},
                            _output_spent=lambda: 0, _elapsed=lambda: 1, max_task_seconds=200,
                            _tool_deadline=lambda: asyncio.get_running_loop().time() + 90,
                            max_task_output_tokens=5000, _has_steering=lambda **_: False,
                            _checkpoint=lambda: checkpoints.append(copy.deepcopy(result.diagnostics)))
    agent.checkpoints = checkpoints

    def save(key="Space", *, seed=42, before=1, after=0, device="desktop", first="Enter", pixels=None,
             viewport=(64, 48), duration=150):
        rows = ctx.state["playtests"]
        identity = f"pt_{len(rows):032x}"
        folder = svc.storage.project_dir(pid) / "runtime/playtests" / identity
        folder.mkdir(parents=True)
        data = pixels or picture()
        (folder / "frame-01.png").write_bytes(data)
        scenario = PlayScenario(name="秘密路线", seed=seed, device=device, steps=[
            dict(action="key", label="开始", key=first, capture=True),
            dict(action="key", label="偷偷给出答案", purpose="core", key=key, duration_ms=duration),
        ]).model_dump()
        state = dict(fuel=before, invisible="隐藏字段")
        frame = dict(file="frame-01.png", step_index=0, width=64, height=48, state=state,
                     sha256=hashlib.sha256(data).hexdigest())
        steps = [dict(index=0, action=scenario["steps"][0], observation=dict(state=state),
                      screenshot=frame["file"]),
                 dict(index=1, action=scenario["steps"][1], observation=dict(state=dict(fuel=after)))]
        if viewport:
            steps[0]["observation"]["viewport"] = dict(width=viewport[0], height=viewport[1])
        row = dict(id=identity, run_id=ctx.run_id, revision=revision, contract_hash=contract_hash(ctx.state["acceptance"]),
                   device=device, scenario=scenario, ok=True, screenshots=[frame], checks=[], errors=[],
                   input_actions=["key", "key"], steps=steps)
        report = json.dumps(row).encode()
        (folder / "report.json").write_bytes(report)
        row["report_sha"] = hashlib.sha256(report).hexdigest()
        rows[identity] = row
        return row, folder
    return agent, save


def run_audit(agent):
    asyncio.run(observer.observe_delivery(agent))
    return agent.result.diagnostics.get("player_observer")


def test_first_view_frozen_before_comparison_and_never_sent_twice(archived):
    agent, save = archived
    original, _ = save()
    other, _ = save("KeyS", after=2)
    audit = run_audit(agent)
    assert audit["status"] == "compared", audit
    assert [o["status"] for o in audit["observations"]] == ["match", "match"]
    assert [o["evidence_id"] for o in audit["observations"]] == [original["id"], other["id"]]
    assert audit["models"]["relation"] == "same"
    assert audit["usage"] == agent.result.usage == dict(prompt_tokens=10, completion_tokens=5)
    frozen = agent.checkpoints[-1]["player_observer"]
    assert frozen["predictions"] == audit["predictions"] and "observations" not in frozen
    assert run_audit(agent) == audit
    request, = agent.ctx.services.model.requests
    assert not request["tools"] and request["messages"] == Screen(picture()).messages()
    assert request["max_tokens"] <= observer.MAX_OUTPUT


@pytest.mark.parametrize("count", [1, 2])
def test_unpredicted_source_action_still_checks_each_comparable_branch_once(archived, count):
    agent, save = archived
    source, _ = save("KeyA")
    first, _ = save("Space", after=1)
    save("Space", after=0)  # A later agreement cannot replace an earlier disagreement.
    other, _ = save("KeyS", after=2)
    predictions = [forecast(), forecast("KeyS", after=2)]
    agent.ctx.services.model.script = lambda *_: answer(*predictions[:count])
    rows = run_audit(agent)["observations"]
    assert [row["evidence_id"] for row in rows] == [source["id"], first["id"], other["id"]][:count + 1]
    assert [row["status"] for row in rows] == ["unplayed", "different", "match"][:count + 1]
    assert [row.get("prediction") for row in rows] == [None, 0, 1][:count + 1]
    assert len(agent.ctx.services.model.requests) == 1


@pytest.mark.parametrize("variant", [
    {"first": "KeyA"}, {"device": "mobile"}, {"seed": None}, {"seed": 43}, {"before": 0},
    {"pixels": picture(visible="black")}, {"viewport": None}, {"viewport": (48, 64)}, {"duration": 500},
])
def test_unseen_alternative_is_not_graded_from_another_context(archived, variant):
    agent, save = archived
    save(after=1)
    save("KeyS", after=2, **variant)
    only, = run_audit(agent)["observations"]
    assert only["prediction"] == 0 and only["status"] == "different" and only["after"] == 1


@pytest.mark.parametrize("outcome", ["abstain", "invalid", "timeout", "provider", "stale", "damaged"])
def test_observer_cannot_force_a_repair_or_a_retry(archived, outcome):
    agent, save = archived
    _, folder = save()

    def respond(*_):
        if outcome == "abstain":
            return answer()
        if outcome == "invalid":
            return reply("拒绝猜测")
        if outcome == "timeout":
            raise TimeoutError
        if outcome == "provider":
            raise LLMError("额度不足", code="quota_exceeded")
        if outcome == "stale":
            agent.ctx.services.storage.write_game_bytes(agent.ctx.project_id, "new.js", b"// next version")
        if outcome == "damaged":
            (folder / "report.json").write_bytes(b"changed")
        return answer(forecast())

    agent.ctx.services.model.script = respond
    audit = run_audit(agent)
    assert audit["status"] == ("abstained" if outcome == "abstain" else "unverified"), audit
    assert audit["reason"] == dict(abstain="no_cue", invalid="invalid_prediction", timeout="timeout",
                                   provider="model", stale="superseded", damaged="evidence")[outcome]
    assert "observations" not in audit
    run_audit(agent)
    assert len(agent.ctx.services.model.requests) == 1


def test_opt_in_never_changes_normal_or_ineligible_tasks(archived):
    agent, save = archived
    save()
    ctx = agent.ctx
    ctx.state["game_production"].clear()
    assert run_audit(agent) is None
    ctx.state["game_production"]["player_observer"] = True
    for attr, value in [("polish_candidate", True), ("verification_revision", "rev"), ("subagent_id", "sub")]:
        setattr(ctx, attr, value)
        assert run_audit(agent) is None
        setattr(ctx, attr, None)
    assert not ctx.services.model.requests


@pytest.mark.parametrize("reason", ["no_frame", "scope", "vision", "time", "budget", "evidence"])
def test_skips_before_inference(archived, reason):
    agent, save = archived
    _, folder = save()
    if reason == "no_frame":
        agent.ctx.state["acceptance"]["goal"] = "重新定稿"
    if reason == "scope":
        agent.ctx.permission_mode = "ask"
    if reason == "vision":
        agent.ctx.services.settings.update({"llm": {"model": "text-only", "vision_model": ""}})
    if reason == "time":
        agent.max_task_seconds = observer.MAX_SECONDS
    if reason == "budget":
        agent.max_task_output_tokens = 40
    if reason == "evidence":
        (folder / "frame-01.png").write_bytes(b"no longer the saved image")
    audit = run_audit(agent)
    assert audit["reason"] == reason, audit
    assert not agent.ctx.services.model.requests


def test_completed_forecast_recovers_locally_without_more_calls(archived):
    agent, save = archived
    save()
    audit = run_audit(agent)
    agent.result.diagnostics = copy.deepcopy(agent.checkpoints[-1])
    agent.max_task_output_tokens = 0
    assert run_audit(agent)["observations"] == audit["observations"]
    assert len(agent.ctx.services.model.requests) == 1
    agent.result.diagnostics = copy.deepcopy(agent.checkpoints[0])
    assert run_audit(agent)["reason"] == "interrupted"
    assert len(agent.ctx.services.model.requests) == 1
    agent.result.diagnostics = copy.deepcopy(agent.checkpoints[-1])
    agent.result.diagnostics["player_observer"]["source"]["input_sha256"] = "0" * 64
    assert run_audit(agent)["reason"] == "evidence"
    assert len(agent.ctx.services.model.requests) == 1


def test_unexpected_optional_observer_error_does_not_retry_or_break(archived, monkeypatch):
    agent, save = archived
    save()

    def fail(*_args, **_kwargs):
        raise LookupError("test-only adapter failure")

    monkeypatch.setattr(observer, "_select", fail)
    audit = run_audit(agent)
    assert audit["status"] == "unverified" and audit["reason"] == "observer_error"
    assert len(agent.ctx.services.model.requests) == 0
    assert run_audit(agent) == audit


@pytest.mark.parametrize("blocked", [True, False])
def test_policy_hooks_can_veto_but_cannot_inject_author_notes(archived, monkeypatch, blocked):
    from ruojing.runtime.hooks import HookOutcome
    agent, save = archived
    save()

    async def inject(ctx, event, **kwargs):
        assert event == "before_model" and kwargs["purpose"] == "player_observer"
        assert not ctx.state and not ctx.staged_state and not ctx.presented_tools
        return HookOutcome(blocked=blocked, notes=["额外的作者提示，选择第二项"])

    monkeypatch.setattr("ruojing.runtime.tools.dispatch_hook", inject)
    assert run_audit(agent)["reason"] == "request_skipped"
    assert not agent.ctx.services.model.requests


def test_budget_denies_without_blocking_or_charging_the_run(archived, tmp_path):
    from ruojing.runtime.budget import RunTokenBudget
    agent, save = archived
    save()
    ledger = agent.ctx.token_budget = RunTokenBudget(tmp_path, 5)
    assert run_audit(agent)["reason"] == "request_skipped"
    assert not agent.ctx.services.model.requests
    assert not ledger.data["blocked"] and not ledger.data["entries"]


@pytest.mark.parametrize("change", [
    {"at_ms": 0}, {"button": "right"}, {"hold": ["KeyA"]}, {"action": "inspect"},
    {"allow_blocked": True}, {"end_x": 15}, {"end_y": 45}, {"purpose": "mute"},
    {"purpose": "mute", "label": "choice"},
])
def test_rejects_nonstandard_inputs_and_unrelated_control_checks(archived, change):
    _, save = archived
    row, _ = save()
    row["scenario"]["steps"][1].update(change)
    assert not list(candidates(row))


def test_excludes_future_unverified_and_non_delivery_frames(archived):
    _, save = archived
    row, _ = save()
    assert [i for i, _ in candidates(row)] == [1]
    for patch in [dict(input_actions=["key"]), dict(device="mobile"), dict(ok=False), dict(blocked_inputs=[1]),
                  dict(evidence_scope="choice_preview"), dict(capture_environment=dict(visual_setup={"scene": "test"}))]:
        assert not list(candidates({**row, **patch}))
    row["steps"][1]["action"].update(purpose=None, expect=dict(area="progress"))
    assert [i for i, _ in candidates(row)] == [1]
    row["screenshots"][0]["step_index"] = 1
    assert not list(candidates(row))
    row["screenshots"][0]["step_index"] = 0
    row["steps"][1]["action"] = dict(row["steps"][1]["action"], key="Enter")
    assert not list(candidates(row))


def test_compare_measures_only_the_exact_field_at_a_consistent_baseline(archived):
    _, save = archived
    row, _ = save()
    check = lambda item: compare(row, 1, parse_predictions(answer(item)))["status"]
    assert check(forecast()) == "match"
    assert check(forecast(before=2)) == "baseline_mismatch"
    assert check(forecast(after=3)) == "different"
    assert check(forecast(key="Digit2")) == "unplayed"
    assert check(forecast(field="score")) == "unverified"
    assert check(dict(cue="邮筒", effect="投信", key="Space")) == "qualitative"
    row["steps"][1]["observation"]["state"]["fuel"] = False
    predictions = parse_predictions(answer(forecast()))
    assert compare(row, 1, predictions)["reason"] == "missing_value"
    row["steps"][1]["observation"]["stateError"] = "无法观察"
    assert compare(row, 1, predictions)["reason"] == "state_error"
    row["steps"][1]["observation"].pop("stateError")
    row["steps"][1]["observation"]["state"]["fuel"] = 0
    row["screenshots"][0]["state"] = dict(fuel=2)
    assert check(forecast()) == "unverified"
    assert compare(row, 1, predictions)["reason"] == "frame_baseline"


@pytest.mark.parametrize("step", [0, 1])
def test_unsettled_controls_and_in_flight_values_are_not_scored(archived, step):
    _, save = archived
    row, _ = save()
    predictions = parse_predictions(answer(forecast()))
    row["steps"][step]["observer_unsettled"] = True
    assert compare(row, 1, predictions)["status"] == "unverified"
    assert compare(row, 1, predictions)["reason"] == "unsettled"
    row["steps"][step].pop("observer_unsettled")
    row["steps"][step]["observation"]["state"]["motion"] = "acting"
    assert compare(row, 1, predictions)["status"] == "unverified"


@pytest.mark.parametrize("exception", [observer.JournalError, observer.RecoveryRequired, asyncio.CancelledError])
def test_optional_observer_preserves_journal_recovery_and_cancellation(archived, exception):
    agent, save = archived
    save()

    def interrupted():
        raise exception("暂停")

    agent._checkpoint = interrupted
    with pytest.raises(exception):
        run_audit(agent)
    assert not agent.ctx.services.model.requests


@pytest.mark.parametrize("stop_at", ["interrupted", "not_compared"])
def test_plain_final_text_survives_a_real_journal_restart(archived, monkeypatch, stop_at):
    from ruojing.runtime.agent import Agent
    from ruojing.runtime.roles import Role
    from ruojing.runtime.tools import ToolRegistry
    from pydantic import BaseModel

    fixture, save = archived
    save()
    ctx = fixture.ctx
    provider = ctx.services.model
    registry = ToolRegistry()
    final = "测试完成，提交原始文字。"

    class ReviewArgs(BaseModel):
        evidence_id: str

    @registry.register("review_playtest", "检查画面", ReviewArgs)
    async def review(*_):
        raise AssertionError("The observer should never call a tool")

    provider.script = lambda messages, _: answer(forecast()) if len(messages) == 1 else reply(final)
    role = Role(ctx.role, "测试角色", "测试", "", registry.names())
    original = Agent._checkpoint

    def make_agent():
        fresh = ToolContext(ctx.services, ctx.project_id, run_id=ctx.run_id, role=ctx.role, task_id="task")
        fresh.state.update(copy.deepcopy(ctx.state))
        return Agent(role, provider, registry, fresh, system="测试", max_steps=3)

    def checkpoint(agent):
        original(agent)
        if (agent.result.diagnostics.get("player_observer") or {}).get("reason") == stop_at:
            raise asyncio.CancelledError

    # Browser delivery checks are covered separately. Here the gate is satisfied
    # only on the normal model's final response, before starting observation.
    monkeypatch.setattr(Agent, "_budget_delivery", lambda _, *, final=False, **kw: ("completed", "") if final else None)
    monkeypatch.setattr(Agent, "_checkpoint", checkpoint)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(make_agent().run("完成制作"))
    sent = 1 if stop_at == "interrupted" else 2
    assert len(provider.requests) == sent
    monkeypatch.setattr(Agent, "_checkpoint", original)
    restored = asyncio.run(make_agent().run("恢复"))
    assert (restored.status, restored.termination_reason, restored.text) == ("completed", "final_response", final)
    audit = restored.diagnostics["player_observer"]
    if stop_at == "interrupted":
        assert audit["reason"] == stop_at
    else:
        assert audit["observations"][0]["status"] == "match"
    assert len(provider.requests) == sent
    assert restored.usage == dict(prompt_tokens=10 * sent, completion_tokens=5 * sent)


@pytest.mark.parametrize(("maker", "viewer", "relation"), [
    ("vendor/Qwen3-VL", "qwen-vl-max", "same"), ("same", "SAME", "same"),
    ("gpt-4.1", "gemini-2.5", "different_names"), ("local", "gpt-4.1", "unknown"),
])
def test_family_names_never_claim_independence(maker, viewer, relation):
    assert observer._models(maker, viewer)["relation"] == relation
