"""Controlled tests for blind visual recheck, code map / static view, and champion evolution."""
import asyncio
import io
import json

import pytest
from PIL import Image

from conftest import call, reply, role_of, tool_results
from ruojing.acceptance import contract_hash
from ruojing.code_view import (
    extract_notes_from_text,
    load_project_map_notes,
    merge_project_map,
    render_project_map,
    render_static_view,
    save_project_map_notes,
    scan_project_map,
    scan_static_view,
    take_project_map_notes,
)
from ruojing.runtime.evolution import (
    capture_checkpoint_snapshot,
    check_saturation_stop,
    evaluate_checkpoint,
    format_fix_instructions,
    prioritize_owner_issues,
    record_champion_checkpoint,
    restore_checkpoint_snapshot,
)
from ruojing.runtime.failures import issue_identity, refresh as refresh_failures
from ruojing.runtime.team import Team
from ruojing.storage import FileConflictError, _atomic_write
from ruojing.tools.playtest import VisualReviewArgs, review_playtest
from ruojing.visual import attempted_visual_issues, read_image, synthesize_recheck_verdict
from ruojing.visual_diff import frame_mad, screen_frame_pairs


def _png(color, size=(160, 90)):
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format="PNG")
    return buf.getvalue()


def test_blind_recheck_arithmetic_five_states():
    assert synthesize_recheck_verdict("gone", attempted=True) == "fixed"
    assert synthesize_recheck_verdict("gone", attempted=None) == "fixed"
    assert synthesize_recheck_verdict("gone", attempted=False) == "fixed_incidentally"
    assert synthesize_recheck_verdict("still_there", attempted=True) == "failed"
    assert synthesize_recheck_verdict("still_there", attempted=None) == "failed"
    assert synthesize_recheck_verdict("still_there", attempted=False) == "not_attempted"
    assert synthesize_recheck_verdict("not_exercised", attempted=True) == "unobserved"
    assert synthesize_recheck_verdict("not_exercised", attempted=False) == "unobserved"
    with pytest.raises(ValueError):
        synthesize_recheck_verdict("maybe", attempted=True)


def test_review_playtest_blind_observations_and_silence_stays_open(services):
    response = dict(observations="查看画面", issues=[], limitations="静态图无法判断帧率", assessments=[])
    svc = services(lambda messages, tools: reply(json.dumps(response, ensure_ascii=False)))
    pid = svc.storage.create_project("盲审测试", "web", "2d")["id"]
    svc.storage.write_game_file(pid, "src/main.js", "function draw(ctx){ ctx.fillRect(0,0,10,10); }\n")
    svc.storage.write_game_bytes(pid, "assets/unused_hero.png", _png("red"))

    from ruojing.runtime.tools import ToolContext
    ctx = ToolContext(svc, pid, role="playtester")
    ev1 = "pt_" + "1" * 32
    d1 = svc.storage.project_dir(pid) / f"runtime/playtests/{ev1}"
    _atomic_write(d1 / "frame-0.png", _png("red"))
    _atomic_write(d1 / "frame-1.png", _png("blue"))
    frames1 = [
        dict(file="frame-0.png", label="开始", step_index=0, **read_image(d1 / "frame-0.png")[1]),
        dict(file="frame-1.png", label="局内", step_index=1, **read_image(d1 / "frame-1.png")[1]),
    ]
    rec1 = dict(id=ev1, directory=f"runtime/playtests/{ev1}", device="desktop", name="主流程", ok=True,
                revision=svc.storage.game_revision(pid), errors=[], screenshots=frames1,
                report_url=f"/files/{pid}/runtime/playtests/{ev1}/report.json",
                scenario=dict(name="主流程", device="desktop", steps=[dict(action="click", label="开始")]),
                checks=[dict(area="start", passed=True)], input_actions=["click"])
    _atomic_write(d1 / "report.json", json.dumps(rec1).encode())
    ctx.state["playtests"] = {ev1: rec1}

    # First review records 3 issues on two frames.
    response["issues"] = [
        dict(severity="major", owner="web_engineer", detail="开始按钮被遮挡", frame="frame-0.png"),
        dict(severity="major", owner="web_engineer", detail="生命值文字裁切", frame="frame-1.png"),
        dict(severity="major", owner="web_engineer", detail="计分板重叠", frame="frame-1.png"),
    ]
    asyncio.run(review_playtest(ctx, VisualReviewArgs(evidence_id=ev1, focus="检查首屏和局内")))
    first_prompt = svc.model.requests[-1]["messages"][0]["content"][0]["text"]
    assert "盲审原则" in first_prompt
    assert "抗时序抖动说明" in first_prompt
    assert "unused_hero.png" in first_prompt
    assert rec1["visual_review"]["static_facts"]["images"]["unreferenced"] == ["assets/unused_hero.png"]
    saved_issues = rec1["visual_review"]["issues"]
    id_btn, id_hp, id_score = [item["id"] for item in saved_issues]

    # Next revision + blind recheck with mixed attempt map:
    # id_btn: attempted=True, observed=gone -> fixed
    # id_hp: attempted=False, observed=still_there -> not_attempted (stays open)
    # id_score: omitted by model -> unobserved (stays open, silence never clears!)
    svc.storage.write_game_file(pid, "src/main.js", "function draw(ctx){ ctx.fillRect(0,0,20,20); }\n")
    ev2 = "pt_" + "2" * 32
    d2 = svc.storage.project_dir(pid) / f"runtime/playtests/{ev2}"
    _atomic_write(d2 / "frame-0.png", _png("green"))
    _atomic_write(d2 / "frame-1.png", _png("white"))
    frames2 = [
        dict(file="frame-0.png", label="开始", step_index=0, **read_image(d2 / "frame-0.png")[1]),
        dict(file="frame-1.png", label="局内", step_index=1, **read_image(d2 / "frame-1.png")[1]),
    ]
    rec2 = dict(id=ev2, directory=f"runtime/playtests/{ev2}", device="desktop", name="主流程", ok=True,
                revision=svc.storage.game_revision(pid), errors=[], screenshots=frames2,
                report_url=f"/files/{pid}/runtime/playtests/{ev2}/report.json",
                scenario=rec1["scenario"], checks=[dict(area="start", passed=True)], input_actions=["click"])
    _atomic_write(d2 / "report.json", json.dumps(rec2).encode())
    ctx.state["visual_obligations"] = saved_issues
    ctx.state["visual_recheck_attempts"] = {id_btn: True, id_hp: False, id_score: True}
    ctx.state["playtests"] = {ev2: rec2}

    response["issues"] = []
    response["issue_observations"] = [
        dict(issue_id=id_btn, observed="gone", frame="frame-0.png", reason="同位置开始按钮完整露出，无面板遮挡"),
        dict(issue_id=id_hp, observed="still_there", frame="frame-1.png", reason="右上角生命值文字右端依然被裁切"),
    ]
    out = asyncio.run(review_playtest(ctx, VisualReviewArgs(evidence_id=ev2, focus="复查界面")))
    second_content = svc.model.requests[-1]["messages"][0]["content"]
    text_parts = [part["text"] for part in second_content if part["type"] == "text"]
    assert any("早期记录对照画面" in t for t in text_parts)
    assert not any("修复前截图" in t for t in text_parts)

    verdicts = {row["issue_id"]: row for row in rec2["visual_review"]["recheck_verdicts"]}
    assert verdicts[id_btn]["verdict"] == "fixed"
    assert verdicts[id_hp]["verdict"] == "not_attempted"
    assert verdicts[id_score]["verdict"] == "unobserved"
    assert verdicts[id_score]["observed"] == "not_exercised"
    statuses = {item["id"]: item["status"] for item in rec2["visual_review"]["issues"]}
    assert statuses == {id_btn: "fixed", id_hp: "open", id_score: "open"}
    payload = json.loads(out.text)
    assert "static_facts" not in payload
    assert len(payload["recheck_verdicts"]) == 3


def test_attempted_visual_issues_distinguishes_targeted_edited_and_deferred():
    obligations = [
        {"id": "vi_a", "origin": {"evidence_id": "pt_1"}},
        {"id": "vi_b", "origin": {"evidence_id": "pt_1"}},
        {"id": "vi_c", "origin": {"evidence_id": "pt_1"}},
    ]
    tasks = [
        {"id": "pt1", "role": "playtester", "playtests": [{"id": "pt_1"}]},
        {"id": "fix1_web", "role": "web_engineer", "recovery_round": "fix:1",
         "visual_issue_ids": ["vi_a"], "changes": [{"path": "src/main.js", "edits": 1}]},
        {"id": "fix1_art", "role": "artist", "recovery_round": "fix:1",
         "visual_issue_ids": ["vi_b"], "changes": []},
        {"id": "pt2", "role": "playtester"},
    ]
    attempts = attempted_visual_issues(tasks, obligations, until="pt2")
    assert attempts == {"vi_a": True, "vi_b": False, "vi_c": False}


def test_frame_mad_and_deterministic_screening(tmp_path):
    a, b, c = tmp_path / "a.png", tmp_path / "b.png", tmp_path / "c.png"
    a.write_bytes(_png((10, 10, 10)))
    b.write_bytes(_png((11, 11, 11)))
    c.write_bytes(_png((200, 200, 200)))
    assert frame_mad(a, b) < 2.0
    assert frame_mad(a, c) > 100.0
    rows = screen_frame_pairs([
        {"id": "flat1", "before": a, "after": b},
        {"id": "real", "before": a, "after": c},
        {"id": "flat2", "before": a, "after": b},
    ], threshold=3.0, max_events=2)
    assert [r["id"] for r in rows if r["show"]] == ["real"]
    flat_rows = screen_frame_pairs([
        {"id": "s0", "before": a, "after": b},
        {"id": "s1", "before": a, "after": b},
        {"id": "s2", "before": a, "after": b},
    ], threshold=3.0)
    assert [r["id"] for r in flat_rows if r["show"]] == ["s0", "s2"]


def test_project_map_and_static_view_scan_persist_and_detect_drift(services):
    svc = services(lambda m, t: reply("ok"))
    pid = svc.storage.create_project("代码地图", "web", "2d")["id"]
    root = svc.storage.game_dir(pid)
    svc.storage.write_game_file(pid, "src/main.js", (
        "// 启动新局\nfunction startGame() {\n  return 1;\n}\n\n"
        "const updateLoop = (dt) => {\n  ctx.fillRect(0, 0, 10, 10);\n  ctx.drawImage(hero, 0, 0);\n};\n"
    ))
    svc.storage.write_game_file(pid, "vendor/lib.js", "function ignoredVendorFunc() {}\n")
    svc.storage.write_game_bytes(pid, "assets/hero.png", _png("blue"))
    svc.storage.write_game_bytes(pid, "assets/orphan_enemy.png", _png("red"))
    svc.storage.write_game_bytes(pid, "assets/preview.png", _png("green"))
    svc.storage.write_game_file(pid, "game-assets.json", '{"slots":[{"path":"assets/orphan_enemy.png"}]}')

    rev_before = svc.storage.game_revision(pid)
    skel = scan_project_map(root)
    assert "src/main.js" in skel["files"]
    assert "vendor/lib.js" not in skel["files"]
    names = [s["name"] for s in skel["files"]["src/main.js"]["symbols"]]
    assert names == ["startGame", "updateLoop"]

    extracted = extract_notes_from_text('完成。\nproject_map: {"src/main.js::updateLoop": "主循环绘制", "src/main.js::fake": "不存在"}')
    merged, added = take_project_map_notes(merge_project_map(skel, {}), extracted)
    assert added == 1
    assert set(merged["notes"]) == {"src/main.js::updateLoop"}
    save_project_map_notes(svc.storage, pid, "run_map_1", merged)
    # Persisting notes outside game/ must never change game_revision.
    assert svc.storage.game_revision(pid) == rev_before

    # Shift line numbers and delete startGame; saved annotation follows updateLoop and detects lost note.
    svc.storage.write_game_file(pid, "src/main.js", "\n\n\nconst updateLoop = (dt) => {\n  ctx.fillRect(0, 0, 10, 10);\n  ctx.drawImage(hero, 0, 0);\n};\n")
    saved = load_project_map_notes(svc.storage, pid, "run_map_1")
    saved["src/main.js::startGame"] = "旧入口"
    merged2 = merge_project_map(scan_project_map(root), saved)
    assert merged2["lost_notes"] == ["src/main.js::startGame"]
    rendered = render_project_map(merged2)
    assert "4-7 updateLoop：主循环绘制" in rendered
    assert "startGame" in rendered and "已删除或改名" in rendered

    facts = scan_static_view(root, "web")
    assert facts["images"]["total"] == 2  # preview.png skipped
    assert facts["images"]["unreferenced"] == ["assets/orphan_enemy.png"]  # game-assets.json excluded from code refs
    assert facts["drawing"]["primitive_calls"] == 1
    assert facts["drawing"]["authored_calls"] == 1
    assert facts["drawing"]["authored_ratio"] == 0.5
    assert facts["emoji"] == {"count": 0, "locations": []}
    assert "未引用：assets/orphan_enemy.png" in render_static_view(facts)

    svc.storage.write_game_file(pid, "src/hud.js", (
        "// 注释里的 🐉 不算源码占位\n"
        "export const ICON = '🗡️';\n"
        "export const ENEMY = '👾';\n"
    ))
    svc.storage.write_game_file(pid, "index.html", "<!-- 🚀 -->\n<div>🏆</div>\n")
    facts2 = scan_static_view(root, "web")
    assert facts2["emoji"]["count"] == 3
    assert set(facts2["emoji"]["locations"]) == {"src/hud.js:2", "src/hud.js:3", "index.html:2"}
    rendered_facts2 = render_static_view(facts2)
    assert "源码表情符号：3 处" in rendered_facts2 and "src/hud.js:2" in rendered_facts2


def test_symbol_definition_and_cross_file_reference_navigation(services):
    from ruojing.code_view import find_symbol_definitions, find_symbol_references, navigate_symbol

    svc = services(lambda m, t: reply("ok"))
    pid = svc.storage.create_project("符号导航", "web", "2d")["id"]
    root = svc.storage.game_dir(pid)
    svc.storage.write_game_file(pid, "src/player.js", (
        "// 玩家跳跃\nfunction jumpPlayer(state) {\n  return state.vy = -10;\n}\n"
    ))
    svc.storage.write_game_file(pid, "src/input.js", (
        "import { jumpPlayer } from './player.js';\n"
        "function handleKey(state) {\n  jumpPlayer(state);\n  const jumpPlayerCopy = 1;\n}\n"
    ))

    defs = find_symbol_definitions(root, "jumpPlayer")
    assert len(defs) == 1
    assert defs[0]["path"] == "src/player.js" and defs[0]["line"] == 2
    assert defs[0]["doc"] == "玩家跳跃"

    refs = find_symbol_references(root, "jumpPlayer")
    assert [(item["path"], item["line"]) for item in refs] == [
        ("src/input.js", 1),
        ("src/input.js", 3),
    ]
    assert all(not item["is_definition"] for item in refs)

    nav = navigate_symbol(root, "jumpPlayer")
    assert nav["definition_count"] == 1 and nav["reference_count"] == 2
    assert find_symbol_definitions(root, "JUMPPLAYER")[0]["name"] == "jumpPlayer"
    assert find_symbol_references(root, "invalid-ident!") == []

    from ruojing.code_view import render_symbol_navigation
    hint = render_symbol_navigation(root, "请修复 jumpPlayer 跳跃高度异常")
    assert "# 关键符号引用导航（自动扫描）" in hint
    assert "`jumpPlayer` 定义：src/player.js:2" in hint
    assert "引用：src/input.js:1, src/input.js:3" in hint
    assert render_symbol_navigation(root, "不涉及任何已知符号") == ""


def test_incremental_symbol_index_csharp_and_navigation_tools(services):
    import asyncio
    from ruojing.code_view import get_symbol_index
    from ruojing.runtime.tools import ToolContext, registry

    svc = services(lambda m, t: reply("ok"))
    pid = svc.storage.create_project("增量符号图", "web", "2d")["id"]
    root = svc.storage.game_dir(pid)
    svc.storage.write_game_file(pid, "src/PlayerController.cs", (
        "// 角色控制器\npublic class PlayerController {\n"
        "    public void ApplyDamage(int amount) {\n        hp -= amount;\n    }\n}\n"
    ))
    svc.storage.write_game_file(pid, "src/Combat.cs", (
        "public class Combat {\n    public void Hit(PlayerController p) { p.ApplyDamage(5); }\n}\n"
    ))

    idx = get_symbol_index(root)
    defs = idx.goto_definition("ApplyDamage")
    assert len(defs) == 1 and defs[0]["path"] == "src/PlayerController.cs" and defs[0]["line"] == 3
    initial_parses = idx.parse_count
    assert initial_parses == 2

    # Second query without file changes should not re-parse any file.
    refs = idx.goto_references("ApplyDamage")
    assert [(r["path"], r["line"]) for r in refs] == [("src/Combat.cs", 2)]
    assert idx.parse_count == initial_parses

    # Updating a single file triggers incremental FileEvent re-parse for only that file.
    svc.storage.write_game_file(pid, "src/Combat.cs", (
        "public class Combat {\n    public void Hit(PlayerController p) {\n        p.ApplyDamage(5);\n        p.ApplyDamage(10);\n    }\n}\n"
    ))
    assert idx.parse_count == initial_parses + 1
    refs2 = idx.goto_references("ApplyDamage")
    assert [(r["path"], r["line"]) for r in refs2] == [("src/Combat.cs", 3), ("src/Combat.cs", 4)]
    assert idx.parse_count == initial_parses + 1

    # Read-only tools goto_definition and goto_references work end-to-end.
    ctx = ToolContext(svc, pid, role="web_engineer")
    ok_def, out_def = asyncio.run(registry.call(ctx, "goto_definition", {"symbol": "ApplyDamage"}, ["goto_definition"]))
    assert ok_def and "src/PlayerController.cs:3-" in out_def.text
    ok_ref, out_ref = asyncio.run(registry.call(ctx, "goto_references", {"symbol": "ApplyDamage"}, ["goto_references"]))
    assert ok_ref and "src/Combat.cs:3:" in out_ref.text and "src/Combat.cs:4:" in out_ref.text

    # Deleting a file drops its references immediately via FileEvent.
    _, _, rev = svc.storage.read_game_file_page(pid, "src/Combat.cs", 0, 1)
    svc.storage.delete_game_file(pid, "src/Combat.cs", expected_revision=rev)
    assert idx.goto_references("ApplyDamage") == []


def test_focused_repair_dispatch_prioritizes_primary_defers_overflow_and_flags_repeats(services):
    issues = [
        dict(severity="major", owner="web_engineer", detail="菜单字体偏小", path="src/ui.js"),
        dict(severity="blocker", owner="web_engineer", detail="按下空格角色未跳跃", path="src/player.js"),
        dict(severity="major", owner="web_engineer", detail="落地碰撞高度偏低", path="src/player.js"),
        dict(severity="major", owner="web_engineer", detail="计分条背景缺失", path="src/hud.js"),
        dict(severity="major", owner="web_engineer", detail="结算弹窗缺少标题", path="src/end.js"),
    ]
    run = dict(id="r1", tasks=[
        dict(id="qa0", role="qa", status="completed", qa=dict(passed=False, issues=[issues[1]])),
        dict(id="fix1", role="web_engineer", status="completed", recovery_round="fix:1",
             failure_ids=[issue_identity(issues[1])], changes=[dict(path="src/player.js", edits=1)]),
        dict(id="fix2", role="web_engineer", status="completed", recovery_round="fix:2",
             failure_ids=[issue_identity(issues[1])], changes=[dict(path="src/player.js", edits=1)]),
    ])
    ev = refresh_failures(run)
    # Mid-budget round defers overflow beyond 1 primary + 2 concurrent, preferring same path first.
    plan = prioritize_owner_issues(issues, ev, round_no=1, max_fixes=4, max_concurrent=2)
    assert plan["primary"]["detail"] == "按下空格角色未跳跃"
    assert plan["concurrent"][0]["detail"] == "落地碰撞高度偏低"
    assert len(plan["selected"]) == 3 and len(plan["deferred"]) == 2
    text = format_fix_instructions(plan)
    assert "[主目标]" in text and "已尝试 2 次未解" in text and "本轮暂缓项" in text
    # Final round includes every remaining issue without deferring.
    final_plan = prioritize_owner_issues(issues, ev, round_no=4, max_fixes=4, max_concurrent=2)
    assert len(final_plan["selected"]) == 5 and not final_plan["deferred"]


def test_champion_snapshot_restores_cleanly_without_breaking_undo_lineage(services):
    svc = services(lambda m, t: reply("ok"))
    pid = svc.storage.create_project("快照恢复", "web", "2d")["id"]
    svc.storage.write_game_file(pid, "src/main.js", "const v = 0;\n")
    base = svc.storage.history.capture(pid, kind="run_start", label="运行前")

    svc.storage.write_game_file(pid, "src/main.js", "const v = 1; // healthy\n")
    cp = capture_checkpoint_snapshot(svc.storage, pid, "run_cp_1", "cp_00_r0")
    svc.storage.write_game_file(pid, "src/main.js", "const v = 2; // broken\n")
    svc.storage.write_game_file(pid, "src/extra.js", "broken()\n")

    restored = restore_checkpoint_snapshot(svc.storage, pid, "run_cp_1", "cp_00_r0")
    assert restored["revision"] == cp["revision"]
    assert "healthy" in (svc.storage.game_dir(pid) / "src/main.js").read_text("utf-8")
    assert not (svc.storage.game_dir(pid) / "src/extra.js").exists()

    # Recording run_end after champion restore keeps undo_preview working cleanly.
    svc.storage.history.capture(pid, kind="run_end", label="完成", run=dict(id="run_cp_1", project_id=pid, status="incomplete", tasks=[]),
                                parent_id=base["id"])
    preview = svc.storage.history.undo_preview(pid)
    assert preview is not None and preview["base_id"] == base["id"]


@pytest.mark.parametrize("external", [False, True])
def test_checkpoint_conflict_and_interrupted_batch_preserve_source(services, monkeypatch, external):
    store = services(lambda *_: reply("ok")).storage
    pid = store.create_project("可恢复回退", "web", "2d")["id"]
    store.write_game_file(pid, "a.js", "good")
    store.write_game_file(pid, "b.js", "good")
    capture_checkpoint_snapshot(store, pid, "run_restore", "best")
    store.write_game_file(pid, "a.js", "new")
    revision = store.game_revision(pid)
    store.write_game_file(pid, "b.js", "user edit")
    with pytest.raises(FileConflictError):
        restore_checkpoint_snapshot(store, pid, "run_restore", "best", expected_revision=revision)
    assert (store.game_dir(pid) / "b.js").read_text("utf8") == "user edit"

    def crash(project, writes, deletes):
        store.write_game_bytes(project, writes[0][0], writes[0][1], expected_revision=writes[0][2])
        raise OSError("interrupted")

    before = store.game_revision(pid)
    with monkeypatch.context() as patch:
        patch.setattr(store, "apply_game_changes", crash)
        with pytest.raises(OSError, match="interrupted"):
            restore_checkpoint_snapshot(store, pid, "run_restore", "best", expected_revision=before)
    assert store.game_revision(pid) != before
    if external:
        store.write_game_file(pid, "b.js", "later hand edit")
    store.history.recover_restore(pid)
    if external:
        assert store.read_game_file(pid, "a.js") == "new"
        assert store.read_game_file(pid, "b.js") == "later hand edit"
    else:
        assert store.game_revision(pid) == before
    assert not (store.history.root(pid) / "restore.json").exists()


def test_champion_requires_current_engine_baseline_and_acceptance_evidence(services):
    svc = services(lambda m, t: reply("ok"))
    store = svc.storage
    pid = store.create_project("检查点证据", "web", "2d")["id"]
    contract = dict(scope="game", criteria=[dict(id="score", required=True)])
    task = dict(id="qa", qa={})
    baselines = [dict(id=identity, revision=1, evidence_id=f"original_{identity}",
                      scenario=dict(name=identity, device="desktop")) for identity in ("start", "restart")]
    run = dict(id="run_evidence", tasks=[task], final_qa_id=task["id"], acceptance=contract,
               project_baselines=baselines, baseline_results={})

    def write_version(version):
        store.write_game_file(pid, "index.html", version)
        return store.game_revision(pid)

    def review(revision, *actions):
        task["qa"] = dict(passed=False, contract_hash=contract_hash(contract), checks={
            action: dict(ok=True, revision=revision) for action in actions
        }, acceptance_results=[dict(id="score", revision=revision, status="passed")])

    def baseline_result(identity, revision, status):
        return dict(status=status, run_id=run["id"], baseline_revision=1, revision=revision,
                    evidence_id=f"replay_{identity}", report_url="report.json")

    first = write_version("first")
    review(first, "validate")
    initial = record_champion_checkpoint(run, store, pid, label="未完成验收", round_no=0)
    assert not initial["promoted"] and run["champion"]["best_id"] is None

    review(first, "validate", "run")
    run["baseline_results"] = {"start": baseline_result("start", first, "passed"),
                               "restart": baseline_result("restart", first, "failed")}
    champion = record_champion_checkpoint(run, store, pid, label="已复现基线失败", round_no=0)
    assert champion["promoted"] and champion["metrics"]["evaluated"]
    assert not champion["metrics"]["baselines_ok"]

    second = write_version("second")
    task["qa"]["checks"]["validate"]["revision"] = second
    run["baseline_results"]["restart"] = dict(baseline_result("restart", second, "passed"), baseline_revision=2)
    run["baseline_results"]["unrelated"] = baseline_result("unrelated", second, "passed")
    candidate = record_champion_checkpoint(run, store, pid, label="当前版本缺少证据", round_no=1)
    coverage = candidate["metrics"]["coverage"]
    assert coverage["engine"] == {"validate": "passed", "run": "unverified"}
    assert coverage["baselines"] == {"start": "unverified", "restart": "unverified"}
    assert coverage["criteria"] == {"score": "unverified"}
    assert candidate["metrics"]["baseline_passed_count"] == 0
    assert not candidate["promoted"] and not candidate["regressed"]
    assert run["champion"]["best_id"] == champion["id"]

    # Swapping which baseline fails is a regression even though the aggregate pass count is unchanged.
    run["baseline_results"]["start"] = baseline_result("start", second, "failed")
    run["baseline_results"]["restart"] = baseline_result("restart", second, "passed")
    regressed = record_champion_checkpoint(run, store, pid, label="已确认退化", round_no=1)
    assert regressed["critical_regression"] and not regressed["metrics"]["evaluated"]
    assert any("基线退化（start）" in reason for reason in regressed["reasons"])

    review(second, "validate", "run")
    run["baseline_results"]["start"] = baseline_result("start", second, "passed")
    task["qa"]["contract_hash"] = "other_contract"
    assert not evaluate_checkpoint(run, store, pid)["evaluated"]
    task["qa"]["contract_hash"] = contract_hash(contract)
    verified = record_champion_checkpoint(run, store, pid, label="当前版本完成验收", round_no=1)
    assert verified["promoted"] and verified["metrics"]["baselines_ok"]
    assert run["champion"]["best_id"] == verified["id"]

    contract["goal"] = "用户补充后的验收目标"
    changed = record_champion_checkpoint(run, store, pid, label="变更验收清单", round_no=1)
    assert not changed["promoted"] and not changed["regressed"] and run["champion"]["best_id"] is None
    review(second, "validate", "run")
    replacement = record_champion_checkpoint(run, store, pid, label="新清单完成验收", round_no=1)
    assert replacement["promoted"] and run["champion"]["best_id"] == replacement["id"]


def test_champion_snapshot_cannot_bind_evidence_to_concurrent_edit(services, monkeypatch):
    svc = services(lambda m, t: reply("ok"))
    store = svc.storage
    pid = store.create_project("保存检查点期间改版", "web", "2d")["id"]
    store.write_game_file(pid, "index.html", "evaluated version")
    revision = store.game_revision(pid)
    run = dict(id="run_snapshot_revision", tasks=[dict(id="build", engine_checks={
        action: dict(ok=True, revision=revision) for action in ("validate", "run")
    })])
    read_snapshot = store.read_game_bytes_snapshot

    def edit_during_snapshot(project_id, path):
        data = read_snapshot(project_id, path)
        if path == "index.html":
            store.write_game_file(project_id, path, "edited during capture")
        return data

    monkeypatch.setattr(store, "read_game_bytes_snapshot", edit_during_snapshot)
    with pytest.raises(FileConflictError, match="保存检查点期间工程已改变"):
        record_champion_checkpoint(run, store, pid, label="初次验收", round_no=0)
    assert "champion" not in run


def test_goal_mode_restores_champion_on_critical_regression_and_stops_on_saturation(services, scripted_playtesting):
    """In goal_mode, a fix round that breaks the build triggers champion restore,
    and consecutive non-improving rounds trigger saturation early-stop before spending all 4 rounds."""
    qa_calls = 0

    async def build(pid, action, target=None):
        src = (svc.storage.game_dir(pid) / "src/main.js").read_text("utf-8", errors="replace")
        # Syntax validate passes, while runtime execution crashes on BROKEN_RUNTIME (classic behavioral regression).
        ok = True if action == "validate" else ("BROKEN_RUNTIME" not in src)
        return dict(ok=ok, action=action, log="ok" if ok else "runtime crash", artifacts=[], url=None)

    def script(messages, tools):
        nonlocal qa_calls
        if not tools:
            return reply("交付摘要")
        role = role_of(messages)
        done = tool_results(messages)
        user = messages[1]["content"] if len(messages) > 1 else ""
        if role.startswith("制作人"):
            return reply("", call("submit_plan", summary="测试计划", tasks=[
                dict(id="game", role="web_engineer", title="实现", instructions="写游戏")]))
        if role.startswith("HTML5"):
            if not done:
                return reply("", call("read_file", path="src/main.js"))
            if len(done) == 1:
                if "第 1 轮修复" in user:
                    # Round 1 introduces a runtime regression (validate passes, runtime crashes + blocker).
                    return reply("", call("write_file", path="src/main.js", content="function tick(){ BROKEN_RUNTIME(); }\n"),
                                 call("engine_validate"))
                if "第 2 轮修复" in user:
                    # Round 2 runs from the restored healthy champion, touches a comment without fixing the issue.
                    return reply("", call("write_file", path="src/main.js",
                                          content="function tick(){ return 1; } // retry2\n"),
                                 call("engine_validate"))
                return reply("", call("write_file", path="src/main.js",
                                      content="function tick(){ return 1; } // healthy\n"),
                             call("engine_validate"))
            return reply('完成。\nproject_map: {"src/main.js::tick": "核心步进"}')
        if role.startswith("QA"):
            if not done:
                return reply("", call("engine_validate"), call("engine_run"))
            if len(done) == 2:
                qa_calls += 1
                src = (svc.storage.game_dir(pid) / "src/main.js").read_text("utf-8", errors="replace")
                if "BROKEN_RUNTIME" in src:
                    return reply("", call("report_qa", passed=False, summary="运行崩溃",
                                          issues=[dict(severity="blocker", owner="web_engineer", detail="脚本崩溃")]))
                return reply("", call("report_qa", passed=False, summary="仍有问题",
                                      issues=[dict(severity="major", owner="web_engineer", detail="得分未刷新")]))
            return reply("QA 结束")
        return reply("完成")

    svc = services(script)
    svc.build = build
    pid = svc.storage.create_project("冠军保底", "web", "2d", quality="low")["id"]

    async def execute():
        team = Team(svc)
        run = team.start(pid, "做一款小游戏", mode="team", goal_mode=True)
        await team.active[run["id"]]
        return run

    run = asyncio.run(execute())
    assert run["status"] == "incomplete"
    champ = run["champion"]
    # Initial build was healthy (cp_00_r0); fix1 broke it and triggered critical regression restore;
    # fix2 also failed to beat champion -> stale_checkpoints reached 2 -> stopped early at 2 fixes (not 4!).
    assert champ["best_id"] == "cp_00_r0"
    assert run["recovery"]["fixes"] == 2
    assert champ["stopped_reason"] and "饱和" in champ["stopped_reason"]
    assert len(champ["restores"]) >= 1
    # Final workspace retains the healthy champion content (not BROKEN_RUNTIME).
    final_src = (svc.storage.game_dir(pid) / "src/main.js").read_text("utf-8")
    assert "BROKEN_RUNTIME" not in final_src
    # Fix 1 brief received the live project map with annotation saved from earlier turn.
    fix1_requests = [r["messages"][1]["content"] for r in svc.model.requests
                     if role_of(r["messages"]).startswith("HTML5") and "第 1 轮修复" in r["messages"][1]["content"]]
    assert fix1_requests and "工程代码地图" in fix1_requests[0] and "核心步进" in fix1_requests[0]
    # Fix 2 brief started from the restored champion verdict ("得分未刷新"), NOT the discarded broken crash ("脚本崩溃").
    fix2_requests = [r["messages"][1]["content"] for r in svc.model.requests
                     if role_of(r["messages"]).startswith("HTML5") and "第 2 轮修复" in r["messages"][1]["content"]]
    assert fix2_requests and "自动回退工程至最佳检查点" in fix2_requests[0]
    assert "得分未刷新" in fix2_requests[0] and "脚本崩溃" not in fix2_requests[0]


def test_saturation_stop_requires_consecutive_evaluated_repair_rounds(services):
    svc = services(lambda m, t: reply("ok"))
    store = svc.storage
    pid = store.create_project("连续修复轮", "web", "2d")["id"]
    task = dict(id="build")
    run = dict(id="run_patience", tasks=[task])

    def checkpoint(round_no, *, evaluated=True):
        store.write_game_file(pid, "index.html", f"revision {round_no}")
        revision = store.game_revision(pid)
        actions = ("validate", "run") if evaluated else ("validate",)
        task["engine_checks"] = {action: dict(revision=revision, ok=True) for action in actions}
        return record_champion_checkpoint(run, store, pid, label="修复验收", round_no=round_no)

    checkpoint(0)
    checkpoint(1)
    repeated_round = checkpoint(1)
    assert repeated_round["stale_checkpoints"] == 1 and not check_saturation_stop(run)[0]

    gap = checkpoint(2, evaluated=False)
    stopped, reason = check_saturation_stop(run)
    assert not stopped and "否决" in reason and gap["id"] in reason
    assert gap["stale_checkpoints"] == 0

    following = checkpoint(3)
    run["champion"]["stale_checkpoints"] = 3  # An older persisted count cannot authorize a stop.
    assert following["stale_checkpoints"] == 1 and not check_saturation_stop(run)[0]
    assert len(run["champion"]["stop_vetoes"]) == 1
    checkpoint(4)
    assert check_saturation_stop(run)[0]


def test_artist_and_readability_prompts_separate_style_and_legibility():
    from pathlib import Path
    root = Path(__file__).resolve().parents[1] / "ruojing"
    artist = (root / "roles/artist.md").read_text("utf-8")
    readability = (root / "skillpacks/ruojing_craft/skills/visuals/keyframe-readability/SKILL.md").read_text("utf-8")
    assert "统一风格" in artist and "视觉区分" in artist and "可读性" in artist
    assert "统一画风" in readability and "清晰分离" in readability and "可读性" in readability


def test_iteration_feedback_framed_as_investigation_clues():
    from ruojing.iteration import feedback_draft, iteration_prompt
    record = {
        "id": "fb_123456789abc",
        "revision": "a" * 64,
        "reviewer": "测试玩家",
        "player": "other",
        "understanding": "unclear",
        "replay": False,
        "observations": "找不到开局按钮",
        "highlights": "音乐不错",
        "decision": "adjust",
        "reason": "首屏操作说明不够清晰",
        "next_change": "优化开局引导与按钮层级",
    }
    prompt_text = iteration_prompt({"iteration_feedback": record})
    draft_text = feedback_draft(record)
    assert "寻证线索" in prompt_text and "先在当前版本复现" in prompt_text
    assert "寻证线索" in draft_text and "复现" in draft_text


def test_dsl_failed_compile_cleans_stale_web_output_but_preserves_rjd4002(tmp_path, monkeypatch):
    from ruojing.engines.dsl import DslEngine
    engine = DslEngine({})
    stale_web = tmp_path / "export" / "web"
    stale_web.mkdir(parents=True)
    (stale_web / "index.html").write_text("<html>stale</html>", encoding="utf-8")
    stale_zip = tmp_path / "build" / "web.zip"
    stale_zip.parent.mkdir(parents=True)
    stale_zip.write_bytes(b"stale-zip")

    async def fail_compile(game_dir, args):
        return 1, {"ok": False, "diagnostics": [{"code": "RJD1001", "severity": "error", "message": "syntax error"}]}, "{}"

    monkeypatch.setattr(engine, "_rjc", fail_compile)
    result = asyncio.run(engine.export(tmp_path, target="web"))
    assert not result.ok
    assert not stale_web.exists()
    assert not stale_zip.exists()

    # RJD4002 refused overwrite must NOT wipe hand-edited generated files.
    hand_edited = tmp_path / "export" / "godot"
    hand_edited.mkdir(parents=True)
    (hand_edited / "scripts.gd").write_text("# user edit", encoding="utf-8")

    async def refuse_overwrite(game_dir, args):
        return 1, {"ok": False, "error": "RJD4002: generated file changed",
                   "diagnostics": [{"code": "RJD4002", "severity": "error", "message": "generated file changed"}]}, "{}"

    monkeypatch.setattr(engine, "_rjc", refuse_overwrite)
    refused = asyncio.run(engine.export(tmp_path, target="godot"))
    assert not refused.ok
    assert (hand_edited / "scripts.gd").is_file()


def test_godot_failed_export_cleans_stale_artifacts_keeping_user_notes(tmp_path, monkeypatch):
    from ruojing.engines.godot import GodotEngine
    engine = GodotEngine({"engines.godot_path": __file__})
    (tmp_path / "project.godot").write_text("config_version=5\n", encoding="utf-8")
    web_dir = tmp_path / "build" / "web"
    web_dir.mkdir(parents=True)
    (web_dir / "index.html").write_text("<html>stale</html>", encoding="utf-8")
    (web_dir / "index.pck").write_bytes(b"stale-pck")
    (web_dir / "notes.txt").write_text("keep me", encoding="utf-8")
    assert engine.preview_path(tmp_path) == "build/web/index.html"

    async def fake_import(exe, game_dir, *, env=None):
        return 0, ""

    async def fail_export(command, timeout=900):
        # Even if Godot writes a partial file before failing, export() must clean it.
        (web_dir / "index.wasm").write_bytes(b"partial")
        return 1, "ERROR: export failed"

    monkeypatch.setattr(engine, "_import", fake_import)
    monkeypatch.setattr("ruojing.engines.godot.run_process", fail_export)
    res = asyncio.run(engine.export(tmp_path, target="web"))
    assert not res.ok
    assert engine.preview_path(tmp_path) is None
    assert not (web_dir / "index.html").exists()
    assert not (web_dir / "index.pck").exists()
    assert not (web_dir / "index.wasm").exists()
    assert (web_dir / "notes.txt").read_text("utf-8") == "keep me"


def test_godot_capture_frames_honest_headless_and_verified_pngs(tmp_path, monkeypatch):
    from ruojing.engines.godot import GodotEngine
    engine = GodotEngine({"engines.godot_path": __file__})
    (tmp_path / "project.godot").write_text("config_version=5\n", encoding="utf-8")
    (tmp_path / "ruojing-playtest.json").write_text(json.dumps({"steps": [{"expect": {"property": "mode", "equals": "title"}}]}), encoding="utf-8")

    async def fake_import(exe, game_dir, *, env=None):
        return 0, ""

    monkeypatch.setattr(engine, "_import", fake_import)

    async def headless_run(command, *, env, timeout):
        assert "--headless" in command and env["RUOJING_GODOT_CAPTURE_DIR"]
        return 0, "RUOJING_GODOT_CAPTURE_UNAVAILABLE:headless\nRUOJING_PLAYTEST_PASSED\n"

    monkeypatch.setattr("ruojing.engines.godot.run_process", headless_run)
    out1 = tmp_path / "cap1"
    res1 = asyncio.run(engine.capture_frames(tmp_path, out1, allow_window=False))
    assert not res1.ok and res1.details["available"] is False and res1.details["limitation"] == "headless"

    async def windowed_run(command, *, env, timeout):
        assert "--headless" not in command
        cap_dir = env["RUOJING_GODOT_CAPTURE_DIR"]
        from pathlib import Path
        (Path(cap_dir) / "step-01.png").write_bytes(_png("blue"))
        return 0, 'RUOJING_GODOT_CAPTURES=[{"file":"step-01.png","label":"mode=title","step_index":1}]\nRUOJING_PLAYTEST_PASSED\n'

    monkeypatch.setattr("ruojing.engines.godot.run_process", windowed_run)
    out2 = tmp_path / "cap2"
    res2 = asyncio.run(engine.capture_frames(tmp_path, out2, allow_window=True))
    assert res2.ok and res2.details["available"] is True
    assert res2.artifacts == ["step-01.png"]


def test_godot_play_game_requires_web_export_and_accepts_exported_build(services, monkeypatch):
    from ruojing.playtesting import PlayScenario, PlayStep
    from ruojing.runtime.tools import ToolContext, ToolFailure
    from ruojing.tools.playtest import record_playtest

    svc = services(lambda messages, tools: reply("ok"))
    pid = svc.storage.create_project("Godot网页试玩", "godot", "2d")["id"]
    ctx = ToolContext(svc, pid, role="playtester")
    scenario = PlayScenario(name="主流程", steps=[PlayStep(action="wait", label="等待", duration_ms=100)])

    with pytest.raises(ToolFailure, match="build/web/index.html"):
        asyncio.run(record_playtest(ctx, scenario))

    # Once Web export exists, record_playtest routes entry to build/web/index.html.
    game_dir = svc.storage.game_dir(pid)
    (game_dir / "build/web").mkdir(parents=True, exist_ok=True)
    (game_dir / "build/web/index.html").write_text("<html><body>godot web</body></html>", encoding="utf-8")
    seen = {}

    async def fake_run_scenario(browser, playable, output, scen, **kwargs):
        seen["entry"] = scen.entry
        output.mkdir(parents=True, exist_ok=True)
        (output / "frame-0.png").write_bytes(_png("green"))
        return {
            "name": scen.name, "device": scen.device, "ok": True, "checks": [], "errors": [],
            "blocked_requests": [], "input_actions": ["click"], "steps": [],
            "screenshots": [{"file": "frame-0.png", "label": "end", "step_index": 0}],
        }

    monkeypatch.setattr(svc.engine_for(svc.storage.get_project(pid)), "browser", lambda: "fake-edge")
    monkeypatch.setattr("ruojing.tools.playtest.run_scenario", fake_run_scenario)
    summary, _ = asyncio.run(record_playtest(ctx, scenario))
    assert summary["ok"] is True
    assert seen["entry"] == "build/web/index.html"


def test_freeze_recorded_trace_and_record_baseline_api(tmp_path, monkeypatch):
    from conftest import creator_client
    from ruojing.playtesting import Expectation
    from ruojing.project_baselines import RecordedEvent, freeze_recorded_trace, infer_state_expectation

    exp = infer_state_expectation({"phase": "title", "score": 0}, {"phase": "play", "score": 0})
    assert exp is not None and exp.path == "phase" and exp.operator == "equals" and exp.value == "play"
    exp2 = infer_state_expectation({"phase": "play", "score": 0}, {"phase": "play", "score": 10})
    assert exp2 is not None and exp2.path == "score" and exp2.operator == "greater_than" and exp2.value == 0

    scenario = freeze_recorded_trace(
        "真人录制", "desktop",
        [
            RecordedEvent(kind="key", t=0, code="ControlLeft", duration_ms=100),  # filtered unsupported key
            RecordedEvent(kind="click", t=100, x=200, y=150, selector="#start", duration_ms=100),
            RecordedEvent(kind="key", t=4000, code="KeyD", duration_ms=300),  # long gap compressed
        ],
        initial_state={"phase": "title"},
        final_state={"phase": "play"},
    )
    assert scenario.steps[0].action == "click" and scenario.steps[0].selector == "#start"
    assert scenario.steps[1].action == "wait" and scenario.steps[1].duration_ms == 1500
    assert scenario.steps[-1].action == "key" and scenario.steps[-1].key == "KeyD"
    assert scenario.steps[-1].expect and scenario.steps[-1].expect.value == "play"

    with pytest.raises(ValueError, match="玩法断言"):
        freeze_recorded_trace("缺断言", "desktop", [RecordedEvent(kind="key", t=0, code="KeyA", duration_ms=100)])

    # HTTP endpoint test: rejects unverified replay, saves verified baseline with source="recorded".
    monkeypatch.setenv("RUOJING_HOME", str(tmp_path))
    replay_outcome = {"status": "failed", "detail": "断言 phase 未变化", "evidence_id": "pt_" + "a" * 32}

    async def fake_replay(ctx, baseline):
        # The real replay stores the report digest in the tool context before returning its evidence id.
        ctx.state.setdefault("playtests", {})[replay_outcome["evidence_id"]] = {"report_sha": "b" * 64}
        return {
            "run_id": ctx.run_id, "baseline_revision": 1,
            "revision": ctx.services.storage.game_revision(ctx.project_id),
            **replay_outcome,
        }

    monkeypatch.setattr("ruojing.project_baselines.replay_baseline", fake_replay)
    with creator_client(monkeypatch) as http:
        project = http.post("/api/projects", json={"name": "录制基线", "engine": "web", "dimension": "2d"}).json()
        pid = project["id"]
        rev = http.app.state.services.storage.game_revision(pid)
        payload = {
            "name": "首屏进入游戏",
            "expected_revision": rev,
            "device": "desktop",
            "events": [{"kind": "click", "t": 10, "x": 100, "y": 100, "selector": "#start", "duration_ms": 100}],
            "initial_state": {"phase": "title"},
            "final_state": {"phase": "play"},
        }
        bad = http.post(f"/api/projects/{pid}/playtest-baselines/record", json=payload)
        assert bad.status_code == 400 and "未保存为基线" in bad.json()["detail"]
        assert http.get(f"/api/projects/{pid}/playtest-baselines").json()["items"] == []

        replay_outcome.update(status="passed", detail="1 项玩法断言通过", report_url="/files/x/report.json")
        ok = http.post(f"/api/projects/{pid}/playtest-baselines/record", json=payload)
        assert ok.status_code == 201, ok.text
        saved = ok.json()["item"]
        assert saved["source"] == "recorded" and saved["source_revision"] == rev
        assert saved["evidence_id"] == replay_outcome["evidence_id"] and saved["report_sha"] == "b" * 64
        listed = http.get(f"/api/projects/{pid}/playtest-baselines").json()["items"]
        assert len(listed) == 1 and listed[0]["id"] == saved["id"]
        # Stale revision returns 409.
        stale = http.post(f"/api/projects/{pid}/playtest-baselines/record", json={**payload, "expected_revision": "0" * 64})
        assert stale.status_code == 409


def test_single_agent_champion_auto_restores_on_regression_and_injects_negative_prior(services):
    """Single-agent mode promotes verified checkpoints, auto-restores on critical regression, and injects a negative prior."""
    from ruojing.runtime.team import Team

    good_code = "console.log('good-build');\n"
    bad_code = "function broken( {\n"
    seen_messages = []
    turn = 0

    def model(messages, tools):
        nonlocal turn
        turn += 1
        seen_messages.append([m.get("content", "") for m in messages if m.get("role") == "user"])
        if turn == 1:
            return reply("", call("read_file", path="src/main.js"))
        if turn == 2:
            return reply("", call("write_file", path="src/main.js", content=good_code))
        if turn == 3:
            return reply("", call("engine_validate"))
        if turn == 4:
            return reply("", call("write_file", path="src/main.js", content=bad_code))
        if turn == 5:
            return reply("", call("engine_validate"))
        return reply("已保留通过校验的稳定版本。")

    svc = services(model)
    pid = svc.storage.create_project("单智能体回滚测试", "web", "2d")["id"]
    team = Team(svc)

    async def execute():
        run = team.start(pid, "修改入口脚本", mode="agent")
        await team.active[run["id"]]
        return run

    run = asyncio.run(execute())
    done = svc.storage.find_run(run["id"])

    champion = done.get("champion") or {}
    assert champion.get("best_id") == "cp_00_r3"
    assert len(champion.get("restores") or []) == 1
    assert len(champion.get("negative_priors") or []) == 1
    assert any("负先验约束" in text for text in seen_messages[-1])
    assert svc.storage.read_game_file(pid, "src/main.js") == good_code
    assert done["tasks"][0]["diagnostics"].get("champion_restores") == 1


def test_single_agent_refreshes_evidence_without_replacing_the_same_snapshot(services):
    from ruojing.runtime.evolution import record_agent_champion_checkpoint
    from ruojing.runtime.rollout import rollout_dir

    store = services(lambda *_: reply("ok")).storage
    pid = store.create_project("补充手机试玩", "web", "2d")["id"]
    store.write_game_file(pid, "src/main.js", "console.log('ready');\n")
    revision = store.game_revision(pid)
    run = dict(id="run_agent_refresh", project_id=pid, mode="agent")
    state = dict(playtests={"desktop": dict(id="pt_desktop", device="desktop", ok=True, revision=revision)})
    first = record_agent_champion_checkpoint(run, store, pid, label="桌面", round_no=1, state=state)
    state["playtests"]["mobile"] = dict(id="pt_mobile", device="mobile", ok=True, revision=revision)
    second = record_agent_champion_checkpoint(run, store, pid, label="双端", round_no=2, state=state)

    champion = run["champion"]
    assert second["evidence_refreshed"] and not second["promoted"]
    assert champion["best_id"] == first["id"] == second["champion_after"]
    assert champion["best_metrics"]["playtest_ok_count"] == 2
    assert {row["device"] for row in champion["best_agent_evidence"]["playtests"]} == {"desktop", "mobile"}
    snapshots = rollout_dir(store, pid, run["id"]) / "checkpoints"
    assert [path.stem for path in snapshots.glob("cp_*.json")] == [first["id"]]
    state["playtests"]["new"] = dict(id="pt_later", device="desktop", ok=False, revision=revision)
    last = record_agent_champion_checkpoint(run, store, pid, label="同版失败", round_no=3, state=state)
    assert last["invalidated"] and not champion["best_id"] and not champion["best_agent_evidence"]


def test_single_agent_playtest_regression_classified_as_critical(services):
    """A passing playtest regressing to a failed playtest on a newer revision triggers critical_regression."""
    from ruojing.runtime.evolution import record_agent_champion_checkpoint

    svc = services(lambda m, t: reply("ok"))
    pid = svc.storage.create_project("单智能体试玩退化测试", "web", "2d")["id"]
    store = svc.storage
    run = {"id": "run_agent_pt", "project_id": pid, "mode": "agent", "tasks": []}

    store.write_game_file(pid, "src/main.js", "console.log('v1');\n")
    rev1 = store.game_revision(pid)
    state1 = {
        "engine_checks": {"validate": {"ok": True, "revision": rev1}},
        "playtests": {"pt1": {"id": "pt1", "revision": rev1, "ok": True, "device": "desktop",
                             "checks": [{"passed": True, "operator": "gt"}]}},
    }
    first = record_agent_champion_checkpoint(run, store, pid, label="初版试玩", round_no=1, state=state1)
    assert first["promoted"] is True
    assert run["champion"]["best_id"] == first["id"]

    store.write_game_file(pid, "src/main.js", "console.log('v2-broken-play');\n")
    rev2 = store.game_revision(pid)
    state2 = {
        "engine_checks": {"validate": {"ok": True, "revision": rev2}},
        "playtests": {"pt2": {"id": "pt2", "revision": rev2, "ok": False, "device": "desktop", "checks": []}},
    }
    second = record_agent_champion_checkpoint(run, store, pid, label="打磨后试玩", round_no=2, state=state2)
    assert second["promoted"] is False
    assert second["critical_regression"] is True
    assert any("试玩退化" in reason for reason in second["reasons"])


@pytest.mark.parametrize("device, seed, key, critical", [
    ("mobile", 123, "ArrowRight", False),
    ("desktop", 456, "ArrowRight", False),
    ("desktop", 123, "ArrowLeft", False),
    ("desktop", 123, "ArrowRight", True),
])
def test_agent_champion_only_rolls_back_a_previously_passing_route(services, device, seed, key, critical):
    from ruojing.runtime.evolution import record_agent_champion_checkpoint

    store = services(lambda *_: reply("ok")).storage
    pid = store.create_project("冰湖打磨", "web", "2d")["id"]
    run = dict(id="run_ice_polish", project_id=pid, mode="agent", tasks=[])

    def checkpoint(number, platform, route_seed, direction, passed):
        store.write_game_file(pid, "index.html", f"<title>冰湖 {number}</title>")
        revision = store.game_revision(pid)
        scenario = dict(name=f"试玩 {number}", seed=route_seed, device=platform,
                        steps=[dict(action="key", key=direction)])
        entry = dict(id=f"pt_{number}", device=platform, revision=revision, ok=passed, scenario=scenario)
        state = dict(playtests={entry["id"]: entry}, engine_checks={"validate": dict(revision=revision, ok=True)})
        return record_agent_champion_checkpoint(run, store, pid, label="试玩", round_no=number,
                                                state=state, delivery_passed=passed)

    first = checkpoint(1, "desktop", 123, "ArrowRight", True)
    second = checkpoint(2, device, seed, key, False)
    assert first["promoted"] and not second["promoted"]
    assert second["critical_regression"] is critical
    assert second["metrics"]["playtest_failed_count"] == 1
    assert run["champion"]["best_id"] == first["id"]


@pytest.mark.parametrize("manual", [None, "src/main.js", "notes.txt"])
def test_single_agent_finalize_restores_champion_when_ending_unverified(services, manual):
    """If a single-agent run ends on an unverified weaker revision, finalize restores the best verified checkpoint."""
    from ruojing.runtime.team import Team

    good_code = "console.log('verified-v1');\n"
    unverified_code = "console.log('unverified-v2');\n"
    turn = 0

    def model(messages, tools):
        nonlocal turn
        turn += 1
        if turn == 1:
            return reply("", call("read_file", path="src/main.js"))
        if turn == 2:
            return reply("", call("write_file", path="src/main.js", content=good_code))
        if turn == 3:
            return reply("", call("engine_validate"))
        if turn == 4:
            return reply("", call("write_file", path="src/main.js", content=unverified_code))
        if turn == 5 and manual:
            # A user edit made before final evaluation is already in failed_revision.
            (svc.storage.game_dir(pid) / manual).write_text("user edit", encoding="utf-8")
        return reply("结束。")

    svc = services(model)
    # This scenario requires manual checks. Autonomous delivery verifies v2 on submission.
    svc.settings.update({"agent": {"web_free_creation": False}})
    pid = svc.storage.create_project("单智能体收尾回退测试", "web", "2d")["id"]
    team = Team(svc)

    async def execute():
        run = team.start(pid, "制作一个完整平台跳跃游戏", mode="agent", creation_stage="deliver")
        await team.active[run["id"]]
        return run

    run = asyncio.run(execute())
    done = svc.storage.find_run(run["id"])

    assert done["status"] == "incomplete"
    assert done["champion"]["best_id"] == done["champion"]["checkpoints"][0]["id"]
    if manual:
        assert svc.storage.read_game_file(pid, manual) == "user edit"
        if manual != "src/main.js":
            assert svc.storage.read_game_file(pid, "src/main.js") == unverified_code
        assert not done["champion"]["restores"]
        assert not (svc.storage.history.root(pid) / "restore.json").exists()
        return
    assert svc.storage.read_game_file(pid, "src/main.js") == good_code
    assert len((done.get("champion") or {}).get("restores") or []) == 1
