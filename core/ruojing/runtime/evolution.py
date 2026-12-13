"""Champion checkpoint retention, saturation early-stop, and focused repair dispatch.

Design references (concepts only, clean-room implementation):
- RSIGame Global Quality Monitor / value_stop: preserve the strongest verified
  checkpoint across repair rounds under a regression floor, restore on critical
  regression, and stop early after K unchanged checkpoints with a code-enforced
  coverage/evaluation veto.
- RSIGame Stage B ranking / target ledger: focus each repair round on one primary
  target plus bounded same-scope concurrent fixes, deferring the rest when later
  rounds remain, and surfacing repeated failed attempts as a negative prior.
"""
from __future__ import annotations

import json
import re
from pathlib import Path, PurePosixPath

from ..acceptance import contract_hash, engine_actions
from ..art_comparison import art_profile, compare_art, region_objection
from ..events import now
from ..game_production import device_rubrics
from ..history import manifest_revision
from ..paths import filesystem_path
from ..project_baselines import baseline_problems, baseline_result_status, current_result
from ..storage import FileConflictError, _atomic_write, _write_json, content_revision, safe_join
from .failures import issue_identity
from .peer_review import open_findings as peer_findings
from .rollout import rollout_dir

SEVERITY_RANK = {"blocker": 0, "major": 1, "minor": 2}
DEFAULT_MAX_CONCURRENT = 2
DEFAULT_PATIENCE = 2


def _is_linked(path: Path) -> bool:
    return path.is_symlink() or getattr(path, "is_junction", lambda: False)()


def _issue_attempt_counts(failure_evidence: dict | None) -> dict[str, tuple[int, int]]:
    counts: dict[str, tuple[int, int]] = {}
    for item in (failure_evidence or {}).get("issues") or []:
        if item.get("id"):
            counts[item["id"]] = (int(item.get("attempt_count", 0)), int(item.get("round_count", 0)))
    return counts


def _same_scope(primary: dict, candidate: dict) -> bool:
    if primary.get("path") and candidate.get("path") and primary["path"] == candidate["path"]:
        return True
    if primary.get("evidence_id") and candidate.get("evidence_id") and primary["evidence_id"] == candidate["evidence_id"]:
        return True
    if bool(primary.get("visual_issue_id")) and bool(candidate.get("visual_issue_id")):
        return True
    return False


def prioritize_owner_issues(
    issues: list[dict],
    failure_evidence: dict | None = None,
    *,
    round_no: int = 1,
    max_fixes: int = 2,
    max_concurrent: int = DEFAULT_MAX_CONCURRENT,
) -> dict:
    """Rank an owner's repairable issues into primary, concurrent minor fixes, and deferred."""
    if not issues:
        return {"primary": None, "concurrent": [], "deferred": [], "selected": [], "attempts": {}}

    attempts = _issue_attempt_counts(failure_evidence)
    indexed = list(enumerate(issues))

    def sort_key(pair: tuple[int, dict]) -> tuple:
        idx, item = pair
        fid = issue_identity(item)
        tries, _ = attempts.get(fid, (0, 0))
        detail = str(item.get("detail") or "")
        is_baseline = 0 if detail.startswith("项目回归：") else 1
        unverified = 1 if item.get("status") == "unverified" else 0
        # Prefer confirmed blockers/majors and regressions; deprioritize items that
        # already failed repeatedly so a fresh solvable blocker isn't starved.
        repeated_penalty = 1 if tries >= 2 else 0
        return (
            unverified,
            SEVERITY_RANK.get(item.get("severity"), 3),
            is_baseline,
            repeated_penalty,
            idx,
        )

    ordered = [item for _, item in sorted(indexed, key=sort_key)]
    primary = ordered[0]
    rest = ordered[1:]

    # Defer overflow only when there are remaining repair rounds to pick it up.
    if round_no < max_fixes and len(rest) > max_concurrent:
        same = [item for item in rest if _same_scope(primary, item)]
        other = [item for item in rest if not _same_scope(primary, item)]
        concurrent = [*same, *other][:max_concurrent]
        chosen_ids = {id(primary), *(id(item) for item in concurrent)}
        deferred = [item for item in rest if id(item) not in chosen_ids]
    else:
        concurrent = rest
        deferred = []

    selected = [primary, *concurrent]
    attempt_map = {issue_identity(item): attempts.get(issue_identity(item), (0, 0))[0] for item in ordered}
    return {
        "primary": primary,
        "concurrent": concurrent,
        "deferred": deferred,
        "selected": selected,
        "attempts": attempt_map,
    }


def format_fix_instructions(plan: dict) -> str:
    """Render focused repair instructions preserving verbatim issue details."""
    primary = plan["primary"]
    concurrent = plan["concurrent"]
    deferred = plan["deferred"]
    attempts = plan["attempts"]

    def _line(item: dict, *, prefix: str = "") -> str:
        fid = issue_identity(item)
        tries = attempts.get(fid, 0)
        hints = []
        if item.get("status") == "unverified":
            hints.append("待复现核实，切勿未确认就盲改")
        if tries >= 2:
            hints.append(f"已尝试 {tries} 次未解，请先核查根因并更换方案，勿重复上次改法")
        suffix = f"（{'；'.join(hints)}）" if hints else ""
        return f"- {prefix}[{item['severity']}] {item['detail']}{suffix}"

    if not concurrent and not deferred:
        return "测试发现以下问题，请修复并自测：\n" + _line(primary)

    lines = [
        "测试发现以下问题。本轮聚焦 1 个主目标并仅顺带处理同范围小修，避免改动铺开引入回归：",
        "",
        "## 本轮主目标（必须优先彻底解决并自测）",
        _line(primary, prefix="[主目标] "),
    ]
    if concurrent:
        lines.append("")
        lines.append("## 顺带修复项（仅在不扩大风险前提下一并处理）")
        lines.extend(_line(item) for item in concurrent)
    if deferred:
        lines.append("")
        lines.append("## 本轮暂缓项（留待下一轮处理，本轮勿大改）")
        lines.extend(f"- [{item['severity']}] {item['detail']}" for item in deferred)
    return "\n".join(lines)


def _missing_evidence(coverage: dict) -> list[str]:
    missing = []
    for key, label in (("engine", "引擎检查"), ("baselines", "项目回归基线"), ("criteria", "必需验收项")):
        ids = [identity for identity, status in coverage[key].items() if status == "unverified"]
        if ids:
            missing.append(f"{label}待验证（{'、'.join(ids)}）")
    return missing


def _same_requirements(champion: dict, candidate: dict) -> bool:
    scope = (champion.get("coverage") or {}).get("scope_hash")
    return scope is not None and scope == (candidate.get("coverage") or {}).get("scope_hash")


def _baseline_coverage(run, baselines, revision):
    return {baseline["id"]: baseline_result_status(baseline, current_result(run, baseline, revision))
            for baseline in baselines}


def _visual_score(playtests):
    return sum(sum(item["score"] for item in rubric.values()) for rubric in device_rubrics(playtests).values()
               if all(item["score"] is not None for item in rubric.values()))


def _art_tiebreak(champion, candidate):
    if not champion.get("art_profile") or not candidate.get("art_profile"):
        return None
    if champion["revision"] == candidate["revision"] or rank_tuple(champion) != rank_tuple(candidate):
        return None
    for field in ("engine", "baselines", "criteria", "playtests", "production"):
        if champion["coverage"].get(field) != candidate["coverage"].get(field):
            return dict(status="unverified", reason="验收项、成品检查或已测玩法范围改变，不以美术打破平局。")
    return compare_art(champion["art_profile"], candidate["art_profile"])


def evaluate_checkpoint(run: dict, storage, pid: str, *, delivery_passed: bool = False) -> dict:
    """Compute an objective, deterministic quality record for the current project revision."""
    revision = storage.game_revision(pid)
    active = [t for t in run.get("tasks", []) if not t.get("superseded")]
    qa = next((t.get("qa") for t in active if t["id"] == run.get("final_qa_id")), None) or {}
    experience = next((t.get("experience") for t in active if t["id"] == run.get("final_playtest_id")), None) or {}
    contract = run.get("acceptance")
    checksum = contract_hash(contract) if contract else None
    if experience.get("revision") != revision or experience.get("contract_hash") != checksum:
        experience = {}

    latest_checks: dict[str, str] = {}
    for task in active:
        for source in (task.get("engine_checks") or {}, (task.get("qa") or {}).get("checks") or {}):
            for action, check in source.items():
                if isinstance(check, dict) and check.get("revision") == revision and isinstance(check.get("ok"), bool):
                    latest_checks[action] = "passed" if check["ok"] else "failed"
    engine = {action: latest_checks.get(action, "unverified") for action in engine_actions(contract)}

    baselines = run.get("project_baselines") or []
    replay = _baseline_coverage(run, baselines, revision)

    if qa.get("revision", revision) != revision or qa.get("contract_hash") != checksum:
        qa = {}
    observed_rows = {row["id"]: row["status"] for row in qa.get("acceptance_results", [])
                     if row.get("revision") == revision and row.get("status") in {"passed", "failed"}}
    required_ids = [criterion["id"] for criterion in (contract or {}).get("criteria", []) if criterion["required"]]
    if contract and contract["scope"] == "game":
        required_ids.extend("production_" + gate for gate in (run.get("game_production") or {}).get("gates", []))
    criteria = {identity: observed_rows.get(identity, "unverified") for identity in required_ids}
    coverage = dict(
        scope_hash=contract_hash(dict(contract_hash=checksum, engine=sorted(engine), criteria=sorted(criteria),
                                      baselines={row["id"]: row["revision"] for row in baselines})),
        contract_hash=checksum, engine=engine, baselines=replay, criteria=criteria,
    )

    # Current unresolved issues from QA, experience, peer review, and failed baselines.
    current_qa = qa.get("revision") == revision or any(
        row.get("revision") == revision for row in qa.get("acceptance_results", [])) or any(
        check.get("revision") == revision for check in qa.get("checks", {}).values())
    verdict = qa if current_qa and (not experience or experience.get("passed")) else experience
    combined_issues = list(peer_findings(run, storage))
    combined_issues.extend(dict(severity="major", detail="项目回归：" + problem)
                           for problem in baseline_problems(run, revision, failed_only=True))
    if verdict and not verdict.get("passed"):
        combined_issues.extend(verdict.get("issues") or [])

    blockers = sum(1 for item in combined_issues if item.get("severity") == "blocker")
    majors = sum(1 for item in combined_issues if item.get("severity") == "major")
    minors = sum(1 for item in combined_issues if item.get("severity") == "minor")
    issue_ids = sorted({issue_identity(item) for item in combined_issues if item.get("detail")})

    # Playtest positive assertions & visual production rubric scores at current revision.
    playtests = []
    if experience:
        playtests = experience.get("evidence") or []
    else:
        for task in active:
            for entry in task.get("playtests") or []:
                if entry.get("revision") == revision:
                    playtests.append(entry)
    if run.get("game_production"):
        playtests = list(_production_reports(storage, pid, run["id"], checksum,
                         (entry for entry in playtests if entry.get("revision") == revision)))
    coverage["playtests"], playtest_checks_passed = _playtest_metrics(playtests)
    metrics = {
        "revision": revision,
        "evaluated": not _missing_evidence(coverage),
        "coverage": coverage,
        "delivery_passed": bool(delivery_passed),
        "engine_ok": all(status == "passed" for status in engine.values()),
        "baselines_ok": all(status == "passed" for status in replay.values()),
        "baseline_passed_count": sum(status == "passed" for status in replay.values()),
        "blocker_count": blockers,
        "major_count": majors,
        "minor_count": minors,
        "visual_rubric_score": _visual_score(playtests),
        "art_profile": art_profile(playtests) if (run.get("game_production") or {}).get("playtest_polish") else {},
        "acceptance_passed": sum(status == "passed" for status in observed_rows.values()),
        "playtest_checks_passed": playtest_checks_passed,
        "issue_ids": issue_ids,
    }
    return metrics


def rank_tuple(metrics: dict) -> tuple:
    """Rank functional evidence first. Art requires a paired comparison, never an absolute sum."""
    return (
        int(bool(metrics.get("delivery_passed"))),
        int(bool(metrics.get("engine_ok"))),
        int(metrics.get("engine_passed_count", 0)),
        int(bool(metrics.get("baselines_ok"))),
        int(metrics.get("baseline_passed_count", 0)),
        -int(metrics.get("blocker_count", 0)),
        -int(metrics.get("major_count", 0)),
        int(metrics.get("production_passed", 0)),
        int(metrics.get("acceptance_passed", 0)),
        int(metrics.get("playtest_ok_count", 0)),
        int(metrics.get("playtest_checks_passed", 0)),
        -int(metrics.get("minor_count", 0)),
    )


def classify_transition(champion: dict | None, candidate: dict) -> dict:
    """Compare candidate against retained champion under a strict regression floor."""
    coverage = candidate["coverage"]
    gaps = _missing_evidence(coverage)
    if not champion or not _same_requirements(champion, candidate):
        return dict(promoted=not gaps, regressed=False, critical_regression=False, reasons=gaps)

    floor_reasons = []
    for key, label in (("engine", "引擎检查退化"), ("baselines", "项目回归基线退化")):
        previous = champion["coverage"][key]
        failures = [identity for identity, status in coverage[key].items()
                    if status == "failed" and previous.get(identity) == "passed"]
        if failures:
            floor_reasons.append(f"{label}（{'、'.join(failures)}）")
    if candidate.get("blocker_count", 0) > champion.get("blocker_count", 0):
        floor_reasons.append(f"blocker 问题从 {champion.get('blocker_count', 0)} 个增至 {candidate.get('blocker_count', 0)} 个")

    floor_regressed = bool(floor_reasons)
    champ_rank = rank_tuple(champion)
    cand_rank = rank_tuple(candidate)
    art = _art_tiebreak(champion, candidate) if not gaps and not floor_regressed else None
    promoted = not gaps and not floor_regressed and (cand_rank > champ_rank or (art or {}).get("status") == "preferred")
    regressed = floor_regressed or (not gaps and cand_rank < champ_rank)
    return {
        "promoted": promoted,
        "regressed": regressed,
        "critical_regression": floor_regressed,
        "reasons": [*floor_reasons, *gaps, *([art["reason"]] if art else [])],
        "art_comparison": art,
    }


def _checkpoints_dir(storage, pid: str, run_id: str) -> Path:
    return rollout_dir(storage, pid, run_id) / "checkpoints"


def capture_checkpoint_snapshot(storage, pid: str, run_id: str, checkpoint_id: str, *, expected_revision: str | None = None) -> dict:
    """Snapshot the current authoring game files into the run's private checkpoint store."""
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", checkpoint_id):
        raise ValueError("检查点标识无效")
    root = _checkpoints_dir(storage, pid, run_id)
    blobs = root / "blobs"
    blobs.mkdir(parents=True, exist_ok=True)
    files: dict[str, dict] = {}
    checked_revision = storage.game_revision(pid)
    if expected_revision is not None and checked_revision != expected_revision:
        raise FileConflictError("工程已改变，请重新验收后保存检查点")
    for rel in storage.revision_files(pid, authoring_only=True):
        data, digest = storage.read_game_bytes_snapshot(pid, rel)
        blob = safe_join(blobs, digest)
        if not blob.is_file():
            _atomic_write(blob, data)
        files[rel] = {"hash": digest, "size": len(data)}
    source_revision = manifest_revision(files)
    if source_revision != storage.source_revision(pid) or checked_revision != storage.game_revision(pid):
        raise FileConflictError("保存检查点期间工程已改变，请重新验收")
    manifest = {
        "id": checkpoint_id,
        "revision": checked_revision,
        "source_revision": source_revision,
        "files": files,
        "created_at": now(),
    }
    _write_json(root / f"{checkpoint_id}.json", manifest)
    return manifest


def restore_checkpoint_snapshot(storage, pid: str, run_id: str, checkpoint_id: str) -> dict:
    """Restore the game directory to a previously captured run-local champion snapshot.

    Writes directly through storage without creating a `restore` entry in ProjectHistory,
    preserving the run_start -> run_end lineage expected by undo_run.
    """
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", checkpoint_id):
        raise ValueError("检查点标识无效")
    root = _checkpoints_dir(storage, pid, run_id)
    manifest_path = safe_join(root, f"{checkpoint_id}.json")
    if not manifest_path.is_file():
        raise FileNotFoundError(f"找不到检查点快照：{checkpoint_id}")
    manifest = json.loads(manifest_path.read_text("utf-8"))
    target_files: dict[str, dict] = manifest["files"]
    blobs = root / "blobs"

    # Verify every blob before mutating any file in game/.
    verified_blobs: dict[str, bytes] = {}
    for rel, entry in target_files.items():
        parts = PurePosixPath(rel).parts
        if not parts or any(p in {".", ".."} or ":" in p for p in parts) or "\\" in rel or rel.startswith("/"):
            raise ValueError("检查点包含非法路径")
        data = safe_join(blobs, entry["hash"]).read_bytes()
        if content_revision(data) != entry["hash"] or len(data) != entry["size"]:
            raise ValueError(f"检查点文件校验失败：{rel}")
        verified_blobs[rel] = data

    current_files = set(storage.revision_files(pid, authoring_only=True))
    game = storage.game_dir(pid)

    # Remove files added after the champion checkpoint.
    for rel in sorted(current_files - target_files.keys(), reverse=True):
        path = safe_join(game, rel)
        if not _is_linked(path) and filesystem_path(path).is_file():
            expected = content_revision(filesystem_path(path).read_bytes())
            storage.delete_game_file(pid, rel, expected_revision=expected)
        parent = path.parent
        while parent != game:
            try:
                filesystem_path(parent).rmdir()
            except OSError:
                break
            parent = parent.parent

    # Restore modified or deleted champion files.
    for rel, data in sorted(verified_blobs.items()):
        path = safe_join(game, rel)
        if not _is_linked(path) and filesystem_path(path).is_file():
            if content_revision(filesystem_path(path).read_bytes()) == target_files[rel]["hash"]:
                continue
        storage.write_game_bytes(pid, rel, data)

    return {"checkpoint_id": checkpoint_id, "revision": storage.game_revision(pid), "file_count": len(target_files)}


def record_champion_checkpoint(
    run: dict,
    storage,
    pid: str,
    *,
    label: str,
    round_no: int,
    delivery_passed: bool = False,
) -> dict:
    """Evaluate current state, capture a run-local snapshot, and update `run['champion']`."""
    metrics = evaluate_checkpoint(run, storage, pid, delivery_passed=delivery_passed)
    state = run.get("champion") or {
        "best_id": None,
        "best_round": None,
        "best_revision": None,
        "best_qa_id": None,
        "best_playtest_id": None,
        "best_metrics": None,
        "stale_checkpoints": 0,
        "restores": [],
        "checkpoints": [],
        "stopped_reason": "",
        "stop_vetoes": [],
    }
    checkpoint_id = f"cp_{len(state['checkpoints']):02d}_r{round_no}"
    capture_checkpoint_snapshot(storage, pid, run["id"], checkpoint_id, expected_revision=metrics["revision"])
    run["champion"] = state

    champion = state.get("best_metrics")
    if champion and not _same_requirements(champion, metrics):
        state.update(best_id=None, best_round=None, best_revision=None, best_qa_id=None,
                     best_playtest_id=None, best_metrics=None)
        state.pop("pending_restored_verdict", None)
        champion = None
    transition = classify_transition(champion, metrics)
    if transition["promoted"]:
        state.update(
            best_id=checkpoint_id,
            best_round=round_no,
            best_revision=metrics["revision"],
            best_qa_id=run.get("final_qa_id"),
            best_playtest_id=run.get("final_playtest_id"),
            best_metrics=metrics,
        )

    entry = {
        "id": checkpoint_id,
        "round": round_no,
        "label": label,
        "revision": metrics["revision"],
        "metrics": metrics,
        "promoted": transition["promoted"],
        "regressed": transition["regressed"],
        "critical_regression": transition["critical_regression"],
        "reasons": transition["reasons"],
        "champion_after": state["best_id"],
        "art_comparison": transition.get("art_comparison"),
        "at": now(),
    }
    state["checkpoints"].append(entry)
    stale, _ = _consecutive_rounds(state)
    state.update(stale_checkpoints=stale, stopped_reason="")
    entry["stale_checkpoints"] = stale
    return entry


def _consecutive_rounds(state: dict) -> tuple[int, dict | None]:
    """Count the latest evaluated checkpoint in each consecutive repair round after the champion."""
    checkpoints = state.get("checkpoints") or []
    champion = state.get("best_metrics")
    best_round = state.get("best_round")
    if not checkpoints or not champion or best_round is None:
        return 0, None
    expected = checkpoints[-1]["round"]
    count = 0
    for entry in reversed(checkpoints):
        round_no = entry["round"]
        if round_no > expected:
            continue  # A replan or task resume may have recorded this same round again.
        if round_no <= best_round or round_no != expected:
            break
        metrics = entry.get("metrics") or {}
        if metrics.get("evaluated") is not True or not _same_requirements(champion, metrics):
            return count, entry
        count += 1
        expected -= 1
    return count, None


def check_saturation_stop(run: dict, *, patience: int = DEFAULT_PATIENCE) -> tuple[bool, str]:
    """Decide whether iterative repair has saturated, enforcing a code-level evaluation veto."""
    state = run.get("champion") or {}
    checkpoints = state.get("checkpoints") or []
    if patience <= 0 or not state.get("best_id") or not checkpoints:
        return False, ""
    stale, gap = _consecutive_rounds(state)
    state["stale_checkpoints"] = stale
    if stale < patience:
        if not gap or checkpoints[-1]["round"] - state["best_round"] < patience:
            return False, ""
        reason = f"检查点 {gap['id']} 缺少同组必需项的当前版本证据，否决饱和早停"
        vetoes = state.setdefault("stop_vetoes", [])
        if not any(row["checkpoint_id"] == gap["id"] for row in vetoes):
            vetoes.append({"checkpoint_id": gap["id"], "reason": reason, "at": now()})
        return False, reason
    reason = (
        f"连续 {stale} 轮修复未超越最佳检查点 {state['best_id']}"
        f"（第 {state['best_round']} 轮），判定进入收益饱和并停止继续修改"
    )
    state["stopped_reason"] = reason
    return True, reason


def _collect_agent_evidence(state: dict | None, task: dict | None) -> tuple[dict, list[dict], list[dict]]:
    """Collect engine checks, playtests, and visual reviews from live ctx.state or a persisted task."""
    source = state if state is not None else (task or {})
    engine_checks = dict(source.get("engine_checks") or {})
    raw_playtests = source.get("playtests")
    if isinstance(raw_playtests, dict):
        playtests = [entry for entry in raw_playtests.values() if isinstance(entry, dict)]
    elif isinstance(raw_playtests, list):
        playtests = [entry for entry in raw_playtests if isinstance(entry, dict)]
    else:
        playtests = []
    visual_reviews = [item for item in (source.get("visual_reviews") or []) if isinstance(item, dict)]
    return engine_checks, playtests, visual_reviews


def _production_reports(storage, pid, run_id, checksum, entries):
    from ..playtesting import is_controlled_visual
    from ..tools.playtest import verify_playtest_files

    for entry in entries:
        if entry.get("run_id") != run_id or entry.get("contract_hash") != checksum:
            continue
        try:
            report = verify_playtest_files(storage, pid, entry)
        except (KeyError, OSError, TypeError, ValueError):
            continue
        if report.get("entry") == "index.html" and not report.get("standalone") and not is_controlled_visual(report):
            yield report


def _playtest_metrics(playtests):
    from ..playtesting import scenario_key

    coverage = {}
    assertions = {}
    for entry in playtests:
        scenario = dict(entry.get("scenario") or {})
        device = entry.get("device") or scenario.get("device")
        if not device or not isinstance(entry.get("ok"), bool):
            continue
        if scenario:
            scenario.pop("name", None)
        else:
            scenario["legacy_name"] = entry.get("name")
        scenario["device"] = device
        identity = content_revision(scenario_key(scenario).encode())
        if coverage.get(identity) != "failed":
            coverage[identity] = "passed" if entry["ok"] else "failed"
        passed = sum(1 for check in entry.get("checks") or []
                     if check.get("passed") and check.get("operator") != "unchanged")
        assertions[identity] = min(passed, assertions.get(identity, passed))
    return coverage, sum(assertions[key] for key, status in coverage.items() if status == "passed")


def evaluate_single_agent_checkpoint(
    run: dict,
    storage,
    pid: str,
    *,
    state: dict | None = None,
    task: dict | None = None,
    delivery_passed: bool = False,
) -> dict:
    """Compute deterministic quality metrics for a single-agent checkpoint at the current revision."""
    revision = storage.game_revision(pid)
    contract = run.get("acceptance")
    checksum = contract_hash(contract) if contract else None
    engine_checks, all_playtests, visual_reviews = _collect_agent_evidence(state, task)

    latest_checks: dict[str, str] = {}
    for action, check in engine_checks.items():
        if isinstance(check, dict) and check.get("revision") == revision and isinstance(check.get("ok"), bool):
            latest_checks[action] = "passed" if check["ok"] else "failed"
    actions = engine_actions(contract)
    if not actions and latest_checks:
        actions = tuple(sorted(latest_checks))
    engine = {action: latest_checks.get(action, "unverified") for action in actions}

    baselines = run.get("project_baselines") or []
    replay = _baseline_coverage(run, baselines, revision)

    playtests = [entry for entry in all_playtests if entry.get("revision") == revision]
    if run.get("game_production"):
        playtests = list(_production_reports(storage, pid, run["id"], checksum, playtests))
    visual_reviews.extend(entry["visual_review"] for entry in playtests if entry.get("visual_review"))
    routes, playtest_checks_passed = _playtest_metrics(playtests)
    playtest_ok_count = sum(status == "passed" for status in routes.values())
    playtest_failed_count = sum(status == "failed" for status in routes.values())
    open_issues: list[dict] = []
    for review in visual_reviews:
        if review.get("revision") == revision:
            for issue in review.get("issues") or []:
                if isinstance(issue, dict) and issue.get("status", "open") == "open" and issue.get("kind") != "suggestion":
                    open_issues.append(issue)
    open_issues.extend(dict(severity="major", detail="项目回归：" + p) for p in baseline_problems(run, revision))
    blockers = sum(1 for item in open_issues if item.get("severity") == "blocker")
    majors = sum(1 for item in open_issues if item.get("severity") == "major")
    minors = sum(1 for item in open_issues if item.get("severity") == "minor")
    issue_ids = sorted({issue_identity(item) for item in open_issues if item.get("detail")})

    production = {}
    if policy := run.get("game_production"):
        try:
            from ..game_production import production_results
            quality = production_results(storage.game_dir(pid), policy, playtests, revision)
            production = {row["id"]: row["status"] for row in quality}
        except (OSError, ValueError):
            pass

    criteria: dict[str, str] = {}
    for criterion in (contract or {}).get("criteria", []):
        if not criterion.get("required", True):
            continue
        method = criterion.get("method", "")
        if method.startswith("engine_"):
            action = method.removeprefix("engine_")
            criteria[criterion["id"]] = latest_checks.get(action, "unverified")
        elif method == "playtest":
            if playtest_failed_count > 0:
                criteria[criterion["id"]] = "failed"
            elif playtest_ok_count > 0:
                criteria[criterion["id"]] = "passed"
            else:
                criteria[criterion["id"]] = "unverified"
        elif method == "visual_review":
            has_rev = any(r.get("revision") == revision for r in visual_reviews)
            if not has_rev:
                criteria[criterion["id"]] = "unverified"
            elif blockers or majors:
                criteria[criterion["id"]] = "failed"
            else:
                criteria[criterion["id"]] = "passed"
        else:
            criteria[criterion["id"]] = "passed" if delivery_passed else "unverified"

    steering_count = len(run.get("steering") or [])
    scope = json.dumps(
        {
            "mode": "agent",
            "contract_hash": checksum,
            "steering_count": steering_count,
            "engine": sorted(engine),
            "baselines": sorted((baseline["id"], baseline["revision"]) for baseline in baselines),
            "criteria": sorted(criteria),
        },
        sort_keys=True,
    )
    coverage = dict(
        scope_hash=content_revision(scope.encode("utf-8")),
        contract_hash=checksum,
        engine=engine,
        baselines=replay,
        criteria=criteria,
        playtests=routes, production=production,
    )
    engine_failed = any(status == "failed" for status in engine.values())
    engine_passed_count = sum(1 for status in engine.values() if status == "passed")
    engine_has_pass = engine_passed_count > 0
    engine_ok = (not engine_failed) and (all(status == "passed" for status in engine.values()) if engine else True)
    evaluated = bool(delivery_passed or engine_has_pass or engine_failed or playtests)
    return {
        "revision": revision,
        "evaluated": evaluated,
        "coverage": coverage,
        "delivery_passed": bool(delivery_passed),
        "engine_ok": engine_ok,
        "engine_passed_count": engine_passed_count,
        "baselines_ok": all(status == "passed" for status in replay.values()),
        "baseline_passed_count": sum(status == "passed" for status in replay.values()),
        "blocker_count": blockers,
        "major_count": majors,
        "minor_count": minors,
        "production_passed": sum(status == "passed" for status in production.values()),
        "visual_rubric_score": _visual_score(playtests),
        "art_profile": art_profile(playtests) if (run.get("game_production") or {}).get("playtest_polish") else {},
        "acceptance_passed": sum(status == "passed" for status in criteria.values()),
        "playtest_ok_count": playtest_ok_count,
        "playtest_failed_count": playtest_failed_count,
        "playtest_checks_passed": playtest_checks_passed,
        "issue_ids": issue_ids,
    }


def classify_agent_transition(champion: dict | None, candidate: dict) -> dict:
    """Compare a single-agent candidate checkpoint against the retained champion."""
    if not candidate.get("evaluated"):
        return dict(promoted=False, regressed=False, critical_regression=False, reasons=["缺少当前版本验证证据"])

    coverage = candidate["coverage"]
    engine_failed = [k for k, v in coverage["engine"].items() if v == "failed"]
    baseline_failed = [k for k, v in coverage["baselines"].items() if v == "failed"]

    if not champion or not _same_requirements(champion, candidate):
        has_positive_signal = bool(
            candidate.get("delivery_passed")
            or candidate.get("engine_passed_count", 0) > 0
            or candidate.get("playtest_ok_count", 0) > 0
        )
        can_promote = bool(
            candidate.get("delivery_passed")
            or (
                has_positive_signal
                and not engine_failed
                and not baseline_failed
                and candidate.get("playtest_failed_count", 0) == 0
                and candidate.get("blocker_count", 0) == 0
            )
        )
        reasons = []
        if engine_failed:
            reasons.append(f"引擎检查未通过（{'、'.join(engine_failed)}）")
        if candidate.get("playtest_failed_count", 0) > 0:
            reasons.append(f"存在 {candidate['playtest_failed_count']} 项失败试玩")
        return dict(promoted=can_promote, regressed=False, critical_regression=False, reasons=reasons)

    # Additional verification on the same revision updates champion metrics without triggering a rollback.
    if candidate.get("revision") == champion.get("revision"):
        before, after = rank_tuple(champion), rank_tuple(candidate)
        refreshed = before == after and candidate.get("art_profile") != champion.get("art_profile")
        promoted = (
            not engine_failed
            and not baseline_failed
            and candidate.get("playtest_failed_count", 0) == 0
            and candidate.get("blocker_count", 0) <= champion.get("blocker_count", 0)
            and (after > before or refreshed)
        )
        return dict(promoted=promoted, regressed=False, critical_regression=False, reasons=[])

    floor_reasons: list[str] = []
    for key, label in (("engine", "引擎检查退化"), ("baselines", "项目回归基线退化")):
        previous = champion["coverage"][key]
        failures = [
            identity for identity, status in coverage[key].items()
            if status == "failed" and previous.get(identity) == "passed"
        ]
        if failures:
            floor_reasons.append(f"{label}（{'、'.join(failures)}）")
    if candidate.get("blocker_count", 0) > champion.get("blocker_count", 0):
        floor_reasons.append(
            f"blocker 问题从 {champion.get('blocker_count', 0)} 个增至 {candidate.get('blocker_count', 0)} 个"
        )
    previous_routes = champion["coverage"].get("playtests", {})
    regressed_routes = sum(
        status == "failed" and previous_routes.get(identity) == "passed"
        for identity, status in coverage.get("playtests", {}).items()
    )
    if regressed_routes:
        floor_reasons.append(f"已有通过的试玩退化，{regressed_routes} 项同设备同路线复测失败")
    if champion.get("delivery_passed") and not candidate.get("delivery_passed") and (engine_failed or baseline_failed or regressed_routes):
        floor_reasons.append("已达标交付版本出现功能退化")

    floor_regressed = bool(floor_reasons)
    champ_rank = rank_tuple(champion)
    cand_rank = rank_tuple(candidate)
    art = _art_tiebreak(champion, candidate) if not floor_regressed else None
    promoted = (
        not floor_regressed
        and not engine_failed
        and not baseline_failed
        and candidate.get("playtest_failed_count", 0) == 0
        and (
            candidate.get("delivery_passed")
            or candidate.get("engine_passed_count", 0) > 0
            or candidate.get("playtest_ok_count", 0) > 0
        )
        and (cand_rank > champ_rank or (art or {}).get("status") == "preferred")
    )
    regressed = floor_regressed or cand_rank < champ_rank
    return {
        "promoted": promoted,
        "regressed": regressed,
        "critical_regression": floor_regressed,
        "reasons": [*floor_reasons, *([art["reason"]] if art else [])],
        "art_comparison": art,
    }


def _snapshot_agent_evidence(revision: str, state: dict | None, task: dict | None) -> dict:
    """Capture verified evidence bound to `revision` so restoring a champion keeps its valid receipts."""
    engine_checks, all_playtests, visual_reviews = _collect_agent_evidence(state, task)
    checks = {
        action: json.loads(json.dumps(check))
        for action, check in engine_checks.items()
        if isinstance(check, dict) and check.get("revision") == revision
    }
    playtests = [
        json.loads(json.dumps(entry))
        for entry in all_playtests
        if entry.get("revision") == revision
    ]
    reviews = [
        json.loads(json.dumps(review))
        for review in visual_reviews
        if review.get("revision") == revision
    ]
    return {"revision": revision, "engine_checks": checks, "playtests": playtests, "visual_reviews": reviews}


def record_agent_champion_checkpoint(
    run: dict,
    storage,
    pid: str,
    *,
    label: str,
    round_no: int,
    state: dict | None = None,
    task: dict | None = None,
    delivery_passed: bool = False,
) -> dict:
    """Evaluate current single-agent state, snapshot if promoted, and update `run['champion']`."""
    metrics = evaluate_single_agent_checkpoint(
        run, storage, pid, state=state, task=task, delivery_passed=delivery_passed
    )
    champion_state = run.get("champion") or {
        "best_id": None,
        "best_round": None,
        "best_revision": None,
        "best_qa_id": None,
        "best_playtest_id": None,
        "best_metrics": None,
        "best_agent_evidence": None,
        "stale_checkpoints": 0,
        "restores": [],
        "negative_priors": [],
        "checkpoints": [],
        "stopped_reason": "",
        "stop_vetoes": [],
    }
    run["champion"] = champion_state
    champion = champion_state.get("best_metrics")
    if champion and not _same_requirements(champion, metrics):
        champion_state.update(
            best_id=None, best_round=None, best_revision=None, best_qa_id=None,
            best_playtest_id=None, best_metrics=None, best_agent_evidence=None,
        )
        champion_state.pop("pending_restored_verdict", None)
        champion = None

    transition = classify_agent_transition(champion, metrics)
    if transition["promoted"] and transition.get("art_comparison"):
        previous = (champion_state.get("best_agent_evidence") or {}).get("playtests", [])
        _, entries, _ = _collect_agent_evidence(state, task)
        current = [entry for entry in entries if entry.get("revision") == metrics["revision"]]
        checksum = metrics["coverage"]["contract_hash"]
        reports = [list(_production_reports(storage, pid, run["id"], checksum, group)) for group in (previous, current)]
        reason = None
        for group, expected in zip(reports, (champion, metrics)):
            if art_profile(group) != expected["art_profile"] or _playtest_metrics(group)[0] != expected["coverage"]["playtests"]:
                reason = "检查点的报告或原帧无法复核，不以美术打破平局。"
                break
        if reason := reason or region_objection(storage, pid, *reports):
            transition.update(promoted=False, reasons=[reason], art_comparison=dict(status="unverified", reason=reason))
    checkpoint_id = f"cp_{len(champion_state['checkpoints']):02d}_r{round_no}"
    refresh = transition["promoted"] and metrics["revision"] == champion_state["best_revision"]
    if transition["promoted"]:
        if not refresh:
            capture_checkpoint_snapshot(storage, pid, run["id"], checkpoint_id, expected_revision=metrics["revision"])
            champion_state.update(best_id=checkpoint_id, best_round=round_no, best_revision=metrics["revision"])
        elif storage.game_revision(pid) != metrics["revision"]:
            raise FileConflictError("工程已改变，请重新验收后刷新检查点")
        champion_state.update(
            best_metrics=metrics,
            best_agent_evidence=_snapshot_agent_evidence(metrics["revision"], state, task),
        )

    entry = {
        "id": checkpoint_id,
        "round": round_no,
        "label": label,
        "revision": metrics["revision"],
        "metrics": metrics,
        "promoted": transition["promoted"] and not refresh,
        "evidence_refreshed": refresh,
        "regressed": transition["regressed"],
        "critical_regression": transition["critical_regression"],
        "reasons": transition["reasons"],
        "champion_after": champion_state["best_id"],
        "art_comparison": transition.get("art_comparison"),
        "at": now(),
    }
    champion_state["checkpoints"].append(entry)
    entry["stale_checkpoints"] = 0
    return entry
