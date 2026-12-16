"""A version-bound handoff from the maker to checks, review and the same maker."""
from ..acceptance import contract_hash
from ..playtest_evidence import failure_kind, verified_attempts
from ..playtesting import is_controlled_visual
from ..project_baselines import baseline_problems, current_result, verified_replay
from .evolution import capture_checkpoint_snapshot
from .free_delivery import _call, _current, _routes, review_routes, smoke
from .review_findings import collect_findings, reviewable_failures
from .target_evidence import assess_targets, target_report


MAX_REPAIRS = 2
MAX_CANDIDATES = 1 + MAX_REPAIRS


def offer_final_recheck(agent, detail):
    """One evidence-only resubmission, without granting time, tokens or a fourth version."""
    from ..tools.playtest import PLAYTEST_PAGE_LIMIT, used_playtest_pages
    from .free_delivery import feedback

    state, ctx = agent.execution, agent.ctx
    candidate = agent.result.diagnostics["candidates"][-1]
    blockers = [f for f in candidate.get("findings", ()) if f["level"] != "P2"]
    if (candidate.get("round") != MAX_CANDIDATES or not blockers or any(f["level"] != "unverified" for f in blockers)
            or candidate.get("final_recheck") or state.get("route_budget_exhausted")
            or state["step"] > agent.max_steps or not _current(agent, candidate["revision"])
            or candidate["contract_hash"] != contract_hash(ctx.state["acceptance"])
            or (any(f["area"] in {"target", "baseline", "production_input"} for f in blockers)
                and used_playtest_pages(ctx.state) >= PLAYTEST_PAGE_LIMIT)):
        return False
    agent._check_budget()
    candidate["final_recheck"] = True
    state["candidate_recheck"] = candidate["revision"]
    feedback(agent, "本版已用完修复额度，仅可对同一快照补测一次。请补齐以下证据后提交，不改工程。\n" + detail)
    agent._checkpoint()
    return True


def freeze(agent):
    """A resubmission for missing evidence can reuse its snapshot, never another version's verdict."""
    ctx, state = agent.ctx, agent.execution
    revision = ctx.services.storage.game_revision(ctx.project_id)
    checksum = contract_hash(ctx.state["acceptance"])
    rounds = agent.result.diagnostics.setdefault("candidates", [])
    if state.get("candidate_recheck") and (state["candidate_recheck"] != revision or not rounds
            or rounds[-1]["contract_hash"] != checksum or rounds[-1]["revision"] != revision):
        return "补测期间工程或要求发生变化，已停止沿用旧版结果。"
    if rounds and (rounds[-1]["revision"], rounds[-1]["contract_hash"]) == (revision, checksum):
        current = rounds[-1]
    else:
        number = sum(c["contract_hash"] == checksum for c in rounds) + 1
        if number > MAX_CANDIDATES:
            return "已用完三版验收额度，保留最后的检查记录，未确认交付。"
        identity = "candidate_" + revision
        try:
            capture_checkpoint_snapshot(ctx.services.storage, ctx.project_id, ctx.run_id, identity,
                                        expected_revision=revision)
        except (OSError, ValueError) as error:
            return "保存候选版本失败，请核对工程后重试。" + str(error)[:240]
        current = dict(revision=revision, contract_hash=checksum, snapshot=identity, round=number,
                       repairs=number - 1, rechecks=0)
        rounds.append(current)
    current.update(status="checking", step=state["step"], delivery_eligible=False)
    state["candidate_revision"] = revision
    return ""


def confirm_snapshot(agent):
    """Freeze at submission. Recheck on resume and at the end of both branches."""
    state, result, ctx = agent.execution, agent.result, agent.ctx
    if not state.get("candidate_revision"):
        if error := freeze(agent):
            result.status, result.termination_reason, result.text = "incomplete", "candidate_snapshot", error
            return False
    candidate = result.diagnostics["candidates"][-1]
    if (candidate["revision"] != ctx.services.storage.game_revision(ctx.project_id)
            or candidate["contract_hash"] != contract_hash(ctx.state["acceptance"])):
        candidate.update(status="stale")
        result.status, result.termination_reason = "incomplete", "stale_candidate"
        result.text = "验收期间工程或需求已改变，旧结果已失效。"
        return False
    return True


def blocker_signature(candidate, fallback):
    """Fresh report names or different frame IDs alone do not count as repair progress."""
    return [[f["area"], f["level"], f["detail"]] for f in candidate.get("findings", ())
            if f["level"] != "P2"] or fallback


def _baseline_receipts(data, revision):
    receipts = {}
    for baseline in data.get("project_baselines", ()):
        result = current_result(data, baseline, revision)
        receipts[baseline["id"]] = dict(revision=baseline["revision"], evidence_id=result.get("evidence_id"),
                                        report_sha=result.get("report_sha"))
    return receipts


def completed_candidate(storage, run, task, revision, evidence):
    """One publication rule for the session, history, preview and export."""
    rounds = task.get("diagnostics", {}).get("candidates", ())
    last = rounds[-1] if rounds else {}
    if (last.get("status") != "completed" or last.get("revision") != revision
            or last.get("contract_hash") != contract_hash(run["acceptance"])
            or not evidence or last.get("evidence") != [e.get("id") for e in evidence]
            or any(e.get("revision") != revision or e.get("run_id") != run["id"]
                   or e.get("contract_hash") != last["contract_hash"] for e in evidence)
            or set(last["evidence"]).intersection(run.get("retired_playtests", ()))
            or any(f.get("level") != "P2" for f in last.get("findings", ()))
            or baseline_problems(run, revision)):
        return False
    # Older accepted runs did not keep the assessment log. Their original
    # frozen version, requirements and evidence must still match above.
    if "assessments" not in last and "delivery_eligible" not in last:
        return True
    attempts = last.get("assessments")
    if (not last.get("delivery_eligible") or not attempts or attempts[-1].get("status") != "completed"
            or attempts[-1].get("evidence") != last["evidence"]
            or last.get("snapshot") != "candidate_" + revision
            or last.get("baselines") != _baseline_receipts(run, revision)):
        return False
    for baseline in run.get("project_baselines", ()):
        if not (verified_replay(storage, run, baseline, revision) or {}).get("ok"):
            return False
    return True


def finish(agent, status, detail):
    if not confirm_snapshot(agent):
        return False
    agent.execution.pop("candidate_revision")
    candidate = agent.result.diagnostics["candidates"][-1]
    attempts = candidate.setdefault("assessments", [])
    attempts.append(dict(step=candidate["step"], status=status, evidence=list(candidate.get("evidence", ())),
                         levels=[item["level"] for item in candidate.get("findings", ())]))
    ctx = agent.ctx
    candidate["baselines"] = _baseline_receipts(dict(ctx.state, id=ctx.run_id), candidate["revision"])
    candidate.update(status=status, detail=agent.ctx.services.redact(detail)[:1200],
                     rechecks=len(attempts) - 1, delivery_eligible=status == "completed")
    return True


def _reports(storage, pid, run_id, revision, checksum, entries):
    return verified_attempts(storage, pid, (
        row for row in entries if row.get("run_id") == run_id and row.get("contract_hash") == checksum
        and row.get("revision") == revision and not row.get("evidence_scope") and not is_controlled_visual(row)
        and row.get("scenario", {}).get("entry") == "index.html" and not row.get("scenario", {}).get("standalone")))


def _outside_rename(storage, run, plan):
    from os.path import commonprefix

    pid = run["project_id"]
    base = storage.history.get(pid, run["base_version_id"])["files"]
    current = set(storage.revision_files(pid, authoring_only=True))
    changed = current.symmetric_difference(base)
    old, new = plan["replace_only"].encode(), plan["label"].encode()
    for path in current.intersection(base):
        entry = base[path]
        if storage.game_file_digest(pid, path)[0] == entry["hash"]:
            continue
        before = storage.history.blob(pid, entry)
        after, _ = storage.read_game_bytes_snapshot(pid, path)
        # Permit one substitution or the same substitution throughout the file
        # (for example, a button and its accessible name).
        offset = len(commonprefix((before, after))) - len(commonprefix((old, new)))
        if b"\0" not in before and (before.replace(old, new) == after or (
                offset >= 0 and before.startswith(old, offset)
                and before[:offset] + new + before[offset + len(old):] == after)):
            continue
        changed.add(path)
    return sorted(changed)


def verdict(storage, run, task, revision):
    """Recompute at publication too. A summary or cached score cannot confer a pass."""
    plan, contract = run["maker_plan"], run["acceptance"]
    checksum = contract_hash(contract)
    checks = task.get("engine_checks", {})
    entries = (e for e in task.get("playtests", ()) if e["id"] not in run.get("retired_playtests", ()))
    records, reports, invalid = _reports(storage, run["project_id"], run["id"], revision, checksum, entries)
    findings = collect_findings(checks, reports, invalid, revision, require_visual=plan["require_visual"],
                                run=run, storage=storage)
    add = findings.add
    if plan.get("replace_only"):
        try:
            for path in _outside_rename(storage, run, plan)[:5]:
                add("target", "P1", "存在指定文字替换以外的修改", path)
        except (OSError, KeyError, ValueError):
            add("target", "unverified", "无法核对改字前的工程快照")
    _, missing_reviews = assess_targets(plan, reports, findings)
    if storage.game_revision(run["project_id"]) != revision:
        add("target", "unverified", "检查期间工程已改变，旧版结果已失效。")
    ordered = findings.ordered()
    blocks = [f for f in ordered if f["level"] != "P2"]

    def line(item):
        label = "待补测" if item["level"] == "unverified" else item["level"]
        detail = item["detail"] + ("，画面观察：" + item["corroboration"] if item.get("corroboration") else "")
        return f'{label} {detail}' + (" [" + "、".join(item["evidence"][:2]) + "]" if item["evidence"] else "")

    rows = []
    for criterion in contract["criteria"]:
        areas = {criterion["id"]}
        if criterion["id"] == "target":
            areas.add("baseline")
        if criterion["id"] == "target" and not plan["require_visual"]:
            areas.add("visual")
        status, defects = findings.criterion(areas)
        evidence = [row["report_url"] for row in records] if "target" in areas or "visual" in areas else [criterion["method"]]
        rows.append({**criterion, "revision": revision, "status": status, "evidence": evidence,
                     "detail": "；".join(line(f) for f in defects)[:1200] or criterion["description"]})
    summary = "；".join(line(f) for f in blocks[:4]) or "本轮工程检查与目标范围的试玩已通过。"
    if missing_reviews and not plan["require_visual"]:
        summary += " 以下设备未获独立视觉复核：" + "、".join(missing_reviews) + "。"
    issues = [dict(severity="blocker" if f["level"] == "P0" else "major", owner="web_engineer", detail=line(f))
              for f in blocks if f["level"] != "unverified"]
    common = dict(kind="runtime", revision=revision, contract_hash=checksum)
    task["qa"] = dict(**common, passed=not blocks, summary=summary, checks=checks, issues=issues,
                      acceptance_results=rows, findings=ordered)
    task["experience"] = dict(**common, passed=bool(records) and not any(f["area"] in {"target", "visual", "baseline"} for f in blocks),
                              summary=summary, evidence=records, evidence_ids=[e["id"] for e in records],
                              issues=[], suggestions=list(dict.fromkeys(f["detail"] for f in ordered if f["level"] == "P2")),
                              unverified=[line(f) for f in blocks if f["level"] == "unverified"])
    return ("incomplete" if blocks else "completed", summary), ordered


def verify_increment(storage, run, task):
    """A changed artifact must have passed this task's own frozen confirmation."""
    revision = storage.game_revision(run["project_id"])
    rounds = task.get("diagnostics", {}).get("candidates", [])
    if not rounds:
        return "incomplete", "修改后的工程尚未提交验收。"
    last = rounds[-1]
    if last["revision"] != revision or last["contract_hash"] != contract_hash(run["acceptance"]):
        return "incomplete", "候选版本或验收要求已改变，请重新验证。"
    decision, _ = verdict(storage, run, task, revision)
    run.update(final_qa_id=task["id"], final_playtest_id=task["id"])
    if decision[0] == "completed" and not completed_candidate(storage, run, task, revision, task["experience"]["evidence"]):
        task["qa"].update(passed=False, summary="本版未完成验收或验收证据已改变。")
        return "incomplete", task["qa"]["summary"]
    return decision if decision[0] != "completed" else ("completed", "")


def _saved_route(ctx, plan, device):
    """Prefer an existing player route over inventing controls or a reset value."""
    needs = set(plan.get("goals", ())) | set(plan.get("preserve", ()))
    areas = {"button": "start", "restart": "restart", "gameplay": "progress",
             "victory_animation": "ending", "coop": "ending"}
    for baseline in ctx.state.get("project_baselines", ()):
        route = baseline["scenario"]
        if (route["device"] != device or route.get("entry", "index.html") != "index.html"
                or route.get("standalone") or route.get("visual_setup") or len(route["steps"]) > 40):
            continue
        covered = {(s.get("expect") or {}).get("area") for s in route["steps"]}
        if any(areas[k] in covered for k in needs if k in areas):
            return route


def _start_button(plan, device, reports):
    """Only activate a uniquely observed start control on a menu. Other actions need a player route."""
    if not plan.get("button") or plan.get("old_label", "").casefold() not in {"开始", "开始游戏", "start", "play"}:
        return
    for report in reversed(reports):
        if report["device"] != device:
            continue
        initial = report.get("initial") or {}
        state = initial.get("state")
        if not isinstance(state, dict) or state.get("phase") not in {"menu", "title", "home", "ready"}:
            continue
        controls = [c for c in initial.get("controls", ()) if c.get("text", "").strip() == plan["label"]
                    and c.get("interactable")]
        if len(controls) == 1:
            c, = controls
            return dict(name="核对改字后的开局", device=device, steps=[dict(
                action="touch" if device == "mobile" else "click", label="开局", capture=True,
                x=c["x"] + c["width"] / 2, y=c["y"] + c["height"] / 2,
                expect=dict(area="start", path="phase", operator="changed"))])


async def _targets(agent, revision, plan):
    """Avoid spending a review call before the required captures exist."""
    from ..tools.playtest import PLAYTEST_PAGE_LIMIT, used_playtest_pages

    ctx = agent.ctx
    targets = []

    async def reports():
        _, verified, invalid = verified_attempts(ctx.services.storage, ctx.project_id, _routes(ctx, revision))
        if invalid or any(failure_kind(r) == "gameplay" for r in verified):
            return None
        pending = [r for r in verified if not r["ok"]]
        if pending and agent.execution["step"] <= agent.max_steps:
            for row in pending:
                if used_playtest_pages(ctx.state) >= PLAYTEST_PAGE_LIMIT:
                    break
                await _call(agent, revision, "play_game", row["scenario"], retry=True)
            _, verified, invalid = verified_attempts(ctx.services.storage, ctx.project_id, _routes(ctx, revision))
        return None if invalid or any(not r["ok"] for r in verified) else verified

    current = await reports()
    for device in plan["devices"]:
        if current is None or not _current(agent, revision):
            return []
        target = target_report(plan, device, current)
        if not target and used_playtest_pages(ctx.state) < PLAYTEST_PAGE_LIMIT:
            route = _saved_route(ctx, plan, device)
            if not route and plan["scope"] == "edit" and not any(r["device"] == device for r in current):
                route = dict(name="核对修改后的界面", device=device,
                             steps=[dict(action="inspect", label="当前界面", capture=True)])
            if route:
                await _call(agent, revision, "play_game", route)
                if (current := await reports()) is None:
                    return []
                target = target_report(plan, device, current)
        if (not target and used_playtest_pages(ctx.state) < PLAYTEST_PAGE_LIMIT
                and (route := _start_button(plan, device, current))):
            await _call(agent, revision, "play_game", route)
            if (current := await reports()) is None:
                return []
            target = target_report(plan, device, current)
        if target:
            targets.append(target)
    return targets if len(targets) == len(plan["devices"]) else []


async def check_increment(agent):
    """Run inexpensive checks first. Optional model work uses only verified current captures."""
    ctx = agent.ctx
    revision = agent.execution["candidate_revision"]
    plan = ctx.state["maker_plan"]
    run = dict(project_id=ctx.project_id, id=ctx.run_id, maker_plan=plan, acceptance=ctx.state["acceptance"],
               base_version_id=ctx.state.get("maker_base_version"), retired_playtests=ctx.state.get("retired_playtests", ()))
    current = agent.result.diagnostics["candidates"][-1]
    baseline = None
    if await smoke(agent, revision):
        targets = await _targets(agent, revision, plan)
        if not targets and plan["review"] and _current(agent, revision):
            # A real failed action may have a useful frame even though it cannot
            # qualify as passing evidence. Never send a browser fault or boot error.
            _, rows, invalid = verified_attempts(ctx.services.storage, ctx.project_id, _routes(ctx, revision))
            if not invalid:
                targets = [row for row in reversed(rows) if row["device"] in plan["devices"]
                           and reviewable_failures(row)][:1]
        if (targets or ctx.check_baselines) and _current(agent, revision):
            baseline, _ = await review_routes(agent, revision, targets if plan["review"] else ())
            if ctx.check_baselines:
                run.update(project_baselines=ctx.state["project_baselines"],
                           baseline_results=ctx.state.get("baseline_results", {}))
    task = dict(engine_checks=ctx.state.get("engine_checks", {}), playtests=list(ctx.state.get("playtests", {}).values()))
    decision, findings = verdict(ctx.services.storage, run, task, revision)
    if baseline:
        status, detail = baseline
        if not any("baseline" in f.get("areas", [f["area"]]) for f in findings):
            findings.insert(0, dict(area="baseline", level="P0" if status == "baseline_failed" else "unverified",
                                    detail=detail, evidence=[b["id"] for b in ctx.state["project_baselines"]]))
        decision = status, decision[1] if decision[0] != "completed" else detail
    current.update(findings=findings[:12], evidence=task["experience"]["evidence_ids"])
    return decision
