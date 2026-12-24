"""One current delivery verdict, shared by preview, export and the creator UI.

A historical pass belongs to its run and revision. It cannot hide a newer failed
attempt, a restored snapshot, or a change to files/model provenance.
"""
from .history import evidence_revision
from .project_baselines import baseline_problems
from .capabilities import engineer_for
from .run_status import EXECUTING


def current_delivery(store, pid, *, revision=None):
    return delivery_snapshot(store, pid, revision=revision)[0]


def delivery_snapshot(store, pid, *, revision=None):
    project = store.get_project(pid)
    revision = revision or store.game_revision(pid, verify_content=True)
    result = dict(accepted=False, state="unverified", current_revision=revision,
                  current_source_revision=store.source_revision(pid), run_id=None,
                  version_id=None, acceptance=None, results=[], issues=[],
                  reason="当前版本尚无验证结果。")
    if project["engine"] == "dsl":
        from .web_artifact import web_build_files
        result["target"] = "web"
        try:
            web_build_files(store, pid, revision)
        except ValueError as error:
            result["build_issue"] = str(error)
    versions = store.history.list(pid)
    by_id = {v["id"]: v for v in versions}
    audit, seen, cursor = [], set(), store.history.lineage(pid)[0]
    while cursor in by_id and cursor not in seen:
        seen.add(cursor)
        audit.append(by_id[cursor])
        # parent_id records operation order; restored_from records content origin
        # and would skip the restore boundary that must invalidate an old pass.
        cursor = by_id[cursor].get("parent_id")
    latest = store.run_index.latest_delivery(pid)
    if latest:
        run = store.find_run(latest["id"], include_events=False)
        if run["project_id"] != pid:
            raise ValueError("交付记录与项目不匹配，请刷新后重试。")
        version = next((v for v in versions if v.get("run_id") == run["id"] and v["kind"] == "run_end"), None)
        frozen = run.get("verification") or {}
        checked = frozen.get("expected_revision") or run.get("delivery_revision")
        if not checked and version:
            checked = evidence_revision(version)
        result.update(run_id=run["id"], version_id=version["id"] if version else None,
                      acceptance=run.get("acceptance"), purpose=run.get("purpose", "creation"),
                      checked_revision=checked, contract_origin=frozen.get("contract_origin", "before_creation"))
        tasks = [t for t in run.get("tasks", []) if not t.get("superseded")]
        qa = next((t.get("qa") for t in tasks if t["id"] == run.get("final_qa_id")), None) or {}
        experience = next((t.get("experience") for t in tasks if t["id"] == run.get("final_playtest_id")), None) or {}
        result["results"] = qa.get("acceptance_results", [])
        result["issues"] = [*experience.get("issues", []), *qa.get("issues", [])]
        # Incremental QA already includes its baseline failures, possibly
        # corroborating an input assertion and a screenshot in a single issue.
        reported = run.get("maker_plan") and not run.get("agent_game_gate") and any(
            f["level"] == "P0" and "baseline" in f.get("areas", [f["area"]]) for f in qa.get("findings", ()))
        if run.get("project_baselines") and not reported:
            result["issues"].extend(dict(severity="major", owner=engineer_for(project["engine"]),
                                         detail="项目回归：" + problem)
                                    for problem in baseline_problems(run, revision, failed_only=True))
        # A restore creates a new delivery boundary even when its bytes match an
        # old accepted snapshot. The old snapshot remains historical evidence.
        boundary = version["id"] if version else run.get("base_version_id")
        after_restore = False
        if boundary:
            for entry in audit:
                if entry["id"] == boundary:
                    break
                if entry["kind"] == "restore":
                    after_restore = True
                    break
        result["repair_draft"] = run.get("repair_draft")
        if run.get("tuning_publication", {}).get("sync") == "pending":
            result.update(state="incomplete", reason="已发布的调参版本待同步，请恢复本次运行。")
        elif (checked and checked != revision) or after_restore or frozen.get("stale"):
            result.update(state="stale", reason="工程内容、模型来源或恢复记录已变化，请验证当前版本。")
        elif run["status"] in EXECUTING:
            result.update(state="checking" if frozen or run.get("final_qa_id") else "unverified",
                          reason="正在检查固定版本。" if frozen else "创作正在进行，交付验证尚未完成。")
        elif checked and result.get("build_issue"):
            result.update(state="stale", reason=result["build_issue"])
        elif checked and store.history._evidence(run, revision)["accepted"] and not run.get("history_error"):
            from .visual import validate_visual_sources
            try:
                if run.get("tuning_contract"):
                    from .runtime.tuning_integration import verified_reports
                    verified_reports(store, run, revision)
                evidence = {url for row in result["results"] if row.get("expect") and row["required"] for url in row["evidence"]}
                rule_check = qa.get("rule_evidence_version") == 1
                originals = []
                entries = experience.get("evidence", [])
                if run.get("maker_plan") and not run.get("agent_game_gate"):
                    if not entries or not experience.get("evidence_ids"):
                        raise ValueError("当前版本的实拍证据缺失")
                    evidence.update(url for row in result["results"] if row["method"] == "playtest" for url in row["evidence"])
                if evidence and not entries:
                    entries = [entry for task in tasks if task["id"] == run.get("final_qa_id")
                               for entry in task.get("playtests", []) if entry.get("report_url") in evidence]
                for entry in entries:
                    if run.get("agent_game_gate") or run.get("maker_plan") or entry.get("report_url") in evidence:
                        from .tools.playtest import verify_playtest_files
                        report = verify_playtest_files(store, pid, entry)
                        if rule_check:
                            originals.append(report)
                        evidence.discard(report.get("report_url"))
                    else:
                        validate_visual_sources(store, pid, entry.get("visual_review"))
                if evidence:
                    raise ValueError("固定断言的原始试玩报告缺失")
                if rule_check:
                    from .runtime.rule_evidence import verify_saved
                    rules = [r for r in result["results"] if r["id"].startswith("rule_") and r["method"] == "playtest"]
                    verify_saved(run, originals, revision, rules)
            except (ValueError, OSError, KeyError):
                result.update(state="incomplete", reason="已保存的视觉证据或试玩报告缺失或发生变化，请重新验证。")
            else:
                result.update(accepted=True, state="passed", reason="已通过所列范围的验证；范围外行为仍需另行检查。")
        elif frozen or qa or experience or run["status"] in {"failed", "incomplete", "interrupted", "cancelled"}:
            failed = (run["status"] == "failed"
                      or any(i.get("severity") in {"blocker", "major"} and i.get("owner") != "human" for i in result["issues"])
                      or any(r.get("status") == "failed" for r in result["results"]))
            result.update(state="failed" if failed else "incomplete",
                          reason=run.get("error") or run.get("history_error") or
                          ("验证发现问题，请查看证据。" if failed else "验证证据不完整或仍需人工确认。"))
        return result, run
    # Compatibility with snapshots whose run files were not retained. Do not
    # search for any historical pass: only the newest delivery boundary counts.
    boundary = next((v for v in audit if v["kind"] in {"run_end", "restore", "template", "example"}), None)
    if boundary:
        result.update(version_id=boundary["id"], checked_revision=evidence_revision(boundary))
        if boundary["kind"] == "restore" or evidence_revision(boundary) != revision:
            result.update(state="stale", reason="历史快照不代表当前版本已通过验证。")
        elif boundary.get("accepted"):
            # Without the original run, keep the stored verdict historical. It
            # cannot be re-evaluated against today's source and evidence gates.
            result["reason"] = "保留了历史通过快照，但缺少原始运行，请重新验证当前版本。"
    return result, None
