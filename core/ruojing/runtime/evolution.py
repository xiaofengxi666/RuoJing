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
from ..events import now
from ..history import manifest_revision
from ..paths import filesystem_path
from ..project_baselines import baseline_problems
from ..storage import _atomic_write, _write_json, content_revision, safe_join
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


def _latest_verdicts(run: dict) -> tuple[dict | None, dict | None]:
    final_qa = next((t.get("qa") for t in run.get("tasks", []) if t["id"] == run.get("final_qa_id")), None)
    final_exp = next((t.get("experience") for t in run.get("tasks", []) if t["id"] == run.get("final_playtest_id")), None)
    return final_qa, final_exp


def evaluate_checkpoint(run: dict, storage, pid: str, *, delivery_passed: bool = False) -> dict:
    """Compute an objective, deterministic quality record for the current project revision."""
    revision = storage.game_revision(pid)
    qa, experience = _latest_verdicts(run)
    active = [t for t in run.get("tasks", []) if not t.get("superseded")]

    # Engine health: inspect validate/run checks recorded against current revision.
    required_actions = tuple(engine_actions(run.get("acceptance")))
    latest_checks: dict[str, dict] = {}
    for task in active:
        for source in (task.get("engine_checks") or {}, (task.get("qa") or {}).get("checks") or {}):
            for action, check in source.items():
                if isinstance(check, dict) and check.get("revision") == revision:
                    latest_checks[action] = check
    if required_actions and latest_checks:
        engine_ok = all(latest_checks.get(action, {}).get("ok") is True for action in required_actions if action in latest_checks)
        if not any(action in latest_checks for action in required_actions):
            engine_ok = False
    elif latest_checks:
        engine_ok = all(check.get("ok") is True for check in latest_checks.values())
    else:
        # No engine check at this revision yet: fall back to whether QA/experience reports crash-free playtests.
        engine_ok = bool(experience and experience.get("revision") == revision and any(e.get("ok") for e in experience.get("evidence", [])))

    # Project baselines.
    failed_baselines = baseline_problems(run, revision, failed_only=True) if run.get("project_baselines") else []
    baselines_ok = not failed_baselines
    baseline_passed_count = sum(
        1 for item in (run.get("baseline_results") or {}).values()
        if isinstance(item, dict) and item.get("status") == "passed" and item.get("revision") == revision
    )

    # Current unresolved issues from QA, experience, peer review, and failed baselines.
    verdict = qa if qa else experience
    if experience and not experience.get("passed"):
        verdict = experience
    combined_issues = list(peer_findings(run, storage))
    if failed_baselines:
        combined_issues.extend(dict(severity="major", detail="项目回归：" + text) for text in failed_baselines)
    if verdict and not verdict.get("passed"):
        combined_issues.extend(verdict.get("issues") or [])

    blockers = sum(1 for item in combined_issues if item.get("severity") == "blocker")
    majors = sum(1 for item in combined_issues if item.get("severity") == "major")
    minors = sum(1 for item in combined_issues if item.get("severity") == "minor")
    issue_ids = sorted({issue_identity(item) for item in combined_issues if item.get("detail")})

    # Playtest positive assertions & visual production rubric scores at current revision.
    playtests = []
    if experience and experience.get("revision") == revision:
        playtests = experience.get("evidence") or []
    else:
        for task in active:
            for entry in task.get("playtests") or []:
                if entry.get("revision") == revision:
                    playtests.append(entry)
    playtest_checks_passed = sum(
        1 for entry in playtests if entry.get("ok")
        for check in (entry.get("checks") or [])
        if check.get("passed") and check.get("operator") != "unchanged"
    )
    rubric_by_device: dict[str, int] = {}
    for entry in playtests:
        rubric = (entry.get("visual_review") or {}).get("production_rubric") or {}
        if rubric and all(isinstance(v, dict) and isinstance(v.get("score"), int) for v in rubric.values()):
            rubric_by_device[entry.get("device", "unknown")] = sum(v["score"] for v in rubric.values())
    visual_rubric_score = sum(rubric_by_device.values())

    acceptance_passed = 0
    if qa:
        acceptance_passed = sum(
            1 for row in (qa.get("acceptance_results") or [])
            if row.get("status") == "passed" and row.get("revision") == revision
        )

    evaluated = bool(
        delivery_passed
        or (qa and (qa.get("revision") == revision or bool(qa.get("issues")) or qa.get("passed") is not None))
        or (experience and experience.get("revision") == revision)
        or bool(latest_checks)
    )

    metrics = {
        "revision": revision,
        "evaluated": evaluated,
        "delivery_passed": bool(delivery_passed),
        "engine_ok": bool(engine_ok),
        "baselines_ok": bool(baselines_ok),
        "baseline_passed_count": baseline_passed_count,
        "blocker_count": blockers,
        "major_count": majors,
        "minor_count": minors,
        "visual_rubric_score": visual_rubric_score,
        "acceptance_passed": acceptance_passed,
        "playtest_checks_passed": playtest_checks_passed,
        "issue_ids": issue_ids,
    }
    return metrics


def rank_tuple(metrics: dict) -> tuple:
    """Higher tuple is strictly better."""
    return (
        int(bool(metrics.get("delivery_passed"))),
        int(bool(metrics.get("engine_ok"))),
        int(bool(metrics.get("baselines_ok"))),
        int(metrics.get("baseline_passed_count", 0)),
        -int(metrics.get("blocker_count", 0)),
        -int(metrics.get("major_count", 0)),
        int(metrics.get("visual_rubric_score", 0)),
        int(metrics.get("acceptance_passed", 0)),
        int(metrics.get("playtest_checks_passed", 0)),
        -int(metrics.get("minor_count", 0)),
    )


def classify_transition(champion: dict, candidate: dict) -> dict:
    """Compare candidate against retained champion under a strict regression floor."""
    floor_reasons = []
    if champion.get("engine_ok") and not candidate.get("engine_ok"):
        floor_reasons.append("原本可运行的工程校验或运行检查失败")
    if champion.get("baselines_ok") and not candidate.get("baselines_ok"):
        floor_reasons.append("原有项目回归基线退化")
    if candidate.get("blocker_count", 0) > champion.get("blocker_count", 0):
        floor_reasons.append(f"blocker 问题从 {champion.get('blocker_count', 0)} 个增至 {candidate.get('blocker_count', 0)} 个")

    floor_regressed = bool(floor_reasons)
    champ_rank = rank_tuple(champion)
    cand_rank = rank_tuple(candidate)
    promoted = (not floor_regressed) and (cand_rank > champ_rank)
    regressed = floor_regressed or (cand_rank < champ_rank)
    return {
        "promoted": promoted,
        "regressed": regressed,
        "critical_regression": floor_regressed,
        "reasons": floor_reasons,
    }


def _checkpoints_dir(storage, pid: str, run_id: str) -> Path:
    return rollout_dir(storage, pid, run_id) / "checkpoints"


def capture_checkpoint_snapshot(storage, pid: str, run_id: str, checkpoint_id: str) -> dict:
    """Snapshot the current authoring game files into the run's private checkpoint store."""
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", checkpoint_id):
        raise ValueError("检查点标识无效")
    root = _checkpoints_dir(storage, pid, run_id)
    blobs = root / "blobs"
    blobs.mkdir(parents=True, exist_ok=True)
    files: dict[str, dict] = {}
    checked_revision = storage.game_revision(pid)
    for rel in storage.revision_files(pid, authoring_only=True):
        data, digest = storage.read_game_bytes_snapshot(pid, rel)
        blob = safe_join(blobs, digest)
        if not blob.is_file():
            _atomic_write(blob, data)
        files[rel] = {"hash": digest, "size": len(data)}
    manifest = {
        "id": checkpoint_id,
        "revision": checked_revision,
        "source_revision": manifest_revision(files),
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
    state = run.setdefault("champion", {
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
    })
    checkpoint_id = f"cp_{len(state['checkpoints']):02d}_r{round_no}"
    capture_checkpoint_snapshot(storage, pid, run["id"], checkpoint_id)

    if state["best_metrics"] is None:
        transition = {"promoted": True, "regressed": False, "critical_regression": False, "reasons": []}
        state.update(
            best_id=checkpoint_id,
            best_round=round_no,
            best_revision=metrics["revision"],
            best_qa_id=run.get("final_qa_id"),
            best_playtest_id=run.get("final_playtest_id"),
            best_metrics=metrics,
            stale_checkpoints=0,
        )
    else:
        transition = classify_transition(state["best_metrics"], metrics)
        if transition["promoted"]:
            state.update(
                best_id=checkpoint_id,
                best_round=round_no,
                best_revision=metrics["revision"],
                best_qa_id=run.get("final_qa_id"),
                best_playtest_id=run.get("final_playtest_id"),
                best_metrics=metrics,
                stale_checkpoints=0,
            )
        else:
            state["stale_checkpoints"] = int(state.get("stale_checkpoints", 0)) + 1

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
        "stale_checkpoints": state["stale_checkpoints"],
        "at": now(),
    }
    state["checkpoints"].append(entry)
    return entry


def check_saturation_stop(run: dict, *, patience: int = DEFAULT_PATIENCE) -> tuple[bool, str]:
    """Decide whether iterative repair has saturated, enforcing a code-level evaluation veto."""
    state = run.get("champion") or {}
    checkpoints = state.get("checkpoints") or []
    stale = int(state.get("stale_checkpoints", 0))
    if patience <= 0 or stale < patience or len(checkpoints) <= patience:
        return False, ""
    latest = checkpoints[-1]
    if not (latest.get("metrics") or {}).get("evaluated"):
        reason = "最新检查点缺少有效验收结果，否决饱和早停"
        state.setdefault("stop_vetoes", []).append({"checkpoint_id": latest["id"], "reason": reason, "at": now()})
        return False, reason
    reason = (
        f"连续 {stale} 轮修复未超越最佳检查点 {state['best_id']}"
        f"（第 {state['best_round']} 轮），判定进入收益饱和并停止继续修改"
    )
    state["stopped_reason"] = reason
    return True, reason
