"""Scene cues, exact history references and review scheduling use no additional model turns."""
import asyncio
from copy import deepcopy
import json
from types import SimpleNamespace

import pytest

from ruojing.runtime import agent_delivery
from ruojing.runtime.draft_context import compact_delivery
from ruojing.runtime.mind_draft import draft_brief
from ruojing.runtime.native_images import REFS_KEY, MAX_REQUEST_IMAGES, RETIRED_NOTE
from ruojing.runtime.request_guards import PROVENANCE_KEY, PROVENANCE_RUNTIME
from ruojing.runtime.tool_receipts import make_tool_receipt, TOOL_RECEIPT_KEY

DRAFT = dict(reason="maker", previews=[dict(id="p", device="mobile", ok=True, revision="v")])
TEXT = "first\n" + "代码" * 260 + "\nlast"


def add(history, tool, arguments, output, ok=True, **extra):
    ident = f"tool_{len(history)}"
    fn = dict(name=tool, arguments=json.dumps(arguments, ensure_ascii=False))
    history.append(dict(role="assistant", tool_calls=[dict(id=ident, function=fn)]))
    receipt = make_tool_receipt(call_id=ident, tool_name=tool, arguments=arguments, ok=ok, output_text=output)
    history.append(dict(role="tool", tool_call_id=ident, content=output, **{TOOL_RECEIPT_KEY:receipt}, **extra))


def test_scene_prompt_is_short_and_unspecific():
    text = draft_brief(dict(silent=True))
    assert len(text) < 400 and "行动前" in text and "行动后" in text and "选择前" in text
    assert "题面和信息可见范围" in text and "小屏" in text
    assert "同屏" in text and "遮住操作栏" in text
    assert all(word not in text for word in ("云邮局", "猫", "岛", "打分", "像素", "playthrough"))


def test_page_handoff_shows_the_last_success_before_retiring_it():
    history = [dict(role="user", content="玩家要求")]
    draft = dict(DRAFT, reason="pages", status="submitted", handoff_step=7)
    result = dict(id="p", device="mobile", revision="v", ok=True, last_observation="画面"*650,
                  evidence_scope="choice_preview", preview_source="game_mind")
    add(history, "play_game", {}, json.dumps(result), _images=[dict(path="frame")])
    before = deepcopy(history)
    assert compact_delivery(history,draft,step=7) == (before,{})
    assert compact_delivery(history,draft,step=6) == (before,{})
    assert compact_delivery(history,dict(draft,reason="steering"),step=8) == (before,{})
    assert compact_delivery(history,dict(draft,reason="budget"),step=8) == (before,{})
    after, stats = compact_delivery(history,draft,step=8)
    assert stats["preview_images"] == 1 and "_images" not in after[-1]
    assert history == before


@pytest.mark.parametrize("case", ["ok", "not_seen", "other_path", "partial", "template", "bad_receipt",
                                  "edited", "failed", "missing_write", "native", "other", "altered", "stale"])
def test_read_reference_requires_an_exact_successful_visible_write(case):
    messages = [dict(role="user", content="请保留完整需求")]
    if case != "missing_write":
        add(messages, "write_file", dict(path="a.js", content=TEXT), "saved", ok=case!="failed")
    if case == "edited":
        add(messages, "edit_file", dict(path="a.js", edits=[]), "edited")
    if case == "native":
        messages[1]["_native_history"] = ["kept"]
    args = dict(path="b.js" if case=="other_path" else "a.js")
    if case == "template":
        args["source"] = "template"
    text = "\n".join(f"{n:>5}| {line}" for n,line in enumerate(TEXT.splitlines(),1))
    if case == "partial":
        args.update(offset=1,limit=1)
        text = text.splitlines()[1] + "\n…（还有 1 行，用 offset 继续读取）"
    if case == "altered":
        text += "!"
    add(messages, "read_file", args, text)
    index = len(messages)-1
    if case == "bad_receipt":
        messages[index][TOOL_RECEIPT_KEY]["output_sha256"] = "invalid"
    if case == "stale":
        messages[1]["tool_calls"][0]["function"]["arguments"] = "{}"
    if case != "not_seen":
        messages.append(dict(role="assistant",content="继续"))
    before = deepcopy(messages)
    out, stats = compact_delivery(messages, DRAFT if case != "other" else dict(reason="pages"))
    assert messages == before
    if case in ("ok", "partial", "native"):
        assert "逐行一致" in out[index]["content"] and stats["read_chars"] > 400
        if case == "partial":
            assert "还有 1 行" in out[index]["content"]
        assert out[:index] == before[:index] and out[index][TOOL_RECEIPT_KEY] == before[index][TOOL_RECEIPT_KEY]
    else:
        assert not stats and out == before


@pytest.mark.parametrize("case", ["ok", "status", "unmarked", "ambiguous", "wrong_hash", "runtime_only", "wrong_page"])
def test_reference_after_edit_needs_a_seen_matching_page(case):
    messages = []
    add(messages, "write_file", dict(path="game.js", content=TEXT), "saved")
    add(messages, "edit_file", dict(path="game.js", edits=[
        dict(old="代码" if case == "ambiguous" else "first", new="before"),
        dict(old="last", new="after"),
    ]), "edited")
    if case == "wrong_hash":
        messages[-1][TOOL_RECEIPT_KEY]["args_sha256"] = "bad"
    if case in ("status", "unmarked"):
        messages[-1]["content"] += "\n\n[运行状态] 第 2/10 步"
        messages[-1]["_has_status_line"] = case == "status"
    page = "    2| " + "代码" * 260 + "\n    3| " + ("last" if case == "wrong_page" else "after")
    add(messages, "read_file", dict(path="game.js", offset=1), page)
    if case == "status":
        messages[-1]["content"] += "\n\n[本地任务预算] 第 3/10 步"
        messages[-1]["_has_status_line"] = True
    add(messages, "read_file", dict(path="game.js", offset=1), page)
    if case == "runtime_only":
        messages[-2][PROVENANCE_KEY] = PROVENANCE_RUNTIME
    original = deepcopy(messages)
    out, stats = compact_delivery(messages, DRAFT)
    assert messages == original and out[-2:] == original[-2:]
    if case in {"ok", "status"}:
        assert "2–3" in out[5]["content"] and "edit_file" in out[5]["content"]
        assert stats == {"read_chars": len(original[5]["content"]) - len(out[5]["content"])}
        if case == "status":
            assert out[5]["content"].endswith("\n\n[本地任务预算] 第 3/10 步")
    else:
        assert out == original and not stats


@pytest.mark.parametrize("case", ["ok", "retired", "failed", "partial", "formal", "other", "wrong_hash", "steering"])
def test_only_confirmed_previews_retire_on_the_outbound_copy(case):
    report = dict(id="p", device="mobile", revision="v", ok=True, world_model=dict(review=["诊断"]),
                  preview_source="game_mind", evidence_scope="choice_preview", last_observation="a"*1200)
    if case == "failed":
        report["ok"] = False
    if case == "partial":
        report["blocked_inputs"] = ["unreachable"]
    if case == "formal":
        report.pop("evidence_scope")
    if case == "other":
        report["revision"] = "other"
    history = [dict(role="user",content="材料",_images=[dict(path="user")])]
    add(history, "play_game", {}, json.dumps(report), _images=[dict(path="frame")])
    if case == "retired":
        history[-1].pop(REFS_KEY)
        history[-1]["content"] += "\n"+RETIRED_NOTE.format(limit=MAX_REQUEST_IMAGES)
    if case == "wrong_hash":
        history[-1]["content"] += " "
    history.append(dict(role="assistant",content="初稿完成"))
    before = deepcopy(history)
    out, stats = compact_delivery(history, DRAFT if case!="steering" else dict(reason="steering"))
    assert before == history and out[0] == before[0]
    if case in ("ok", "retired"):
        assert stats["preview_chars"] > 0 and stats["preview_images"] == int(case=="ok")
        assert REFS_KEY not in out[2] and json.loads(out[2]["content"])["world_model"] == report["world_model"]
        assert "不计入交付" in out[2]["content"]
    else:
        assert not stats and out == before


@pytest.mark.parametrize("mode", ["draft", "assisted", "other_revision", "steered", "off"])
@pytest.mark.parametrize("case", ["audio", "assets", "design", "optional", "unknown", "stale", "visual"])
def test_automatic_review_waits_for_current_required_failures_only(monkeypatch, case, mode):
    revision = "v"
    store = SimpleNamespace(game_revision=lambda _: revision)
    reports = [dict(id=dev, device=dev, ok=True, entry="index.html", steps=[{}]) for dev in ("desktop","mobile")]
    reports[1].update(canvas_scale=dict(x_to_y=.71), scene_reading=dict(kind="fixed_labels"))
    state = dict(game_production=dict(game_mind=mode!="off", game_mind_draft=mode=="draft"), playtests={},
                 acceptance=dict(web_coverage=dict(devices=["desktop","mobile"])),
                 engine_checks={name:dict(revision=revision,ok=True) for name in ("validate","run")})
    ctx = SimpleNamespace(state=state, services=SimpleNamespace(storage=store, redact=lambda s:s), project_id="p",
                          run_id="r", emit=lambda *_:None, polish_candidate=False, review_runtime=None)
    monkeypatch.setattr(agent_delivery, "verified_attempts", lambda *_:(reports,reports,[]))
    monkeypatch.setattr(agent_delivery, "device_evidence", lambda *_: None)
    monkeypatch.setattr(agent_delivery, "gameplay_frames", lambda *_:[True])
    monkeypatch.setattr(agent_delivery, "device_rubrics", lambda *_:{})
    seen = []
    async def invoke(call, key):
        seen.append(json.loads(call.arguments))
        return True, SimpleNamespace(artifacts=[])
    execution = dict(mind_opening=True, mind_draft_done=mode=="draft", steering_seen=mode=="steered")
    if mode != "draft":
        execution["mind_attempted"] = "old" if mode=="other_revision" else revision
    agent = SimpleNamespace(ctx=ctx, execution=execution, _history=[],
                            _call_scope=lambda:["review_playtest"], _has_steering=lambda **_:False,
                            _call=invoke, _checkpoint=lambda:None, result=SimpleNamespace(diagnostics={},artifacts=[]))
    rows = [dict(revision="old" if case=="stale" else revision, id="production_"+case, required=case!="optional",
                 status="unverified" if case=="unknown" else "failed", detail="失败说明")]
    async def review():
        await agent_delivery.review_delivery_frames(agent,quality_results=rows)
    asyncio.run(review())
    if case in ("audio", "assets", "design") and mode in ("draft", "assisted"):
        assert seen == [] and "失败说明" in agent._history[-1]["content"]
        assert agent.execution["delivery_visual_attempts"] == []
        asyncio.run(review())
        assert len(agent._history) == len(agent.result.diagnostics["mind_review_deferred"]) == 1
        rows[0]["status"] = "passed"
        asyncio.run(review())
    assert [item["evidence_id"] for item in seen] == ["desktop","mobile"]
    assert all(("判断线索" in item["focus"]) == (mode=="draft") for item in seen)
    assert "横纵缩放" in seen[1]["focus"] and "落到了新对象上" in seen[1]["focus"]
    assert "共用底栏" not in seen[1]["focus"] and "横纵缩放" not in seen[0]["focus"]
    asyncio.run(review())
    assert len(seen)==2
