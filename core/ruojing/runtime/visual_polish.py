"""One optional visual revision, never editing the accepted game during evaluation."""
import asyncio
import contextlib
import json
import uuid
from copy import deepcopy
from dataclasses import replace

from .. import run_staging, task_changes
from ..acceptance import contract_hash
from ..art_comparison import art_profile, compare_art, region_changed, region_objection, scored_items, style_concerns
from ..art_review import ART_RUBRIC, art_focus
from ..game_production import RUBRIC, device_rubrics, gameplay_rubric
from ..llm import parse_json
from ..playtest_polish import compare_trace, desktop_type_issue, mobile_type_issue, route_key
from ..playtesting import PlayScenario, scenario_key
from ..project_baselines import baseline_problems, replay_baseline
from .agent_delivery import verify_session_delivery
from .budget import OptionalRequestSkipped
from .rollout import JournalError, RecoveryRequired, saved_state
from .scene_polish import checked_patch, drawing_prompt, source_paths


NAMESPACE = "visual-polish"
TOOLS = {"read_file", "edit_file", "engine_validate", "engine_run", "play_game", "review_playtest"}
DEVICES = ("mobile", "desktop")


def _scores(reports):
    selected = device_rubrics(reports)
    scores = {}
    for row in reports:
        device = row["device"]
        if device in selected and selected[device] is (row.get("visual_review") or {}).get("production_rubric"):
            scores[device] = {name: item["score"] for name, item in scored_items(row).items()}
    return scores


def improved(before, after, target):
    for device in DEVICES:
        old, new = before.get(device, {}), after.get(device, {})
        if old.keys() != new.keys() or not RUBRIC.keys() <= old.keys():
            return False
        if any(new[key] not in range(1, 5 if key in ART_RUBRIC else 3) or new[key] < old[key] for key in old):
            return False
    device, key = target["device"], target["aspect"]
    return after[device][key] > before[device][key]


def _target(reports):
    rubrics = device_rubrics(reports)
    for device in DEVICES:
        for key in ("layout", "readability", "coherence", "feedback", "assets"):
            item = rubrics.get(device, {}).get(key)
            if item and item["score"] == 1:
                return dict(device=device, aspect=key, frame=item["frame"], region=item.get("region"), reason=item["reason"][:400])
    options = []
    for report in reports:
        review = report.get("visual_review") or {}
        if gameplay_rubric(report) and (focus := art_focus(review)):
            item = review["art_rubric"][focus["aspect"]]
            options.append(dict(device=report["device"], **focus, region=item["region"], reason=item["reason"]))
    return min(options, key=lambda item: (item["score"], item["device"] != "mobile"), default=None)


def _same_states(before, after):
    def trace(report):
        return json.dumps([report["initial"]["state"], *(step["observation"]["state"] for step in report["steps"])],
                          sort_keys=True, allow_nan=False)
    return trace(before) == trace(after)


def _reports(ctx, revision):
    from ..tools.playtest import verify_playtest_files

    checksum = contract_hash(ctx.state["acceptance"])
    entries = {scenario_key(row["scenario"]): row for row in ctx.state.get("playtests", {}).values()
               if row["revision"] == revision and row.get("run_id") == ctx.run_id and row.get("contract_hash") == checksum}
    return [verify_playtest_files(ctx.services.storage, ctx.project_id, entry) for entry in entries.values() if entry["ok"]]


def _budget_issue(agent, needed, *, paired_art):
    ctx = agent.ctx
    compare = bool((ctx.state.get("game_production") or {}).get("game_mind"))
    if agent.execution["step"] > agent.max_steps or agent.max_task_seconds - agent._elapsed() < 90 + 12 * needed:
        return "time_or_steps"
    if agent.max_task_output_tokens - agent._output_spent() < (13_000 if compare else 12_200):
        return "output_budget"
    if not ctx.token_budget and not paired_art:
        return "unmetered"
    budget = ctx.token_budget.snapshot() if ctx.token_budget else {}
    reserve = 56_000 if compare else 36_000
    for scope in (budget, budget.get("stages", {}).get(ctx.budget_stage_id, {})):
        if scope and (scope["blocked"] or scope["remaining"] < reserve):
            return "token_budget"
    if budget.get("raw_limit") and budget["raw_limit"] - budget["raw_used"] - budget["raw_reserved"] < reserve:
        return "token_budget"
    provider = ctx.services.model
    if isinstance(getattr(provider, "limit", None), int) and provider.limit - getattr(provider, "calls", 0) < (5 if compare else 3):
        return "request_budget"
    if (ctx.permission_mode == "ask" or not TOOLS.issubset(agent._call_scope())
            or ctx.tool_ceiling is not None and not TOOLS.issubset(ctx.tool_ceiling)):
        return "tool_scope"
    if (ctx.check_baselines and not (ctx.state.get("project_baselines") and ctx.publish_baselines)
            or agent.goal_loop or agent.execution.get("starter_walk") or ctx.verification_revision
            or ctx.services.storage.game_dir(ctx.project_id) != ctx.services.storage.published_game_dir(ctx.project_id)):
        return "additional_verification"
    return ""


def _no_layout_regression(before, after):
    def observations(report):
        yield report["initial"]
        for step in report["steps"]:
            yield step["observation"]

    # A narrower viewport may trigger an entirely different CSS breakpoint.
    narrow = before.get("narrow_layout") or {}
    if narrow.get("measured"):
        current = after.get("narrow_layout") or {}
        if (current.get("measured", 0) < narrow["measured"]
                or any(current.get(k) != narrow[k] for k in ("width", "height"))):
            return False
        unmatched = list(narrow.get("cropped", ()))
        for box in current.get("cropped", ()):
            if not box.get("id"):
                # Without an id, accept only an identical observation of the
                # same labelled control, including DOM position and geometry.
                if not box.get("label") or "index" not in box or box not in unmatched:
                    return False
                unmatched.remove(box)
                continue
            match = next((old for old in unmatched
                          if box["id"] == old.get("id") and box["tag"] == old["tag"]
                          and all(box.get(k, 0) <= old.get(k, 0) for k in ("left", "right", "top", "bottom"))), None)
            if match is None:
                return False
            unmatched.remove(match)

    # A reviewed change should not conceal measured controls or shrink text
    # below the legible size of that same frame. Older reports have no such sample.
    if before.get("device") == "desktop":
        measured = {s["step_index"]: s["desktop_type"] for s in after.get("screenshots", []) if "desktop_type" in s}
        for shot in before.get("screenshots", []):
            sample = shot.get("desktop_type") or {}
            if not sample.get("primary"):
                continue
            candidate = measured.get(shot["step_index"], {})
            if (candidate.get("sampled", 0) < sample["sampled"]
                    or candidate.get("primary", {}).get("px", 0) < min(18, sample["primary"]["px"])):
                return False
    for old, new in zip(observations(before), observations(after), strict=True):
        if new.get("overflow") or len(new.get("ui_overlaps", [])) > len(old.get("ui_overlaps", [])):
            return False
        for group in ("hud", "controls"):
            for previous, current in zip(old.get(group, []), new.get(group, []), strict=True):
                if not previous.get("visible"):
                    continue
                if (previous.get("id") != current.get("id") or not current.get("visible")
                        or current.get("clipped") and not previous.get("clipped")
                        or previous.get("interactable") and not current.get("interactable")):
                    return False
                if group == "controls" and before["device"] == "mobile" and previous.get("interactable"):
                    if any(current[axis] < min(44, previous[axis]) for axis in ("width", "height")):
                        return False
        if new.get("mobile_type", {}).get("sampled", 0) < old.get("mobile_type", {}).get("sampled", 0):
            return False
        for role in ("primary", "auxiliary"):
            previous = old.get("mobile_type", {}).get(role)
            if previous and new.get("mobile_type", {}).get(role, {}).get("px", 0) < previous["px"]:
                return False
    return True


def _frame_selection(previous, current):
    names = previous["visual_review"]["rubric_frames"]

    def origins(report):
        return [(shot["file"], shot.get("step_index"), shot.get("label"), bool(shot.get("sequence")))
                for shot in report["screenshots"] if shot["file"] in names]

    expected = origins(previous)
    if not names or [item[0] for item in expected] != names or expected != origins(current):
        raise OptionalRequestSkipped
    if len(names) == len(current["screenshots"]):
        return []
    if len(names) > 8:
        raise OptionalRequestSkipped
    return names


def _charge(agent, usage):
    for key in ("prompt_tokens", "completion_tokens"):
        agent.result.usage[key] += int(usage.get(key, 0) or 0)


async def _baselines(agent, ctx, revision):
    from ..tools.playtest import used_playtest_pages

    baselines = ctx.state.get("project_baselines", [])
    checks = {}
    replay = replace(ctx, verification_revision=revision, state={"used_playtest_pages": used_playtest_pages(ctx.state)})
    for baseline in baselines:
        ctx.check_pause()
        if agent._has_steering(interrupt_only=False):
            raise OptionalRequestSkipped
        checks[baseline["id"]] = await replay_baseline(replay, baseline)
        ctx.state["used_playtest_pages"] = used_playtest_pages(replay.state)
        if checks[baseline["id"]]["status"] != "passed":
            break
    trial = dict(id=ctx.run_id, project_baselines=baselines, baseline_results=checks)
    return None if baseline_problems(trial, revision) else checks


async def _evaluate(agent, ctx, reports, diag, paths):
    from ..tools.playtest import verify_playtest_files

    store, pid = ctx.services.storage, ctx.project_id
    artifacts = []

    async def call(tool, suffix, **args):
        ctx.check_pause()
        if agent._has_steering(interrupt_only=False):
            raise OptionalRequestSkipped
        key = f"routes:visual-polish:{diag['revision']}:{suffix}"
        scoped = replace(ctx, active_tool=tool, active_call_id=key, active_call_key=key)
        try:
            ok, output = await agent.registry.call(scoped, tool, args, agent._call_scope())
        except RecoveryRequired as error:
            if error.approval_target:
                raise OptionalRequestSkipped from error
            raise
        _charge(agent, output.usage)
        if not ok or output.uncertain:
            diag["failed_tool"] = tool
            raise OptionalRequestSkipped
        artifacts.extend(output.artifacts)
        return output.model_text if output.model_text is not None else output.text

    target = diag["target"]
    prompt, sources = await drawing_prompt(ctx, call, paths, target, reports)
    if agent._has_steering(interrupt_only=False):
        raise OptionalRequestSkipped
    async with ctx.lane("llm"):
        reply = await ctx.chat([dict(role="user", content=prompt)], role_purpose=agent.model_purpose,
                               max_tokens=1800, optional=True)
    _charge(agent, reply.usage)
    if reply.finish_reason in {"length", "content_filter"}:
        raise OptionalRequestSkipped
    response = parse_json(reply.content)
    if response.get("edits") == []:
        diag["reason"] = "no_proposed_edit"
        return
    edits, expected = await checked_patch(ctx, response, sources)
    diag["path"] = edits.path
    await call("edit_file", "edit", **edits.model_dump())
    if store.read_game_file(pid, edits.path) != expected:
        raise OptionalRequestSkipped
    revision = store.game_revision(pid)
    if revision == diag["revision"]:
        raise OptionalRequestSkipped
    diag["candidate"] = revision
    ctx.budget_phase = "verify"
    for action in ("engine_validate", "engine_run"):
        await call(action, action)
        if not ctx.state["engine_checks"][action.removeprefix("engine_")]["ok"]:
            raise OptionalRequestSkipped
    baselines = await _baselines(agent, ctx, revision)
    if baselines is None:
        diag["reason"] = "baseline_failed"
        return
    reviews = []
    target_pair = None
    for index, previous in enumerate(reports):
        await call("play_game", f"play:{index}", **previous["scenario"])
        entry = next(reversed(ctx.state["playtests"].values()))
        current = verify_playtest_files(store, pid, entry)
        if (current["revision"] != revision or compare_trace(previous, current)["status"] != "matched"
                or not _same_states(previous, current)
                or not _no_layout_regression(previous, current)):
            diag["reason"] = "route_or_layout_changed"
            return
        if gameplay_rubric(previous):
            reviews.append((entry, _frame_selection(previous, current), previous["visual_review"]["rubric_frames"]))
            if previous["device"] == target["device"]:
                target_pair = previous, current
    # Adoption always requires a higher target score AND visibly different
    # pixels there. The same veto can run before either paid candidate review.
    if target_pair and not await asyncio.to_thread(region_changed, store, pid, *target_pair, target):
        diag.update(reason="unverified_change", detail="原问题区域像素未变化，保留原版，未送审精修副本。",
                    skipped_reviews=len(reviews))
        return
    for entry, frames, expected in reviews:
        await call("review_playtest", "review:" + entry["id"], evidence_id=entry["id"], frame_files=frames,
                   focus=f"独立检查 {entry['device']} 最终局内帧的成品量表与美术五项。")
        if (entry.get("visual_review") or {}).get("rubric_frames") != expected:
            diag["reason"] = "unpaired_review"
            return
    run = dict(id=ctx.run_id, project_id=pid, acceptance=ctx.state["acceptance"], game_production=ctx.state["game_production"])
    verdict, _ = verify_session_delivery(ctx, run)
    current_reports = _reports(ctx, revision)
    diag["after"] = _scores(current_reports)
    if verdict != "completed" or store.game_revision(pid) != revision:
        diag["reason"] = "delivery_failed"
        return
    if not improved(diag["before"], diag["after"], target):
        diag["reason"] = "no_strict_improvement"
        return
    original = [row for row in reports if gameplay_rubric(row)]
    revised = [row for row in current_reports if gameplay_rubric(row)]
    if problem := await asyncio.to_thread(region_objection, store, pid, original, revised):
        diag.update(reason="unverified_change", detail=problem)
        return
    if any(style_concerns(row) for row in current_reports):
        diag["reason"] = "style_drift"
        return
    if (any(ART_RUBRIC.keys() <= scores.keys() for scores in diag["before"].values())
            or any(style_concerns(row) for row in reports)):
        comparison = compare_art(art_profile(original), art_profile(revised))
        if comparison["status"] != "preferred":
            diag.update(reason="unverified_change", detail=comparison["reason"])
            return
    if ctx.state["game_production"].get("game_mind"):
        from .mind_art_compare import prefer_candidate
        if not await prefer_candidate(agent, ctx, original, revised, diag):
            diag["reason"] = "blind_review_inconclusive"
            return
    return dict(artifacts=artifacts, baselines=baselines, path=edits.path,
                engine_checks=ctx.state["engine_checks"], playtests=ctx.state["playtests"])


def finish_publication(agent):
    pending = agent.execution.pop("visual_publication", None)
    if not pending:
        return
    ctx = agent.ctx
    diag = agent.result.diagnostics["visual_polish"]
    if ctx.services.storage.game_revision(ctx.project_id) == diag["candidate"]:
        ctx.state["engine_checks"] = pending["engine_checks"]
        ctx.state["playtests"].update(pending["playtests"])
        if pending["baselines"] and ctx.publish_baselines:
            ctx.publish_baselines(pending["baselines"])
        ctx.state["file_revisions"] = {}
        agent.result.artifacts.extend(path for path in pending["artifacts"] if path not in agent.result.artifacts)
        diag.update(status="adopted", reason="improved")
        ctx.emit("file.changed", {"path": pending.get("path") or pending["stylesheet"]})
        ctx.services.refresh_preview(ctx.project_id)
    agent._checkpoint()


async def polish_delivery(agent):
    from ..tools.playtest import PLAYTEST_PAGE_LIMIT, route_page_cost, used_playtest_pages

    ctx = agent.ctx
    policy = ctx.state.get("game_production") or {}
    if (not policy.get("delivery_polish") or "visual" not in policy.get("gates", ()) or not ctx.state.get("single_agent")
            or not ctx.state.get("agent_game_gate") or ctx.project["engine"] != "web" or "visual_polish" in agent.result.diagnostics):
        return
    store, pid = ctx.services.storage, ctx.project_id
    revision = store.game_revision(pid)
    diag = dict(status="skipped", revision=revision)
    agent.result.diagnostics["visual_polish"] = diag
    candidate_id = None
    try:
        reports = _reports(ctx, revision)
        diag["before"] = _scores(reports)
        target = _target(reports)
        if not target:
            diag["reason"] = "no_weak_item"
            return
        diag["target"] = target
        needed = sum(max(row.get("browser_runs", 1), route_page_cost(PlayScenario.model_validate(row["scenario"]), policy))
                     for row in reports)
        needed += len(ctx.state.get("project_baselines", []))
        spent = used_playtest_pages(ctx.state)
        diag.update(pages_needed=needed, pages_available=PLAYTEST_PAGE_LIMIT - spent)
        if needed + spent > PLAYTEST_PAGE_LIMIT:
            diag["reason"] = "page_budget"
            return
        paired_art = all(ART_RUBRIC.keys() <= diag["before"].get(device, {}).keys() for device in DEVICES)
        if problem := _budget_issue(agent, needed, paired_art=paired_art):
            diag["reason"] = problem
            return
        if (any(not route_key(row["scenario"]) for row in reports)
                or sorted(row["device"] for row in reports if gameplay_rubric(row)) != sorted(DEVICES)):
            diag["reason"] = "unpaired_evidence"
            return
        paths = source_paths(ctx, reports, target)
        if not paths:
            diag["reason"] = "no_eligible_source"
            return
        for row in reports:
            if (row.get("narrow_layout") or {}).get("cropped"):
                target.setdefault("narrow_layout", row["narrow_layout"])
            if issue := mobile_type_issue(row):
                target.setdefault("mobile_type", issue)
            if issue := desktop_type_issue(row):
                target.setdefault("desktop_type", issue)
        isolated = {**saved_state(ctx), "playtests": {}, "engine_checks": {}, "used_playtest_pages": spent}
        state = {**ctx.state, **deepcopy(isolated)}
        trial = replace(ctx, state=state, polish_candidate=True, budget_phase="build", checkpoint_champion=None,
                        deadline=agent._tool_deadline() - 5, active_tool="visual_polish", active_call_key="visual-polish:" + revision)
        candidate_id = uuid.uuid4().hex
        diag.update(status="retained", reason="candidate_incomplete")
        ctx.state["used_playtest_pages"] = spent + needed
        agent._checkpoint()
        try:
            game = run_staging.begin(store, pid, candidate_id, namespace=NAMESPACE)
            with store.use_game_dir(pid, game):
                if store.game_revision(pid) != revision:
                    return
                async with asyncio.timeout_at(trial.deadline):
                    pending = await _evaluate(agent, trial, reports, diag, paths)
                if pending is None or agent._has_steering(interrupt_only=False):
                    return
                manifest = run_staging.revision(store, pid, candidate_id, namespace=NAMESPACE)
                changes = run_staging.diff_summary(store, pid, candidate_id, namespace=NAMESPACE)
                if changes["changed"] != [pending["path"]] or store.game_revision(pid) != diag["candidate"]:
                    return
        finally:
            ctx.state["used_playtest_pages"] = used_playtest_pages(state)
            diag["pages_used"] = ctx.state["used_playtest_pages"] - spent
        ctx.check_pause()
        if store.game_revision(pid) != revision or agent._has_steering(interrupt_only=False):
            diag["reason"] = "superseded"
            return
        agent.execution["visual_publication"] = pending
        agent._checkpoint()
        writer = replace(ctx, active_tool="edit_file", active_call_key=trial.active_call_key)
        with task_changes.capture(lambda *args: task_changes.record_change(writer, *args)):
            run_staging.publish(store, pid, candidate_id, expected_revision=manifest, namespace=NAMESPACE)
    except (RecoveryRequired, JournalError):
        raise
    except (OptionalRequestSkipped, RuntimeError, ValueError, TypeError, KeyError, OSError, IndexError) as error:
        diag["reason"] = type(error).__name__
    finally:
        finish_publication(agent)
        if candidate_id:
            with contextlib.suppress(OSError, ValueError):
                run_staging.clear_candidate(store, pid, candidate_id, namespace=NAMESPACE)
