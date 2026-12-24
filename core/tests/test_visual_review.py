"""Visual findings, immutable references and real image bytes must survive handoff."""
import asyncio
import copy
import hashlib
import io
import json

import pytest
from PIL import Image

from conftest import reply
from ruojing.acceptance import contract_hash, normalize_contract
from ruojing.game_production import RUBRIC
from ruojing.llm import LLMError
from ruojing.runtime.budget import RunBudgetPause, RunTokenBudget
from ruojing.runtime.tools import ToolContext, ToolFailure, registry
from ruojing.storage import _atomic_write
from ruojing.tools.playtest import ExperienceArgs, VisualReviewArgs, get_evidence, report_experience, review_playtest
from ruojing.visual import ImageRegion, bind_visual_targets, read_image


def png(color):
    output = io.BytesIO()
    Image.new("RGB", (320, 180), color).save(output, format="PNG")
    return output.getvalue()


def issue(**changes):
    return dict(severity="major", owner="web_engineer", detail="开始按钮被面板完全遮挡", expected="按钮应可见",
                fix="调整面板位置", frame="frame-1.png", region=dict(x=.1, y=.1, width=.2, height=.2), **changes)


@pytest.fixture
def visual(services):
    response = dict(observations="检查了界面", issues=[], limitations="静态图不能判断手感", assessments=[])
    svc = services(lambda messages, tools: reply(json.dumps(response, ensure_ascii=False)))
    pid = svc.storage.create_project("视觉回归", "web", "2d")["id"]
    ctx = ToolContext(svc, pid, role="playtester")
    records = []
    for device, mark in (("desktop", "a"), ("mobile", "b")):
        identity = "pt_" + mark * 32
        directory = f"runtime/playtests/{identity}"
        root = svc.storage.project_dir(pid) / directory
        frames = []
        for index, (color, label) in enumerate((("red", "初始画面"), ("blue", "开始"), ("green", "结算"))):
            path = root / f"frame-{index}.png"
            _atomic_write(path, png(color))
            frames.append(dict(file=path.name, label=label, url=f"/files/{pid}/{directory}/{path.name}", **read_image(path)[1]))
        record = dict(id=identity, directory=directory, device=device, name="完整流程", ok=True,
            revision=svc.storage.game_revision(pid), errors=[], screenshots=frames, report_url=f"/files/{pid}/{directory}/report.json",
            checks=[dict(area=area, passed=True) for area in ("start", "controls", "progress", "ending", "restart")],
            input_actions=["key" if device == "desktop" else "touch"])
        _atomic_write(root / "report.json", json.dumps(record).encode())
        records.append(record)
    ctx.state["playtests"] = {record["id"]: record for record in records}
    return svc, ctx, records, response


def review(ctx, entry, **kwargs):
    return asyncio.run(review_playtest(ctx, VisualReviewArgs(evidence_id=entry["id"], focus="检查布局和参考图", **kwargs)))


@pytest.mark.parametrize("managed,effort,finish", [
    (False, "auto", "stop"), (False, "high", "stop"), (True, "auto", "stop"), (False, "auto", "length"),
])
def test_maas_image_review_effort_on_wire_and_saved_evidence(visual, monkeypatch, managed, effort, finish):
    import httpx
    from test_llm import client, event

    svc, ctx, records, response = visual
    flash = "deepseek-v4.1-flash-1017"
    svc.settings.update({"llm": {"vision_model": flash}})
    cfg = dict(svc.settings.section("llm"), api_key="fixture", model="text", vision_model=flash,
               base_url="https://managed.example/v1" if managed else "https://api.modelarts-maas.com/v2",
               managed_cloud=managed, protocol="openai", reasoning_effort=effort, max_tokens=8192)
    original = svc.settings.section
    monkeypatch.setattr(svc.settings, "section", lambda key, **kw: cfg if key == "llm" else original(key, **kw))
    svc.model, requests = client(monkeypatch, [
        httpx.Response(200, text=event({"content": json.dumps(response)}, finish))])
    svc.model._config = lambda: cfg
    result = review(ctx, records[0])
    body, = requests
    assert body["model"] == flash and body["max_completion_tokens"] == 4000
    assert body["thinking"] == {"type": "disabled" if effort == "auto" else "enabled"}
    assert body.get("reasoning_effort") == (None if effort == "auto" else effort)
    saved = get_evidence(ctx, records[0]["id"])
    if finish == "length":
        assert "视觉评审响应不完整" in result.text and "visual_review" not in saved
    else:
        assert saved["visual_review"]["observations"] == response["observations"]


def test_playtest_review_compresses_request_only_and_keeps_saved_context(visual):
    svc, ctx, records, _ = visual
    prompt = "玩家从森林中找出三个物品，收集后每次更新进度，最后弹出重开按钮。" * 3
    ctx.visual_context = lambda: dict(user_request=prompt, task=dict(instructions=prompt))
    ctx.state["acceptance"] = dict(goal=prompt, criteria=[])
    entry = records[0]
    review(ctx, entry)
    text = svc.model.requests[-1]["messages"][0]["content"][0]["text"]
    assert text.count(prompt) == 1 and text.count("检查布局和参考图") == 1
    table = json.loads(text.split("\n实际检查：")[1].splitlines()[0])
    assert [dict(zip(table["columns"], row)) for row in table["rows"]] == entry["checks"]
    saved = get_evidence(ctx, entry["id"])["visual_review"]["review_context"]
    assert saved["task"]["instructions"] == saved["acceptance"]["goal"] == saved["user_request"] == prompt
    assert saved["focus"] == "检查布局和参考图"


def test_missing_feedback_needs_new_evidence_before_repeating_auto_review(visual):
    svc, ctx, records, response = visual
    ctx.state["game_production"] = dict(gates=["visual"], auto_visual_review=True)
    response["production_rubric"] = {key: dict(score=None if key == "feedback" else 2, reason="没有失败截图", frame="frame-1.png")
                                     for key in RUBRIC}
    review(ctx, records[0], frame_files=["frame-1.png"])
    with pytest.raises(ToolFailure, match="反馈证据不足"):
        review(ctx, records[0], frame_files=["frame-1.png"])
    assert len(svc.model.requests) == 1
    review(ctx, records[0])
    assert len(svc.model.requests) == 2
    with pytest.raises(ToolFailure, match="反馈证据不足"):
        review(ctx, records[0], frame_files=["frame-2.png"])
    assert len(svc.model.requests) == 2


def metered_review(visual, tmp_path, phase, used=None, **scenario):
    svc, ctx, records, _ = visual
    ctx.run_id = "run_review"
    ctx.role = "agent"
    ctx.active_tool = "review_playtest"
    ctx.active_call_key = "4:0"
    ctx.budget_phase = phase
    ctx.state["single_agent"] = True
    ctx.state["acceptance"] = dict(goal="检查双端布局", criteria=[])
    if used is None:
        # Snow station regression: 20% held for verification leaves only 4,139 for repair.
        used = 150000 - 30000 - 4139 if phase == "repair" else 89788
    ctx.token_budget = RunTokenBudget(tmp_path, 150000, baseline=dict(prompt_tokens=used),
                                      verification_reserve=.2, repair_reserve=.15)
    for entry in records:
        entry.update(run_id=ctx.run_id, scenario=scenario, contract_hash=contract_hash(ctx.state["acceptance"]))
        data = json.dumps(entry).encode()
        _atomic_write(svc.storage.project_dir(ctx.project_id) / entry["directory"] / "report.json", data)
        entry["report_sha"] = hashlib.sha256(data).hexdigest()
    return ctx, records


@pytest.mark.parametrize("phase", [None, "build", "verify", "repair"])
def test_both_issued_reviews_spend_verification_without_changing_agent_phase(visual, tmp_path, monkeypatch, phase):
    monkeypatch.setattr("ruojing.runtime.budget.estimate_tokens", lambda *args, **kwargs: 9000)
    ctx, records = metered_review(visual, tmp_path, phase)
    used = ctx.token_budget.snapshot()["used"]
    for index, entry in enumerate(records):
        ctx.active_call_key = f"4:{index}"
        review(ctx, entry)
        assert get_evidence(ctx, entry["id"])["visual_review"]["revision"] == entry["revision"]
        assert ctx.budget_phase == phase
    assert len(ctx.services.model.requests) == 2
    restored = RunTokenBudget(tmp_path, 150000)
    assert restored.snapshot()["phase_used"] == dict(build=0, verify=30, repair=0)
    assert restored.snapshot()["used"] == used + 30
    assert len({item["accounting"]["request_id"] for item in restored.data["entries"]}) == 2


@pytest.mark.parametrize("phase", ["build", "repair"])
@pytest.mark.parametrize("reason", ["legacy", "team", "other_run", "unbound", "standalone", "other_tool", "setup",
                                    "missing_key", "scoped", "changed_contract", "retired"])
def test_review_reserve_requires_current_single_agent_browser_evidence(visual, tmp_path, monkeypatch, reason, phase):
    monkeypatch.setattr("ruojing.runtime.budget.estimate_tokens", lambda *args, **kwargs: 9000)
    ctx, records = metered_review(visual, tmp_path, phase, standalone=reason == "standalone",
                                  visual_setup={"scene": "demo"} if reason == "setup" else None)
    if reason == "legacy":
        ctx.token_budget.data["version"] = 1
    elif reason == "team":
        ctx.state["single_agent"] = False
    elif reason == "other_run":
        ctx.run_id = "another"
    elif reason == "unbound":
        records[0].pop("report_sha")
    elif reason == "other_tool":
        ctx.active_tool = "view_image"
    elif reason == "missing_key":
        ctx.active_call_key = None
    elif reason == "scoped":
        records[0]["evidence_scope"] = "strategy_observation"
    elif reason == "changed_contract":
        ctx.state["acceptance"]["goal"] = "另一个验收目标"
    elif reason == "retired":
        ctx.state["retired_playtests"] = [records[0]["id"]]
    with pytest.raises(LLMError) as error:
        review(ctx, records[0])
    assert error.value.code == "build_budget" and not ctx.services.model.requests


@pytest.mark.parametrize("phase", ["build", "repair"])
@pytest.mark.parametrize("used,error", [(127300, LLMError), (149900, RunBudgetPause)])
def test_review_never_borrows_repair_or_exceeds_total(visual, tmp_path, monkeypatch, used, error, phase):
    monkeypatch.setattr("ruojing.runtime.budget.estimate_tokens", lambda *args, **kwargs: 9000)
    ctx, records = metered_review(visual, tmp_path, phase, used)
    with pytest.raises(error):
        review(ctx, records[0])
    assert not ctx.services.model.requests and not ctx.token_budget.data["entries"]
    assert "visual_review" not in records[0]


@pytest.mark.parametrize("reason", [
    "eligible", "one_device", "failed", "no_progress", "missing_check", "stale", "no_input",
    "tampered_frame", "different_contract", "retired", "standalone", "preview", "team",
    "optional_scope", "wrong_role", "nested", "wrong_phase", "old_review", "no_readonly_ceiling",
])
def test_last_visual_request_needs_both_current_browser_reports(visual, tmp_path, monkeypatch, reason):
    from ruojing.verification import TOOLS

    ctx, records = metered_review(visual, tmp_path, "verify", used=127000)
    monkeypatch.setattr("ruojing.runtime.budget.estimate_tokens", lambda *args, **kwargs: 8000)
    ctx.tool_ceiling = TOOLS
    revision = records[0]["revision"]
    ctx.state["engine_checks"] = {a: dict(revision=revision, ok=True) for a in ("validate", "run")}
    other = records[1]
    if reason == "one_device":
        ctx.state["playtests"].pop(other["id"])
    elif reason == "failed":
        ctx.state["playtests"]["another"] = dict(other, ok=False, errors=["操作失败"])
    elif reason == "no_progress":
        other["checks"] = [dict(area="start", passed=True)]
    elif reason == "missing_check":
        del ctx.state["engine_checks"]["run"]
    elif reason == "stale":
        ctx.state["engine_checks"]["validate"]["revision"] = "earlier"
    elif reason == "no_input":
        other["input_actions"] = ["key"]
    elif reason == "tampered_frame":
        (ctx.services.storage.project_dir(ctx.project_id) / other["directory"] / "frame-0.png").write_bytes(b"x")
    elif reason == "different_contract":
        other["contract_hash"] = "stale"
    elif reason == "retired":
        ctx.state["retired_playtests"] = [other["id"]]
    elif reason == "standalone":
        other["scenario"] = {"standalone": True}
    elif reason == "preview":
        other["evidence_scope"] = "choice_preview"
    elif reason == "team":
        ctx.state["single_agent"] = False
    elif reason == "optional_scope":
        ctx.verification_revision = revision
    elif reason == "wrong_role":
        ctx.role = "qa"
    elif reason == "nested":
        ctx.subagent_id = "sub"
    elif reason == "wrong_phase":
        ctx.budget_phase = "repair"
    elif reason == "old_review":
        ctx.state["playtests"]["another"] = dict(other, visual_review={"issues": [{"severity": "blocker"}]})
    elif reason == "no_readonly_ceiling":
        ctx.tool_ceiling = None
    if reason in {"no_progress", "no_input", "different_contract", "standalone", "preview"}:
        data = json.dumps({k: v for k, v in other.items() if k != "report_sha"}).encode()
        _atomic_write(ctx.services.storage.project_dir(ctx.project_id) / other["directory"] / "report.json", data)
        other["report_sha"] = hashlib.sha256(data).hexdigest()
    if reason == "eligible":
        review(ctx, records[0])
        entry, = ctx.token_budget.data["entries"]
        assert entry["phase"] == "verify" and entry["verified_review"]
        assert entry["output_limit"] == 3750
        assert len(ctx.services.model.requests) == 1 and ctx.budget_phase == "verify"
    else:
        with pytest.raises(LLMError, match="验证阶段"):
            review(ctx, records[0])
        assert not ctx.services.model.requests and not ctx.token_budget.data["entries"]
        assert "visual_review" not in records[0]


def report(ctx, records, passed=True):
    return asyncio.run(report_experience(ctx, ExperienceArgs(passed=passed, summary="测试报告", evidence_ids=[r["id"] for r in records])))


def reference(visual):
    svc, ctx, _, _ = visual
    path = svc.storage.new_asset_path(ctx.project_id, "image", ".png", "reference")
    path.write_bytes(png("yellow"))
    asset = svc.storage.add_asset(ctx.project_id, "image", path, name="参考", source="upload")
    contract = normalize_contract(dict(goal="按图实现", criteria=[dict(id="layout", description="按钮布局匹配", method="visual_review", procedure="对照开始画面")],
        visual_targets=[dict(criterion_id="layout", reference_asset_id=asset["id"], purpose="按钮布局", must_match=["按钮可见"], frame_labels=["开始"])],
        web_coverage=dict(devices=["desktop", "mobile"], areas=["start"])), "web")
    ctx.state["acceptance"] = bind_visual_targets(svc.storage, ctx.project_id, contract)
    return asset, path


@pytest.mark.parametrize("name, delay", [("review_playtest", 65), ("view_image", 95)])
def test_visual_tools_accept_a_slow_provider_reply(visual, monkeypatch, name, delay):
    _, ctx, records, response = visual

    async def scenario():
        loop = asyncio.get_running_loop()
        monotonic = loop.time
        offset = 0
        monkeypatch.setattr(loop, "time", lambda: monotonic() + offset)

        async def slow_reply(*args, **kwargs):
            nonlocal offset
            offset = delay
            await asyncio.sleep(0)
            await asyncio.sleep(0)
            return reply(json.dumps(response))

        monkeypatch.setattr(ctx, "chat", slow_reply)
        if name == "review_playtest":
            args = {"evidence_id": records[0]["id"], "focus": "核对截图里的按钮"}
        else:
            asset, _ = reference(visual)
            args = {"asset_id": asset["id"], "question": "核对参考图的配色"}
        ok, result = await registry.call(ctx, name, args, [name])
        assert ok, result.text
        if name == "review_playtest":
            assert records[0]["visual_review"]["observations"] == response["observations"]
        else:
            assert result.artifacts

    asyncio.run(scenario())


def test_visual_findings_are_merged_even_when_agent_omits_the_evidence(visual):
    _, ctx, records, response = visual
    response["issues"] = [issue()]
    review(ctx, records[0])
    response["issues"] = []
    review(ctx, records[1])
    report(ctx, [records[1]])
    verdict = ctx.state["experience"]
    assert not verdict["passed"]
    assert verdict["issues"][0]["owner"] == "web_engineer"
    assert verdict["issues"][0]["evidence_id"] == records[0]["id"]
    assert "调整面板" in verdict["issues"][0]["detail"]


def test_subjective_suggestions_do_not_block_delivery(visual):
    _, ctx, records, response = visual
    response["issues"] = [{**issue(), "kind": "suggestion", "detail": "可以采用更暖的配色"}]
    for entry in records:
        review(ctx, entry)
    report(ctx, records)
    assert ctx.state["experience"]["passed"]
    assert ctx.state["experience"]["suggestions"] == ["可以采用更暖的配色"]


def test_rereview_cannot_silently_erase_findings_and_explicit_recheck_is_audited(visual):
    _, ctx, records, response = visual
    response["issues"] = [issue()]
    review(ctx, records[0])
    identity = records[0]["visual_review"]["issues"][0]["id"]
    response["issues"] = []
    review(ctx, records[0], frame_files=["frame-1.png"])
    assert records[0]["visual_review"]["issues"][0]["status"] == "open"
    response["dismissals"] = [dict(issue_id=identity, frame="frame-1.png", reason="复查同一画面，按钮完整显示在面板右侧，原先将背景阴影误认为遮挡")]
    review(ctx, records[0], frame_files=["frame-1.png"])
    assert records[0]["visual_review"]["issues"][0]["status"] == "dismissed"
    assert records[0]["visual_review_history"][0]["issues"][0]["status"] == "open"
    assert records[0]["visual_review"]["issues"][0]["resolution"]["reason"]


@pytest.mark.parametrize("bad", [dict(frame="invented.png"), dict(criterion_id="invented")])
def test_fabricated_image_or_criterion_references_are_not_saved(visual, bad):
    _, ctx, records, response = visual
    response["issues"] = [{**issue(), **bad}]
    output = review(ctx, records[0])
    assert "未形成有效结果" in output.text
    assert "visual_review" not in records[0]


def test_reference_and_selected_frames_are_distinct_and_pinned(visual):
    svc, ctx, records, response = visual
    _, path = reference(visual)
    response["assessments"] = [dict(criterion_id="layout", status="passed", detail="布局符合参考")]
    for entry in records:
        review(ctx, entry, frame_files=["frame-1.png"], regions={"frame-1.png": ImageRegion(x=0, y=0, width=.5, height=.5)})
    content = svc.model.requests[-1]["messages"][0]["content"]
    images = [part["image_url"]["url"] for part in content if part["type"] == "image_url"]
    assert len(images) == 3 and len(set(images)) == 3
    assert records[0]["visual_review"]["references"][0]["sha256"] == read_image(path)[1]["sha256"]
    report(ctx, records)
    assert ctx.state["experience"]["passed"]
    path.write_bytes(png("purple"))
    with pytest.raises(ToolFailure, match="视觉证据已失效"):
        report(ctx, records)


def test_missing_required_keyframe_and_missing_assessment_prevent_pass(visual):
    _, ctx, records, response = visual
    reference(visual)
    response["assessments"] = [dict(criterion_id="layout", status="passed", detail="模型声称通过")]
    for entry in records:
        review(ctx, entry, frame_files=["frame-0.png"])
    report(ctx, records)
    assert not ctx.state["experience"]["passed"]
    assert records[0]["visual_review"]["assessments"][0]["status"] == "unverified"
    response["assessments"] = []
    review(ctx, records[0])
    assert records[0]["visual_review"]["assessments"][0]["status"] == "unverified"


def test_screenshot_replacement_invalidates_review(visual):
    svc, ctx, records, _ = visual
    review(ctx, records[0])
    path = svc.storage.project_dir(ctx.project_id) / records[0]["directory"] / "frame-0.png"
    path.write_bytes(png("pink"))
    with pytest.raises(ToolFailure, match="视觉证据已失效"):
        get_evidence(ctx, records[0]["id"])


def test_replacing_displayed_copy_also_invalidates_review(visual):
    svc, ctx, records, _ = visual
    review(ctx, records[0])
    path = svc.storage.project_dir(ctx.project_id) / records[0]["visual_review"]["frames"][0]["path"]
    path.write_bytes(png("pink"))
    with pytest.raises(ToolFailure, match="视觉证据已失效"):
        get_evidence(ctx, records[0]["id"])


def test_changed_input_during_vision_call_never_saves_a_pass(visual):
    svc, ctx, records, _ = visual
    original = svc.model.chat
    async def changed(*args, **kwargs):
        result = await original(*args, **kwargs)
        path = svc.storage.project_dir(ctx.project_id) / records[0]["directory"] / "frame-1.png"
        path.write_bytes(png("pink"))
        return result
    svc.model.chat = changed
    output = review(ctx, records[0])
    assert "评审期间图片发生变化" in output.text and "visual_review" not in records[0]


def test_image_validation_and_crop_reject_invalid_data_before_model_call(visual):
    svc, ctx, _, _ = visual
    svc.storage.write_game_bytes(ctx.project_id, "invalid.png", b"not a png")
    async def call(args):
        return await registry.call(ctx, "view_image", args, ["view_image"])
    ok, output = asyncio.run(call(dict(path="invalid.png")))
    assert not ok and "图片无法解码" in output.text and not svc.model.requests
    with pytest.raises(ValueError):
        ImageRegion(x=.9, y=0, width=.2, height=.5)


def test_frozen_reference_cannot_be_rebound_after_file_change(visual):
    svc, ctx, _, _ = visual
    _, path = reference(visual)
    contract = copy.deepcopy(ctx.state["acceptance"])
    path.write_bytes(png("black"))
    with pytest.raises(ValueError, match="参考图已改变"):
        bind_visual_targets(svc.storage, ctx.project_id, contract)


def test_runtime_image_paths_cannot_escape_the_capture_directory(visual):
    from ruojing.visual import image_source
    svc, ctx, _, _ = visual
    outside = svc.storage.project_dir(ctx.project_id) / "outside.png"
    outside.write_bytes(png("red"))
    with pytest.raises(ValueError, match="找不到图片文件"):
        image_source(svc.storage, ctx.project_id, path="runtime/visual/../../outside.png")


def test_visual_only_presentation_does_not_require_a_gameplay_loop():
    contract = normalize_contract(dict(goal="查看模型展示", scope="presentation", criteria=[
        dict(id="layout", description="布局正确", method="visual_review", procedure="检查桌面与手机布局")]), "web")
    assert contract["web_coverage"]["areas"] == ["layout"]


def test_qa_visual_criterion_rechecks_reference_hash(visual):
    from ruojing.acceptance import evaluate_criteria
    _, ctx, records, response = visual
    _, path = reference(visual)
    response["assessments"] = [dict(criterion_id="layout", status="passed", detail="布局一致")]
    for entry in records:
        review(ctx, entry)
    ctx.state["acceptance_playtests"] = records
    assert evaluate_criteria(ctx, [])[0]["status"] == "passed"
    path.write_bytes(png("black"))
    assert evaluate_criteria(ctx, [])[0]["status"] == "unverified"


@pytest.mark.parametrize("check_orientation,axis", [(False, None), (True, "-X"), (True, None)])
def test_model_review_uses_run_budget_and_keeps_reference_evidence(visual, monkeypatch, check_orientation, axis):
    from ruojing.runtime.budget import RunTokenBudget
    from ruojing.engines.godot import reviewed_forward_axes
    svc, ctx, _, response = visual
    asset, _ = reference(visual)
    model_path = svc.storage.new_asset_path(ctx.project_id, "model", ".glb", "hero")
    model_path.write_bytes(b"controlled-model")
    model = svc.storage.add_asset(ctx.project_id, "model", model_path, name="模型", source="test")
    async def render(operation, **args):
        from pathlib import Path
        assert operation == "views"
        assert args["px"] == 768
        names = args.get("names")
        if check_orientation:
            assert set(names) == {"front", "back", "side", "left", "top", "perspective"}
        else:
            assert names is None
        for name in names or ("front", "side", "top", "perspective"):
            _atomic_write(Path(args["out_dir"]) / (name + ".png"), png("blue"))
        return dict(render_manifest=dict(blender_version="test", views={"front": {"camera": {"lens": 50}}}))
    monkeypatch.setattr(svc.blender, "call", render)
    monkeypatch.setattr(svc.blender, "executable", lambda: "test-blender")
    response.clear()
    response.update(score=.8, decision="accept", summary="外观匹配", issues=[])
    if check_orientation:
        response.update(forward_axis=axis, facing_evidence="四向外观对称" if axis is None else "面罩出现在 -X 视图")
    ctx.token_budget = RunTokenBudget(svc.storage.project_dir(ctx.project_id) / "budget-test", 20000)
    records = []
    ctx.record_model_call = records.append
    ctx.visual_context = lambda: {"user_request": "参考图中的轮廓必须保留", "task": {"instructions": "检查新版本肩甲"}}
    ok, output = asyncio.run(registry.call(ctx, "review_model", dict(asset_id=model["id"], intent="蓝色角色",
        reference_asset_id=asset["id"], check_orientation=check_orientation), ["review_model"]))
    assert ok, output.text
    result = json.loads(output.text)
    assert len(result["evidence"]["frames"]) == (6 if check_orientation else 4)
    assert result["evidence"]["reference"]["asset_id"] == asset["id"]
    reviewed = reviewed_forward_axes(svc.storage.list_assets(ctx.project_id))
    assert reviewed == ({result["evidence"]["asset_sha256"]: axis} if axis else {})
    if check_orientation:
        labels = {frame["label"] for frame in result["evidence"]["frames"]}
        assert {f"相机位于 glTF {direction}" for direction in ("+X", "-X", "+Z", "-Z")} <= labels
        assert result["forward_axis"] == axis and result["facing_evidence"]
    assert result["evidence"]["render_manifest"]["views"]["front"]["camera"]["lens"] == 50
    assert result["evidence"]["review_context"]["task"]["instructions"] == "检查新版本肩甲"
    assert "参考图中的轮廓必须保留" in svc.model.requests[-1]["messages"][0]["content"][0]["text"]
    assert output.usage == dict(prompt_tokens=10, completion_tokens=5)
    assert ctx.token_budget.snapshot()["used"] == 15 and len(records) == 1
    assert all((svc.storage.project_dir(ctx.project_id) / item["path"]).is_file() for item in result["evidence"]["frames"])


def test_blender_viewport_persists_camera_and_images(visual, monkeypatch):
    from ruojing.tools import builtin
    svc, ctx, _, _ = visual
    svc.library.toggle_blender_rt(True, 1)
    class Viewport:
        base_url = "http://synthetic-viewport.invalid"
        async def scene_state(self):
            return dict(schema=1, session="synthetic", scene="synthetic", revision=0,
                        file_generation=0, mode="OBJECT", scope="local_gui_events")
        async def doctor(self):
            pass
        async def capture_evidence(self, **kwargs):
            return png("blue"), dict(lens=70, shading="MATERIAL", camera_position=[0, -4, 1])
    monkeypatch.setattr(builtin, "_rt_client", lambda context: Viewport())
    ctx.visual_context = lambda: {"user_request": "检查轮廓与手部比例"}
    ok, output = asyncio.run(registry.call(ctx, "blender_rt_see", dict(question="检查轮廓", from_pos="0,-4,1", lens=70), ["blender_rt_see"]))
    assert ok, output.text
    saved = svc.storage.project_dir(ctx.project_id) / output.artifacts[1].split(f"/files/{ctx.project_id}/")[1]
    record = json.loads(saved.read_text("utf-8"))
    assert record["camera"]["lens"] == 70
    assert record["observed"]["shading"] == "MATERIAL"
    assert record["review_context"]["user_request"] == "检查轮廓与手部比例"
    assert "检查轮廓与手部比例" in svc.model.requests[-1]["messages"][0]["content"][0]["text"]
    assert (svc.storage.project_dir(ctx.project_id) / record["current"]["path"]).is_file()


def test_visual_failure_triggers_existing_team_repair_without_agent_copying_issues(services, scripted_playtesting, monkeypatch):
    from conftest import FakeModel, call, role_of, tool_results
    from ruojing.runtime.team import Team
    from test_team import passing_build
    def script(messages, tools):
        if not tools:
            return reply("交付记录")
        role = role_of(messages)
        if role.startswith("制作人"):
            return reply("", call("submit_plan", summary="制作", tasks=[dict(id="build", role="web_engineer", title="制作", instructions="制作")]))
        if role.startswith("HTML5") and "修复" in messages[1]["content"] and not tool_results(messages):
            return reply("", call("write_file", path="visual-fixed.txt", content="fixed"))
        if role.startswith("QA"):
            return reply("", call("engine_validate"), call("engine_run"), call("report_qa", passed=True, summary="通过"))
        return reply("完成")
    svc = services(script)
    svc.build = passing_build
    pid = svc.storage.create_project("视觉自动修复", "web", "2d", quality="low")["id"]
    original = FakeModel.chat
    async def chat(self, messages, tools=None, **kwargs):
        if isinstance(messages[0]["content"], list):
            if not (svc.storage.game_dir(pid) / "visual-fixed.txt").exists():
                return reply(json.dumps(dict(observations="按钮被遮挡", issues=["开始按钮被面板遮挡，请修复"], limitations="静态图")))
            pending = json.loads(messages[0]["content"][0]["text"].split("历史待复查问题：", 1)[1].split("\n实际检查：", 1)[0])
            return reply(json.dumps(dict(observations="按钮完整可见", issues=[], limitations="静态图",
                resolutions=[dict(issue_id=item["id"], frame="frame.png", reason="对比修复前后同一场景，面板已移开，开始按钮完整可见") for item in pending])))
        return await original(self, messages, tools, **kwargs)
    monkeypatch.setattr(FakeModel, "chat", chat)
    async def run():
        team = Team(svc)
        result = team.start(pid, "完整制作小游戏")
        await team.active[result["id"]]
        assert result["status"] == "completed", result["error"]
        reports = [task["experience"] for task in result["tasks"] if task.get("experience")]
        assert [item["passed"] for item in reports] == [False, True]
        assert reports[0]["issues"][0]["visual_issue_id"]
        # Delivery rechecks the exact images, even after every task has completed.
        shot = svc.storage.project_dir(pid) / reports[-1]["evidence"][0]["directory"] / "frame.png"
        shot.write_bytes(png("black"))
        assert team._delivery_state(result)[0] == "incomplete"
    asyncio.run(run())


def next_visual_round(visual):
    from ruojing.visual import pending_visual_obligations
    svc, ctx, records, response = visual
    for entry in records:
        entry["scenario"] = dict(name="完整流程", device=entry["device"], steps=[dict(action="click", label="开始")])
        response["issues"] = [issue()]
        review(ctx, entry)
    report(ctx, records)
    obligations = pending_visual_obligations([dict(id="old", experience=ctx.state["experience"])], "new")
    svc.storage.write_game_file(ctx.project_id, "new-version.txt", "fixed")
    current = copy.deepcopy(records)
    for index, entry in enumerate(current):
        entry["id"] = "pt_" + ("c" if index == 0 else "d") * 32
        entry["directory"] = f"runtime/playtests/{entry['id']}"
        entry["revision"] = svc.storage.game_revision(ctx.project_id)
        entry.pop("visual_review"); entry.pop("visual_review_history")
        root = svc.storage.project_dir(ctx.project_id) / entry["directory"]
        for frame in entry["screenshots"]:
            _atomic_write(root / frame["file"], png("white"))
            frame.update(read_image(root / frame["file"])[1])
        _atomic_write(root / "report.json", json.dumps(entry).encode())
    ctx.state["visual_obligations"] = obligations
    ctx.state["playtests"] = {entry["id"]: entry for entry in current}
    response["issues"] = []
    return current, obligations


def test_repair_round_cannot_pass_by_omitting_old_issues_or_switching_device(visual):
    _, ctx, _, response = visual
    current, obligations = next_visual_round(visual)
    # Empty reviews do not clear either device's issue, even after a contract change.
    for entry in current:
        review(ctx, entry)
    report(ctx, current)
    assert not ctx.state["experience"]["passed"]
    assert {item["visual_issue_id"] for item in ctx.state["experience"]["issues"]} == {item["id"] for item in obligations}
    response["resolutions"] = [dict(issue_id=obligations[0]["id"], frame="frame-1.png", reason="按钮已移至面板外，当前开始按钮完整显示")]
    output = review(ctx, current[1])
    assert "未形成有效结果" in output.text


def test_same_task_version_change_cannot_drop_findings(visual):
    _, ctx, original, response = visual
    current, obligations = next_visual_round(visual)
    ctx.state.pop("visual_obligations")
    ctx.state["playtests"].update({entry["id"]: entry for entry in original})
    for entry in current:
        review(ctx, entry)
    report(ctx, current)
    assert not ctx.state["experience"]["passed"]
    assert {item["visual_issue_id"] for item in ctx.state["experience"]["issues"]} == {item["id"] for item in obligations}


def test_duplicate_keyframe_labels_require_the_original_step(visual):
    _, ctx, _, response = visual
    current, obligations = next_visual_round(visual)
    current[0]["screenshots"][0]["label"] = "开始"
    response["resolutions"] = [dict(issue_id=obligations[0]["id"], frame="frame-0.png", reason="按钮已移至面板外，当前开始按钮完整显示")]
    assert "未形成有效结果" in review(ctx, current[0]).text
    obligations[0]["origin"]["step_index"] = 1
    current[0]["screenshots"][0]["step_index"] = 0
    current[0]["screenshots"][1]["step_index"] = 1
    assert "未形成有效结果" in review(ctx, current[0]).text
    response["resolutions"][0]["frame"] = "frame-1.png"
    review(ctx, current[0])
    assert current[0]["visual_review"]["issues"][0]["status"] == "fixed"


def test_repair_recheck_requires_matching_keyframe_and_survives_recovery(visual):
    from ruojing.runtime.rollout import restore_state, saved_state
    from ruojing.visual import pending_visual_obligations
    _, ctx, _, response = visual
    current, obligations = next_visual_round(visual)
    for entry, obligation in zip(current, obligations):
        response["resolutions"] = [dict(issue_id=obligation["id"], frame="frame-0.png", reason="按钮已移至面板外，当前开始按钮完整显示")]
        assert "未形成有效结果" in review(ctx, entry).text
        response["resolutions"][0]["frame"] = "frame-1.png"
        assert "未形成有效结果" in review(ctx, entry, frame_files=["frame-0.png"]).text
        review(ctx, entry, frame_files=["frame-1.png"])
        assert entry["visual_review"]["issues"][0]["status"] == "fixed"
    restored = ToolContext(ctx.services, ctx.project_id, role="playtester", state={"visual_obligations": obligations})
    restore_state(restored, saved_state(ctx))
    report(restored, current)
    assert restored.state["experience"]["passed"]
    assert not pending_visual_obligations([dict(id="fixed", experience=restored.state["experience"])], "next")
    assert obligations[0]["status"] == "open"  # Original evidence remains immutable.


def test_visual_decision_is_durable_scoped_and_does_not_rewrite_verdict(visual):
    from ruojing.runtime.team import Team
    from ruojing.history import ProjectHistory
    svc, ctx, records, response = visual
    response["issues"] = [issue()]
    review(ctx, records[0])
    identity = records[0]["visual_review"]["issues"][0]["id"]
    async def run():
        entered = asyncio.Event()
        async def blocked(*args, **kwargs):
            entered.set()
            await asyncio.Event().wait()
        svc.model.chat = blocked
        team = Team(svc)
        running = team.start(ctx.project_id, "视觉决定测试", "expert", "designer")
        await asyncio.wait_for(entered.wait(), 5)
        running["tasks"][0]["playtests"] = records
        decision = dict(evidence_id=records[0]["id"], issue_id=identity, action="accept_difference", reason="接受按钮装饰差异，但仍须修复操作遮挡")
        try:
            item = team.steer(running["id"], "用户视觉决定", "decision-1", visual_decision=decision)
            assert item["visual_decision"]["frame_sha256"] == records[0]["screenshots"][1]["sha256"]
            assert svc.storage.find_run(running["id"])["steering"][0] == item
            assert team.steer(running["id"], "用户视觉决定", "decision-1", visual_decision=decision) == item
            with pytest.raises(ValueError):
                team.steer(running["id"], "用户视觉决定", "decision-1", visual_decision={**decision, "action": "request_change"})
            with pytest.raises(ValueError, match="不属于"):
                team.steer(running["id"], "伪造问题", "decision-2", visual_decision={**decision, "issue_id": "unknown"})
            with pytest.raises(ValueError, match="保留原始"):
                team.update_steering(running["id"], item["id"], "替换含义")
            assert records[0]["visual_review"]["issues"][0]["status"] == "open"
            assert ProjectHistory(svc.storage)._evidence(running, records[0]["revision"])["steering"][0] == item
            team.withdraw_steering(running["id"], item["id"])
            assert item["status"] == "withdrawn"
        finally:
            await team.shutdown()
    asyncio.run(run())


def test_unknown_criterion_ids_name_the_allowed_ids_without_calling_the_model(visual):
    """实测专家会自拟 criterion_ids 并反复换编号重试：报错要说明可用编号或须留空，且不发视觉请求。"""
    svc, ctx, records, _ = visual
    before = len(svc.model.requests)
    with pytest.raises(ToolFailure, match="mobile_layout.*可用编号：无（本次契约没有视觉验收项，criterion_ids 须留空）"):
        review(ctx, records[0], criterion_ids=["mobile_layout"])
    ctx.state["acceptance"] = normalize_contract(dict(goal="布局", criteria=[dict(
        id="layout", description="布局清晰", method="visual_review", procedure="查看截图")]), "web")
    with pytest.raises(ToolFailure, match="可用编号：layout"):
        review(ctx, records[0], criterion_ids=["invented"])
    assert len(svc.model.requests) == before


@pytest.mark.parametrize("has_visual_criterion", [False, True])
def test_list_shaped_text_and_non_visual_contract_items_do_not_void_a_review(visual, has_visual_criterion):
    """deepseek-flash 实测（2026-11-14 直出对照 13/13 被判无效）：observations/limitations 写成字符串数组，
    并顺带评估契约里的工程校验与试玩项。内容按行合并、非视觉项忽略；契约外的捏造编号仍判无效。"""
    svc, ctx, records, response = visual
    criteria = [
        dict(id="validate", description="工程校验通过", method="engine_validate", procedure="运行校验"),
        dict(id="interaction", description="重开后步数归零", method="playtest", procedure="实际操作")]
    if has_visual_criterion:
        criteria.append(dict(id="layout", description="按钮完整显示", method="visual_review", procedure="查看截图"))
    ctx.state["acceptance"] = normalize_contract(dict(goal="修复重开", criteria=criteria), "web")
    response.update(observations=["frame-0 菜单：步数 0", "frame-2 结算：状态 won"], limitations=["静态图不能判断手感"],
                    assessments=[dict(criterion_id="interaction", status="passed", detail="重开后显示步数 0"),
                                 dict(criterion_id="validate", status="unverified", detail="截图无法确认")],
                    issues=[issue(criterion_id="interaction")])
    expected_assessments = [dict(criterion_id="layout", status="passed", detail="按钮完整显示")] if has_visual_criterion else []
    response["assessments"] += expected_assessments
    output = review(ctx, records[0])
    assert "未形成有效结果" not in output.text
    saved = records[0]["visual_review"]
    assert saved["observations"] == "frame-0 菜单：步数 0\nframe-2 结算：状态 won"
    assert saved["assessments"] == expected_assessments  # 只保存视觉项的真实结论
    assert saved["issues"][0]["criterion_id"] == "" and saved["issues"][0]["detail"] == issue()["detail"]
    assert "只对下方「固定视觉标准」" in svc.model.requests[-1]["messages"][0]["content"][0]["text"]
    response["assessments"] = [dict(criterion_id="invented", status="passed", detail="捏造的编号")]
    assert "未形成有效结果" in review(ctx, records[1]).text
    response.update(assessments=[], observations=["frame-0", 3])  # 混入非字符串不做合并
    assert "未形成有效结果" in review(ctx, records[1]).text


@pytest.mark.parametrize("field", ["assessments", "issues"])
def test_unselected_visual_criteria_are_not_treated_as_non_visual_items(visual, field):
    _, ctx, records, response = visual
    ctx.state["acceptance"] = normalize_contract(dict(goal="核对按钮", criteria=[
        dict(id=name, description="按钮完整显示", method="visual_review", procedure="查看截图")
        for name in ("layout", "ending")]), "web")
    response[field] = ([dict(criterion_id="ending", status="passed", detail="未选择的视觉项")]
                       if field == "assessments" else [issue(criterion_id="ending")])
    output = review(ctx, records[0], criterion_ids=["layout"])
    assert "未形成有效结果" in output.text
    assert "visual_review" not in records[0]


def test_review_model_view_compacts_audit_fields_and_lists_attached_resolvable_ids(visual):
    svc, ctx, records, response = visual
    records[0]["scenario"] = dict(name="完整流程", device="desktop", steps=[dict(action="click", label="开始")] * 30)
    response["issues"] = [{**issue(), "kind": "suggestion", "detail": "按钮次级配色可再柔和"}]
    output = review(ctx, records[0])
    payload = json.loads(output.text)
    saved = records[0]["visual_review"]
    assert "sources" in saved and "frames" in saved and "review_context" in saved
    assert "scenario" in saved["issues"][0]["origin"]
    for omitted in ("sources", "references", "frames", "review_context", "contract_hash"):
        assert omitted not in payload
    assert "scenario" not in payload["issues"][0]["origin"]
    assert payload["issues"][0]["origin"]["evidence_id"] == records[0]["id"]
    assert "无 blocker/major 缺陷" in payload["note"]
    response["issues"] = [issue()]
    major_payload = json.loads(review(ctx, records[1]).text)
    assert "note" not in major_payload
    current, obligations = next_visual_round(visual)
    review(ctx, current[0], frame_files=["frame-0.png"])
    unattached_prompt = svc.model.requests[-1]["messages"][0]["content"][0]["text"]
    assert "本次已附原图可核销编号：[]" in unattached_prompt
    review(ctx, current[0], frame_files=["frame-1.png"])
    attached_prompt = svc.model.requests[-1]["messages"][0]["content"][0]["text"]
    assert json.dumps([obligations[0]["id"]]) in attached_prompt

