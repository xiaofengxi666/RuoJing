"""Compare compaction previews of saved production reports, optionally using DashScope Qwen4-Max."""
import argparse
import asyncio
import hashlib
import json
import os
import re
import sys
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ruojing.runtime.context import ContextWindow, model_messages
from ruojing.runtime.tools import ToolContext
from ruojing.services import Services


MODEL = "qwen4-max"
DASHSCOPE_URL = "https://dashscope.aliyuncs.com/compatible-mode/v1/"
QUESTION = "按工程检查的原始编号，列出所有 failed 和 unverified 项，分别填写两个数组。"
OPTIONS = {"temperature": 0, "seed": 17, "enable_thinking": False, "max_tokens": 512, "tool_choice": "required"}
MAX_CALLS = 4
TOOLS = [
    {"type": "function", "function": {"name": "read_tool_output", "description": "按字符偏移回读原文，每页最多 4000 字符。",
     "parameters": {"type": "object", "properties": {"reference": {"type": "string"}, "offset": {"type": "integer"}},
                    "required": ["reference"]}}},
    {"type": "function", "function": {"name": "submit", "description": "分别提交所有失败和未验证的原始检查编号。",
     "parameters": {"type": "object", "properties": {
         "failed": {"type": "array", "items": {"type": "string"}},
         "unverified": {"type": "array", "items": {"type": "string"}}}, "required": ["failed", "unverified"]}}},
]


class ExperimentContext(ToolContext):
    """Use the same public handle in paired inputs when the archived contents match."""

    def archive_text(self, text):
        alias = "out_" + hashlib.sha256(text.encode("utf-8")).hexdigest()[:32]
        refs = self.writable_state().setdefault("output_references", {})
        if alias not in refs:
            reference = super().archive_text(text)
            refs[alias] = refs.pop(reference)
        return alias


def request_turn(client, history, tools, options):
    response = client.post("chat/completions", json={"model": MODEL, "messages": model_messages(history), "tools": tools, **options})
    if response.is_error:
        try:
            error = response.json().get("error", {}).get("code")
        except (AttributeError, ValueError):
            error = None
        raise RuntimeError(f"DashScope HTTP {response.status_code} ({error or 'unknown'})")
    body = response.json()
    model = body.get("model", "")
    if model != MODEL and not model.startswith(MODEL + "-"):
        raise ValueError(f"Unexpected model in DashScope response: {model!r}")
    usage = body.get("usage") or {}
    choice = body["choices"][0]
    metrics = dict(model=model, finish_reason=choice["finish_reason"], prompt_tokens=usage.get("prompt_tokens"),
                   output_tokens=usage.get("completion_tokens"),
                   cached_tokens=(usage.get("prompt_tokens_details") or {}).get("cached_tokens"))
    return choice["message"], metrics


def model_trial(ctx, preview, reference, alias, expected, client):
    history = [
        {"role": "system", "content": "只依据本次检查记录回答。证据足够时调用 submit，空数组表示该类为零。"
         "需要原文时调用 read_tool_output，从 offset=0 开始，用 next_offset 翻页。"},
        {"role": "user", "content": QUESTION + "\n\n检查记录\n" + preview.replace(reference, alias)},
    ]
    reads = []
    submitted = None
    calls = []
    stop_reason = "call_limit"
    for _ in range(MAX_CALLS):
        message, metrics = request_turn(client, history, TOOLS, OPTIONS)
        calls.append(metrics)
        tool_calls = message.get("tool_calls")
        if not tool_calls:
            stop_reason = "no_tool_call"
            break
        history.append({"role": "assistant", "content": None, "tool_calls": tool_calls})
        for call in tool_calls:
            fn = call["function"]
            try:
                args = json.loads(fn["arguments"])
            except (KeyError, ValueError, TypeError):
                args = None
            if not isinstance(args, dict):
                page = {"error": "工具参数须为 JSON 对象。"}
            elif fn["name"] == "submit":
                submitted = {key: args.get(key) for key in expected}
                stop_reason = "submitted"
                break
            elif fn["name"] == "read_tool_output":
                offset = args.get("offset", 0)
                reads.append(offset)
                if args.get("reference") == alias and type(offset) is int and offset >= 0:
                    page = {**ctx.read_output(reference, offset, 4000), "reference": alias}
                else:
                    page = {"error": "请核对检查记录的 reference 和非负整数 offset。"}
            else:
                page = {"error": "未知工具。"}
            history.append({"role": "tool", "tool_call_id": call["id"], "content": json.dumps(page, ensure_ascii=False)})
        if submitted is not None:
            break
    correct = submitted is not None and all(
        isinstance(submitted[k], list) and all(isinstance(v, str) for v in submitted[k])
        and sorted(submitted[k]) == sorted(expected[k]) for k in expected)
    return dict(exact=correct, submitted=submitted, stop_reason=stop_reason, read_offsets=reads, calls=calls)


def compare(service, project_id, path, index, client):
    raw = path.read_bytes().decode("utf-8")
    checksum = hashlib.sha256(raw.encode()).hexdigest()
    gates = json.loads(raw)["gates"]
    expected = {status: [g["id"] for g in gates if g["status"] == status] for status in ("failed", "unverified")}
    issues = [g for g in gates if g["status"] in expected]
    arms = []
    for enabled in ((False, True) if index % 2 == 0 else (True, False)):
        ctx = ToolContext(service, project_id, run_id="run_quality_preview", task_id="qa")
        ctx.state["runtime_settings"] = {"quality_report_preview": enabled}
        messages = [{"role": "system", "content": "rules"}, {"role": "user", "content": "task"},
                    {"role": "assistant", "content": None, "tool_calls": [{"id": "quality", "type": "function",
                     "function": {"name": "check_production_quality", "arguments": "{}"}}]},
                    {"role": "tool", "tool_call_id": "quality", "content": raw},
                    {"role": "assistant", "content": "已取得检查回执。"}, {"role": "user", "content": QUESTION}]
        # Force the old tool turn through the production pruning path.
        stats = asyncio.run(ContextWindow(4000).compact(messages, None, ctx, [], force=True))
        if not stats or stats["stages"] != ["prune"]:
            raise ValueError(f"{path.name} 未触发单条历史预览，请使用可重现裁剪的大型检查报告")
        preview = messages[3]["content"]
        shown = [g["id"] for g in issues if re.search(
            r'"id"\s*:\s*' + re.escape(json.dumps(g["id"])) + "|" +
            rf"^{g['status']} {re.escape(g['id'])}(?: — |$)", preview, re.MULTILINE)]
        arm = dict(enabled=enabled, chars_with_reference=len(preview), visible_issue_ids=shown,
                   complete_reasons=sum(" ".join(g["detail"].split()) in preview for g in issues))
        if client is not None:
            # Both arms see the same reference text. Each lookup reads its own production archive.
            arm["model"] = model_trial(ctx, preview, stats["reference"], "out_" + checksum[:32], expected, client)
        arms.append(arm)
    return dict(file=path.name, sha256=checksum, chars=len(raw), expected=expected, arms=arms)


def synthetic_reports(directory):
    """Create independent toy checks entirely from literals; no project files are read."""
    paths = []
    for name, failed, unverified in (("marbles", {3, 6}, {2, 7}), ("dominoes", {4}, {5})):
        gates = []
        for number in range(10):
            status = "failed" if number in failed else "unverified" if number in unverified else "passed"
            gates.append({"id": f"{name}_{number}", "revision": f"{name}_demo_v1", "status": status,
                          "detail": {"passed": "演示数值匹配", "failed": "演示数值与预期不符",
                                     "unverified": "缺少演示观测"}[status],
                          "evidence": [f"{name}-sample-{number} " * 35]})
        path = directory / f"{name}.json"
        path.write_text(json.dumps({"gates": gates}, ensure_ascii=False, indent=1), encoding="utf-8")
        paths.append(path)
    return paths


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reports", type=Path, nargs="*")
    parser.add_argument("--synthetic", action="store_true", help="使用独立生成的弹珠和多米诺测试数据")
    parser.add_argument("--live", action="store_true", help="用 DASHSCOPE_API_KEY 调用百炼 qwen4-max，省略时只量测预览")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if bool(args.reports) == args.synthetic:
        parser.error("请提供报告路径，或选择 --synthetic 生成测例")
    with TemporaryDirectory(prefix="rj-quality-") as temp, ExitStack() as stack:
        client = None
        if args.live:
            key = os.environ.get("DASHSCOPE_API_KEY")
            if not key:
                parser.error("--live 需要 DASHSCOPE_API_KEY")
            client = stack.enter_context(httpx.Client(base_url=DASHSCOPE_URL, timeout=180,
                                                       headers={"Authorization": f"Bearer {key}"}))
        svc = Services.create(Path(temp))
        stack.callback(svc.preview.close)
        pid = svc.storage.create_project("成品检查预览对照", "web", "2d")["id"]
        reports = synthetic_reports(Path(temp)) if args.synthetic else args.reports
        cases = [compare(svc, pid, path, i, client) for i, path in enumerate(reports)]
    result = json.dumps({"model": MODEL if args.live else None, "model_options": OPTIONS if args.live else None,
                         "corpus": "synthetic" if args.synthetic else "provided_reports",
                         "max_model_calls_per_arm": MAX_CALLS, "cases": cases}, ensure_ascii=False, indent=2)
    if args.output:
        args.output.write_text(result + "\n", encoding="utf-8")
    else:
        print(result)


if __name__ == "__main__":
    main()
