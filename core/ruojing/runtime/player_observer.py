"""One opt-in, read-only prediction after delivery. Never a QA vote or a repair request."""
import asyncio
import json
import re
from dataclasses import replace

from ..acceptance import contract_hash
from ..events import now
from ..model_policy import model_profile
from ..player_prediction import VERSION, Predictions, candidates, compare, parse_predictions, read_screen
from ..playtest_evidence import verified_attempts
from .budget import OptionalRequestSkipped
from .hooks import HookBlocked
from .permissions import evaluate
from .rollout import JournalError, RecoveryRequired

MAX_OUTPUT = 700
MAX_SECONDS = 30


def _family(model):
    # A name can suggest shared ancestry but cannot prove independent training.
    match = re.search(r"(?:^|[/._-])(claude|gpt|qwen|gemini|deepseek|glm|kimi|grok|minimax)(?=\d|[-._/]|$)",
                      model.casefold())
    return match[1] if match else None


def _models(maker, observer):
    a, b = _family(maker), _family(observer)
    same = maker and maker.casefold() == observer.casefold() or a and a == b
    return dict(maker=maker, observer=observer, maker_family=a, observer_family=b,
                relation="same" if same else "different_names" if a and b else "unknown")


def _reports(ctx, revision):
    checksum = contract_hash(ctx.state["acceptance"])
    entries = [row for key, row in ctx.state.get("playtests", {}).items()
               if row.get("id") == key and row.get("run_id") == ctx.run_id and row.get("revision") == revision
               and row.get("contract_hash") == checksum and not row.get("evidence_scope")]
    _, reports, invalid = verified_attempts(ctx.services.storage, ctx.project_id, entries)
    if invalid:
        raise ValueError("试玩证据失效")
    # Desktop first, then the archive order. Do not select by outcome.
    return sorted(reports, key=lambda r: r["device"] != "desktop")


def _select(ctx, revision):
    for report in _reports(ctx, revision):
        for index, shot in candidates(report):
            screen = read_screen(ctx.services.storage, ctx.project_id, report, shot)
            return screen, dict(evidence_id=report["id"], device=report["device"], step=index,
                                seed=report["scenario"].get("seed"), frame=shot["file"], sha256=shot["sha256"],
                                input_sha256=screen.fingerprint(),
                                report_sha=ctx.state["playtests"][report["id"]]["report_sha"])


def _context(report, index):
    # Same build, same device, same seeded input prefix and immediate pre-action state.
    prior = report["steps"][index - 1]["observation"] if index else report["initial"]
    viewport = prior.get("viewport") or {}
    if (not prior.get("state") or prior.get("stateError") or report["scenario"].get("seed") is None
            or any(type(viewport.get(axis)) is not int or viewport[axis] <= 0 for axis in ("width", "height"))):
        return None
    fields = ("action", "key", "button", "x", "y", "selector", "selector_index", "end_x", "end_y", "hold", "duration_ms")
    prefix = [([s["action"].get(k) for k in fields], s.get("input_point")) for s in report["steps"][:index]]
    duration = report["steps"][index]["action"]["duration_ms"]
    return json.dumps([report["device"], report["scenario"]["seed"], viewport, prefix, duration,
                       prior["state"]], sort_keys=True, allow_nan=False)


def _resolve(ctx, revision, source, forecast):
    reports = _reports(ctx, revision)
    original = next((r for r in reports if r["id"] == source["evidence_id"]), None)
    if not original or ctx.state["playtests"][original["id"]]["report_sha"] != source["report_sha"]:
        raise ValueError("预测对应的试玩记录已变化")
    index = source["step"]
    shot = next((s for i, s in candidates(original) if i == index), None)
    if (not shot or shot["file"] != source["frame"] or shot["sha256"] != source["sha256"]
            or original["device"] != source["device"] or original["scenario"].get("seed") != source["seed"]
            or read_screen(ctx.services.storage, ctx.project_id, original, shot).fingerprint() != source["input_sha256"]):
        raise ValueError("操作前画面与预测不符")
    first = compare(original, index, forecast)
    observed = [dict(first, evidence_id=original["id"])]
    pending = set(range(len(forecast.predictions)))
    pending.discard(first.get("prediction"))
    if not pending:
        return observed
    context = _context(original, index)
    if context is None:
        return observed
    # The source action need not be one the model predicted. Keep the first
    # comparable archive per predicted input, even if the numbers disagree.
    for report in reports:
        if report is original or report["device"] != original["device"]:
            continue
        for i, shot in candidates(report):
            if i != index or _context(report, i) != context:
                continue
            screen = read_screen(ctx.services.storage, ctx.project_id, report, shot)
            if screen.fingerprint() != source["input_sha256"]:
                continue
            other = compare(report, i, forecast)
            if other.get("prediction") in pending:
                pending.remove(other["prediction"])
                observed.append(dict(other, evidence_id=report["id"]))
                if not pending:
                    return observed
    return observed


def _skip_reason(agent, model, cfg):
    ctx = agent.ctx
    capability = (model_profile(model, cfg.get("model_limits", ())) or {}).get("vision")
    if not model or capability is False or not cfg.get("vision_model") and capability is not True:
        return "vision"
    if (ctx.permission_mode == "ask" or ctx.tool_ceiling is not None or ctx.review_runtime
            or "review_playtest" not in agent._call_scope()):
        return "scope"
    if agent.max_task_seconds - agent._elapsed() < MAX_SECONDS + 10:
        return "time"
    provider = ctx.services.model
    if (agent.max_task_output_tokens - agent._output_spent() < MAX_OUTPUT
            or isinstance(getattr(provider, "limit", None), int) and provider.limit <= getattr(provider, "calls", 0)):
        return "budget"
    return ""


def _changed(agent, revision):
    ctx = agent.ctx
    return (agent._has_steering(interrupt_only=False)
            or ctx.services.storage.game_revision(ctx.project_id) != revision)


async def _finish(agent, audit):
    """This branch can resume from the journal without another model request."""
    if _changed(agent, audit["revision"]):
        audit.update(reason="superseded")
        return
    if not audit["predictions"]:
        audit.update(status="abstained", reason="no_cue")
        return
    forecast = Predictions.model_validate({"predictions": audit["predictions"]})
    observed = await asyncio.to_thread(_resolve, agent.ctx, audit["revision"], audit["source"], forecast)
    if _changed(agent, audit["revision"]):
        audit.update(reason="superseded")
        return
    audit.pop("reason", None)
    audit.update(status="compared", observations=observed, compared_at=now())


async def observe_delivery(agent):
    ctx = agent.ctx
    if (not (ctx.state.get("game_production") or {}).get("player_observer")
            or not ctx.run_id or not ctx.state.get("single_agent") or not ctx.state.get("agent_game_gate")
            or ctx.project["engine"] != "web" or ctx.subagent_id or ctx.verification_revision or ctx.polish_candidate):
        return
    diagnostics = agent.result.diagnostics
    audit = diagnostics.get("player_observer")
    try:
        if audit is not None:
            if (audit.get("version") == VERSION and audit.get("status") == "unverified"
                    and audit.get("reason") == "not_compared"):
                await _finish(agent, audit)
            return
        audit = diagnostics["player_observer"] = dict(version=VERSION, status="skipped", channel="pixels")
        revision = ctx.services.storage.game_revision(ctx.project_id)
        audit.update(revision=revision)
        cfg = ctx.services.settings.section("llm")
        model = cfg.get("vision_model") or cfg.get("model") or ""
        if reason := _skip_reason(agent, model, cfg):
            audit["reason"] = reason
            return
        if not (selection := await asyncio.to_thread(_select, ctx, revision)):
            audit["reason"] = "no_frame"
            return
        screen, source = selection
        if _changed(agent, revision):
            audit["reason"] = "superseded"
            return
        if evaluate(ctx, "review_playtest", {"evidence_id": source["evidence_id"]}).action != "allow":
            audit["reason"] = "scope"
            return
        audit.update(source=source, models=_models(ctx.output_model or "", model))
        key = "player-observer:" + source["input_sha256"]
        reviewer = replace(ctx, active_tool="player_observer", active_call_id=key, active_call_key=key,
                           model_request_index=0, state={}, staged_state=None, presented_tools=frozenset(), presented_mcp=None,
                           visual_context=None, history_session=None)
        # A resume after an interrupted optional request must not send a second request.
        audit.update(status="unverified", reason="interrupted")
        agent._checkpoint()
        async with asyncio.timeout_at(min(agent._tool_deadline() - 3, asyncio.get_running_loop().time() + MAX_SECONDS)):
            async with reviewer.lane("llm"):
                reply = await reviewer.chat(screen.messages(), model=model, max_tokens=MAX_OUTPUT,
                                            optional=True, isolated_input=True)
        usage = audit["usage"] = {}
        for k in ("prompt_tokens", "completion_tokens"):
            value = reply.usage.get(k)
            if type(value) is int and value >= 0:
                agent.result.usage[k] += value
                usage[k] = value
        try:
            forecast = parse_predictions(reply)
        except (TypeError, ValueError, RecursionError):
            audit.update(reason="invalid_prediction")
            return
        # Freeze predictions in the task journal BEFORE joining with any outcome.
        audit.update(predicted_at=now(), predictions=[p.model_dump(exclude_none=True) for p in forecast.predictions])
        for item in audit["predictions"]:
            for field in ("cue", "effect"):
                item[field] = ctx.services.redact(item[field])
        audit.update(reason="not_compared")
        agent._checkpoint()
        await _finish(agent, audit)
    except (JournalError, RecoveryRequired):
        raise
    except (OptionalRequestSkipped, HookBlocked):
        audit.update(status="skipped", reason="request_skipped")
    except TimeoutError:
        audit.update(status="unverified", reason="timeout")
    except (KeyError, ValueError, TypeError, AttributeError, OSError, IndexError, OverflowError, RecursionError):
        audit.update(status="unverified", reason="evidence")
    except RuntimeError:
        audit.update(status="unverified", reason="model")
    except Exception:
        # This is optional instrumentation. Unexpected image/model adapter
        # failures must not turn a completed, independently verified game into
        # a failed delivery. Journal and recovery faults were re-raised above.
        audit.update(status="unverified", reason="observer_error")
