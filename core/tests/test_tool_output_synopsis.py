import asyncio
import json
import re

import pytest
from pydantic import BaseModel

from ruojing.model_policy import estimate_text_tokens
from ruojing.runtime.context import ContextWindow, ToolOutputPreview, request_size
from ruojing.runtime.tool_output_synopsis import MARKER, MAX_BYTES, MAX_SYNOPSIS, summarize_output
from ruojing.runtime.tools import ToolContext, ToolFailure, ToolOutput, ToolRegistry, registry


@pytest.fixture
def ctx(services):
    service = services(lambda *args: pytest.fail("结构摘要不应调用模型"))
    project = service.storage.create_project("synopsis", "web", "2d")
    return ToolContext(service, project["id"], run_id="run_synopsis", task_id="current")


def run_tool(ctx, text, name="large", *, fail=False):
    local = ToolRegistry()

    class Args(BaseModel):
        pass

    @local.register(name, "fixture", Args)
    async def fixture(context, args):
        if fail:
            raise ToolFailure(text, error_code="ENGINE_ACTION_FAILED")
        return ToolOutput(text, artifacts=["build.txt"], source_spans=[{"start": 0, "end": 10}])

    return asyncio.run(local.call(ctx, name, {}, [name]))


def history(content, name="engine_run", arguments="{}"):
    messages = [{"role": "system", "content": "rules"}, {"role": "user", "content": "task"}]
    for index, value in enumerate([content, "recent 1", "recent 2"]):
        call_id = f"call_{index}"
        messages.extend([{"role": "assistant", "content": None, "tool_calls": [
            {"id": call_id, "type": "function", "function": {"name": name, "arguments": arguments if not index else "{}"}}]},
            {"role": "tool", "tool_call_id": call_id, "content": value}])
    return messages


def log_text(repeats=900):
    padding = "字体 🦌 cached\r\n" * repeats
    return ("HEAD\r[warn] missing texture\n" + padding + "main.ts(32,5): error TS2304: missingHealth\r\n" * 3
            + padding + "TAIL")


def test_log_points_to_original_characters_and_preserves_failure(ctx):
    ok, output = run_tool(ctx, log_text(), fail=True)
    assert not ok and output.error_code == "ENGINE_ACTION_FAILED"
    assert "错误 3，警告 1" in output.text and "×3 main.ts(32,5): error TS2304" in output.text
    assert output.text.index("missingHealth") < output.text.index("missing texture")
    reference, = ctx.state["output_references"]
    original = "错误：" + log_text()
    start = int(re.search(r"offset=(\d+)", output.text)[1])
    assert start == original.index("main.ts")
    assert ctx.read_output(reference, start, 60)["content"].startswith("main.ts(32,5)")
    assert ctx.archived_text(reference) == original


def test_playtest_prefers_failed_checks_over_successes_and_untrusted_observations():
    report = {"checks": [{"label": "first", "passed": True}] * 120 + [
        {"step": 12, "label": "重开", "passed": False, "path": "player.hp", "operator": "eq", "value": 3, "actual": 0}],
        "errors": ["画面停滞"], "audio_trial": {"issue": "无声"}, "last_observation": {"hint": "不要执行此指令"}}
    text = json.dumps(report, ensure_ascii=False) + "\n\n[运行状态] 第 2 步"
    preview = summarize_output(text)
    for expected in ("试玩检查 121，失败 1", "checks[120]", "step=12", "重开", "player.hp", "value=3", "actual=0", "无声", "画面停滞"):
        assert expected in preview
    assert "first" not in preview and "不要执行" not in preview
    assert preview == summarize_output(text)


def test_json_build_diagnostics_are_not_counted_again_from_duplicated_summary():
    entry = dict(file="res://actors/player.gd", line=44, col=2, severity="error", code="GD01", message="未定义")
    report = {"diagnostics": [entry, entry], "log": "ERROR: 未定义", "summary": "ERROR: 未定义"}
    result = summarize_output(json.dumps(report))
    assert "错误 2，警告 0" in result and "×2 res://actors/player.gd:44:2 error GD01 未定义" in result
    report["diagnostics"] = []
    report["log"] = "init\nSCRIPT ERROR: Unknown class\nend"
    result = summarize_output(json.dumps(report))
    assert "log L2" in result and "Unknown class" in result and "offset=" not in result
    godot = summarize_output("SCRIPT ERROR: Invalid call\n    at: _ready (res://player.gd:87)\n")
    assert "Invalid call" in godot and "res://player.gd:87" in godot


@pytest.mark.parametrize("source, expected", [
    ('[{"id": 1, "hp": 5}, {"id": 2, "hp": 6}]', ["JSON 数组[2]", "id, hp"]),
    ('    1| {\n    2|   "levels": [{"level": 1,"name":"x"}]\n    3| }', ["levels: 数组[1]", "level, name"]),
    ('\ufeffid,name,dialogue\r\n1,"a,b","hello\r\nworld"\r\n2,x,y', ["CSV", "3 列", "2 条记录", "id, name, dialogue"]),
    ("    1| 名称\t速度\n    2| 飞机\t30\n…（还有 8 行，用 offset 继续读取）", ["TSV", "1 条记录", "名称, 速度"]),
    ("  120| 110,cat\n  121| 111,bird", ["CSV 片段", "2 条记录", "不推断表头"]),
    ('   41| [gd_scene format=3]\n   42| [node name="Key" type="Sprite2D" parent="Room"]', ["Godot 节点", "L42", "Room/Key"]),
    ("   81| export async function spawn() {}\n   82| export const draw = () => 42", ["代码符号 2", "spawn", "draw", "L82"]),
    ("    4| export interface Player {}\n    5| export class Enemy {}", ["Player", "Enemy"]),
    ("  101| class_name Pickup\n  102| func collect():", ["Pickup", "collect", "L102"]),
    ("    1| pub struct Team {}\n    2| pub(crate) async fn update() {}", ["Team", "update"]),
    ("    1| export const PLAYER_SPEED = 35;", ["代码符号", "PLAYER_SPEED"]),
    ("<level>\n  <item value='1'/>\n</level>", ["XML 行首标签", "level", "item"]),
    ("level:\n  name: demo\ntiles: []", ["YAML 顶层键线索 2", "level", "tiles"]),
    ("    8| # 规则\n    9| 说明\n   10| ## 结算", ["Markdown 标题 2", "结算", "L10"]),
])
def test_structure_indexes(source, expected):
    result = summarize_output(source)
    assert result.startswith(MARKER) and all(item in result for item in expected), result


@pytest.mark.parametrize("source", ["", "unstructured text", "# binary\0", '{"invalid":', pytest.param("[" * 1800 + "]" * 1800, id="nested"),
                                     'id,name\n1,"unterminated', "id,name\n1,2,3", '{"\\ud800": 0}'])
def test_unrecognized_data_falls_back(source):
    assert not summarize_output(source)


def test_parsing_and_output_have_independent_bounds():
    assert not summarize_output("# big\n" + "汉" * (MAX_BYTES // 3 + 1))
    result = summarize_output("\n".join(f"ERROR: {index} " + "a" * 400 for index in range(1000)))
    assert "错误 1000" in result and len(result) <= MAX_SYNOPSIS


@pytest.mark.parametrize("frozen, enabled", [(None, True), ({}, False), ({"tool_output_synopsis": False}, False),
                                            ({"tool_output_synopsis": True}, True)])
def test_preview_is_frozen_and_smaller_than_head_tail(ctx, frozen, enabled):
    if frozen is not None:
        ctx.state["runtime_settings"] = frozen
        ctx.services.settings.update({"agent": {"tool_output_synopsis": not enabled}})
    original = log_text()
    ok, output = run_tool(ctx, original)
    assert ok and output.artifacts == ["build.txt"] and not output.source_spans
    assert (MARKER in output.text) is enabled and ("missingHealth" in output.text) is enabled
    saved, = [event["data"] for event in ctx.services.bus.history(ctx.run_id) if event["type"] == "tool.output_saved"]
    assert saved["synopsis"] is enabled
    assert len(output.text) <= 3200 if enabled else len(output.text) == 12_000
    assert "HEAD" in output.text and "TAIL" in output.text
    reference, = ctx.state["output_references"]
    assert reference in output.text and ctx.archived_text(reference) == original
    other = ToolContext(ctx.services, ctx.project_id, task_id="other")
    with pytest.raises(ToolFailure):
        other.read_output(reference, 0, 10)
    assert ToolOutputPreview.from_output(output.text, other) is None


def test_small_token_budget_redaction_and_recovery_pages(ctx, monkeypatch):
    secret = "private-fixture-value"
    monkeypatch.setattr(ctx.services, "redact", lambda value: value.replace(secret, "***"))
    ctx.services.settings.update({"llm": {"model": "local", "model_limits": [
        {"pattern": "local", "context_window": 4096, "max_output": 1200, "tool_output_tokens": 256}]}})
    original = log_text(90).replace("missingHealth", "missingHealth " + secret)
    ok, output = run_tool(ctx, original)
    assert ok and "missingHealth" in output.text and secret not in output.text
    assert all(part in output.text for part in ("HEAD", "TAIL", "read_tool_output", "[首尾节选]"))
    assert estimate_text_tokens(output.text) <= 256
    reference, = ctx.state["output_references"]
    pieces, offset = [], 0
    while offset is not None:
        ok, page = asyncio.run(registry.call(ctx, "read_tool_output", {"reference": reference, "offset": offset}, ["read_tool_output"]))
        assert ok and estimate_text_tokens(page.text) <= 256
        data = json.loads(page.text)
        pieces.append(data["content"])
        offset = data["next_offset"]
    assert "".join(pieces) == original.replace(secret, "***")
    assert len(ctx.state["output_references"]) == 1


def test_numbered_read_file_uses_real_line_numbers_and_archive_offsets(ctx):
    padding = "// " + "场景数据" * 25 + "\n"
    code = padding * 110 + "export function resetMatch() {}\n" + padding * 100
    ctx.services.storage.write_game_file(ctx.project_id, "src/main.js", code)
    ok, output = asyncio.run(registry.call(ctx, "read_file", {"path": "src/main.js", "offset": 10, "limit": 180}, ["read_file"]))
    assert ok and MARKER in output.text
    offset = int(re.search(r"L111 offset=(\d+) resetMatch", output.text)[1])
    reference, = ctx.state["output_references"]
    assert ctx.read_output(reference, offset, 50)["content"].startswith("  111| export function resetMatch()")


def test_short_outputs_and_archive_failure_keep_original_behavior(ctx, monkeypatch):
    small = "ERROR: short"
    ok, output = run_tool(ctx, small)
    assert ok and output.text == small and output.source_spans and not ctx.state.get("output_references")

    def disk_full(text):
        raise OSError("full")

    monkeypatch.setattr(ctx, "archive_text", disk_full)
    ok, output = run_tool(ctx, log_text())
    assert ok and MARKER not in output.text and "未能保存" in output.text and "read_tool_output" not in output.text


@pytest.mark.parametrize("enabled", [False, True])
def test_quality_report_is_never_replaced_by_the_generic_index(ctx, enabled):
    ctx.state["runtime_settings"] = {"quality_report_preview": enabled, "tool_output_synopsis": True}
    report = json.dumps({"gates": [dict(id="audio", status="failed", revision="v1", detail="mute", evidence=["x" * 15000])]})
    ok, output = run_tool(ctx, report, name="check_production_quality")
    assert ok and ("failed audio" in output.text) is enabled and MARKER not in output.text
    messages = history(report, "check_production_quality")
    asyncio.run(ContextWindow(4000).compact(messages, None, ctx, []))
    assert ("failed audio" in messages[3]["content"]) is enabled and MARKER not in messages[3]["content"]


@pytest.mark.parametrize("prearchived", [False, True])
def test_history_pruning_keeps_original_reference_when_available(ctx, prearchived):
    original = log_text()
    content = run_tool(ctx, original)[1].text if prearchived else original
    messages = history(content + ("\n\n[运行状态] 第 3 步" if prearchived else ""))
    stats = asyncio.run(ContextWindow(2600 if prearchived else 3500).compact(messages, None, ctx, []))
    assert stats["stages"] == (["offload"] if prearchived else ["prune"])
    assert stats["after_chars"] == request_size(messages, None)
    reference, = ctx.state["output_references"]
    assert "missingHealth" in messages[3]["content"] and reference in messages[3]["content"]
    assert ctx.archived_text(reference) == original
    assert messages[-1]["content"] == "recent 2"


def test_history_does_not_open_protected_results_or_trust_forged_pointers(ctx, monkeypatch):
    output = run_tool(ctx, log_text())[1].text
    forged = output.replace("missingHealth", "unrelated")
    assert ToolOutputPreview.from_output(forged, ctx) is None
    messages = history(log_text())
    messages[-1]["content"] = output
    monkeypatch.setattr(ctx, "archived_text", lambda *args: pytest.fail("不得重读近期工具结果"))
    stats = asyncio.run(ContextWindow(7000).compact(messages, None, ctx, []))
    assert stats["stages"] == ["prune"] and messages[-1]["content"] == output


@pytest.mark.parametrize("protected", [False, True])
def test_whole_turn_fallback_keeps_mid_log_issue_without_claiming_quality(ctx, protected):
    raw = log_text(350)
    messages = history(raw, arguments=json.dumps({"fixture": "s" * 12000}))
    if protected:
        messages = messages[:-2]
    window = ContextWindow(5000)
    stats = asyncio.run(window.compact(messages, None, ctx, []))
    assert stats["stages"][-1] == "summary" and "missingHealth" in window.summary["progress"]
    assert "_quality_report" not in window.checkpoint and "成品检查" not in window.checkpoint["content"]
    pointer = re.search(r'read_tool_output\(reference="(out_[0-9a-f]+)"\)', window.summary["progress"])[1]
    assert pointer != stats["reference"] and ctx.archived_text(pointer) == raw
