"""Delivery request compaction never changes the original preview or formal routes."""
from copy import deepcopy
import json
from types import SimpleNamespace

import pytest

from conftest import call, reply
from ruojing.runtime.draft_context import compact_opening
from ruojing.runtime.native_images import REFS_KEY
from ruojing.runtime.request_guards import PROVENANCE_KEY, PROVENANCE_RUNTIME
from ruojing.runtime.tool_receipts import make_tool_receipt, TOOL_RECEIPT_KEY
from ruojing.tools.playtest import digest, verified_playtest_report
from test_mind_delivery import create, prototype
from test_mind_scene import TEXT, add


def example():
    report = dict(id="p", device="mobile", ok=True, revision="v", evidence_scope="choice_preview",
                  preview_source="game_mind", input_actions=["touch"], checks=[{"passed": True}],
                  last_observation=dict(state=dict(phase="playing"), controls=["按钮"] * 800),
                  co_play=dict(predicates=True, evaluated=1), motion_sampling=dict(frames=3), scene_reading=dict(kind="contrast"),
                  turn_trade=dict(spend_step=1, refill_step=2, resource="fuel", cost=1, metric="score", gain=2),
                  result_warning="请核对结算显示的回合数。",
                  canvas_scale=dict(x_to_y=.78), scene_crop=dict(step=1), world_model=dict(observed=2))
    ctx = SimpleNamespace(run_id="run", state={"choice_previews": {"p": dict(report, run_id="run")}})
    first = dict(device="mobile", revision="v", ok=True, step=3)
    diagnostics = dict(mind_preview=dict(first, evidence_id="p"), free_preview=first)
    ident = "rj_mind_preview"
    fn = dict(name="play_game", arguments='{"device":"mobile"}')
    output = json.dumps(report, ensure_ascii=False)
    receipt = make_tool_receipt(call_id=ident, tool_name="play_game", arguments=fn["arguments"], ok=True, output_text=output)
    messages = [
        {"role": "user", "content": "保留本轮要求", REFS_KEY: ["my_reference"]},
        {"role": "assistant", PROVENANCE_KEY: PROVENANCE_RUNTIME, "tool_calls": [dict(id=ident, function=fn)]},
        {"role": "tool", "tool_call_id": ident, "content": output, TOOL_RECEIPT_KEY: receipt, REFS_KEY: ["first", "second"]},
        {"role": "user", PROVENANCE_KEY: PROVENANCE_RUNTIME, "content": "交付要求"},
        {"role": "assistant", "tool_calls": [dict(id="next", function=fn)]},
        {"role": "tool", "tool_call_id": "next", "content": "最新报告", REFS_KEY: ["current"]},
    ]
    return messages, ctx, diagnostics


@pytest.mark.parametrize("case", ["ok", "first", "no_response", "runtime_only", "other_run", "formal", "manual",
                                  "changed", "new_build", "failed", "blocked", "missing", "no_input", "bad_digest",
                                  "bad_registry", "bad_key", "bad_diagnostic", "bad_receipt"])
def test_compact_only_seen_runtime_preview(case):
    messages, ctx, diagnostics = example()
    entry = ctx.state["choice_previews"]["p"]
    if case == "no_response":
        del messages[4:]
    if case == "runtime_only":
        messages[4][PROVENANCE_KEY] = PROVENANCE_RUNTIME
    if case == "manual":
        messages[1].pop(PROVENANCE_KEY)
    if case == "other_run":
        ctx.run_id = "other"
    if case == "formal":
        entry.pop("evidence_scope")
    if case == "changed":
        messages[2]["content"] += " "
    if case == "new_build":
        diagnostics["free_preview"]["revision"] = "new"
    if case == "failed":
        entry["ok"] = False
    if case == "blocked":
        entry["blocked_inputs"] = ["#start"]
    if case == "missing":
        ctx.state.clear()
    if case == "bad_registry":
        ctx.state["choice_previews"] = [entry]
    if case == "bad_key":
        diagnostics["mind_preview"]["evidence_id"] = ["p"]
    if case == "bad_diagnostic":
        diagnostics["free_preview"] = ["malformed"]
    if case == "bad_receipt":
        messages[2][TOOL_RECEIPT_KEY] = ["malformed"]
    if case == "no_input":
        entry["input_actions"] = []
    if case == "bad_digest":
        messages[2][TOOL_RECEIPT_KEY]["args_sha256"] = "altered"
    previous = deepcopy((messages, ctx, diagnostics))
    out, stats = compact_opening(messages, ctx, diagnostics, 3 if case == "first" else 4)
    assert previous == (messages, ctx, diagnostics)
    if case != "ok":
        assert out == messages and stats == {}
        return
    assert out[:2] == messages[:2] and out[3:] == messages[3:]
    assert REFS_KEY not in out[2] and out[2][TOOL_RECEIPT_KEY] == messages[2][TOOL_RECEIPT_KEY]
    shorter = json.loads(out[2]["content"])
    for key in ("co_play", "motion_sampling", "world_model", "scene_reading", "canvas_scale", "scene_crop",
                "turn_trade", "result_warning", "checks", "evidence_scope"):
        assert shorter[key] == entry[key]
    assert shorter["last_observation"] == dict(state=dict(phase="playing"))
    assert stats == dict(preview_images=2, preview_chars=len(messages[2]["content"]) - len(out[2]["content"]))


@pytest.mark.parametrize("case", ["ok", "first", "runtime", "bad_receipt", "template", "failed"])
def test_opening_compacts_only_seen_verified_reads(case):
    messages, ctx, diagnostics = example()
    del messages[4:]
    add(messages, "write_file", dict(path="main.js", content=TEXT), "saved")
    page = "\n".join(f"{n:>5}| {line}" for n, line in enumerate(TEXT.splitlines(), 1))
    add(messages, "read_file", dict(path="main.js", source="template" if case == "template" else "game"),
        page, ok=case != "failed")
    if case == "bad_receipt":
        messages[-1][TOOL_RECEIPT_KEY]["output_sha256"] = "stale"
    if case != "first":
        add(messages, "read_project", {}, "latest")
        if case == "runtime":
            messages[-2][PROVENANCE_KEY] = PROVENANCE_RUNTIME
    original = deepcopy(messages)
    out, stats = compact_opening(messages, ctx, diagnostics, 5)
    assert messages == original and out[-1] == original[-1]
    if case == "ok":
        assert "逐行一致" in out[7]["content"] and stats["read_chars"] > 400
        assert stats["preview_images"] == 2
    else:
        assert "read_chars" not in stats and out[7] == original[7]


def test_seen_overview_preserves_design_world_diagnostics_and_user_text():
    messages, ctx, diagnostics = example()
    project = dict(files=["game.js"], assets=[], creation_state=dict(actions=["action"] * 80),
                   world_model={"focus": ["play"], "errors": ["bad state"]}, design_doc="one   two\nthree")
    raw = json.dumps(project, indent=1)
    add(messages, "read_project", {"game_mind": True}, raw)
    messages[-2][PROVENANCE_KEY] = PROVENANCE_RUNTIME
    add(messages, "read_project", {"world_focus": "play"}, raw)
    add(messages, "read_project", {}, raw)
    original = deepcopy(messages)
    out, stats = compact_opening(messages, ctx, diagnostics, 6)
    assert original == messages and out[-1] == messages[-1] and out[-5] == messages[-5]
    assert json.loads(out[-3]["content"]) == project
    assert stats["project_chars"] == len(raw) - len(out[-3]["content"]) > 0


def test_automatic_mobile_preview_visible_once_before_its_context_is_reduced(services):
    def script(messages, tools):
        count = len(service.model.requests)
        if count == 1:
            return prototype()
        if count == 2:
            return reply("", call("read_file", path="src/main.js"))
        return reply("暂未完成。")

    service = services(script)
    service.settings.update({
        "llm": {"model": "seer", "model_limits": [
            {"pattern": "seer", "context_window": 200000, "max_output": 4096, "vision": True}]},
        "agent": {"native_image_input": True, "web_game_mind_draft": False},
    })
    project = service.storage.create_project("林地", "web", "2d")
    if not service.engine_for(project).browser():
        pytest.skip("needs Chromium")
    run = create(service, project)
    first, later = [request["messages"] for request in service.model.requests[1:3]]

    def get(messages):
        return json.loads(next(m["content"] for m in messages if m.get("tool_call_id") == "rj_mind_preview"))

    before, after = get(first), get(later)
    assert not before["co_play"]["predicates"] and "首玩未发现可推演条件" in before["note"]
    assert len(before["screenshots"]) == 3 and "screenshots" not in after
    assert before["world_model"] == after["world_model"] and before["co_play"] == after["co_play"]
    assert before["last_observation"]["state"] == after["last_observation"]["state"]
    assert "image_url" in str(first) and "image_url" not in str(later)
    task = run["tasks"][0]
    saved = task["diagnostics"]["mind_context_saved"]
    assert saved["preview_images"] >= 3 and saved["preview_chars"] > 0
    pid = project["id"]
    folder = service.storage.project_dir(pid) / "runtime" / "playtests" / before["id"]
    args = service.storage, pid, before["id"], digest((folder / "report.json").read_bytes())
    report = verified_playtest_report(*args, allow_preview=True)
    assert len(report["screenshots"]) == 3 and report["co_play"] == before["co_play"]
    with pytest.raises(ValueError, match="不能用于交付"):
        verified_playtest_report(*args)
