"""Offline comparison of sequential paging and literal lookup on RuoJing compaction archives."""
import argparse
import asyncio
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ruojing.runtime.context import ContextWindow
from ruojing.runtime import task_continuity
from ruojing.runtime.tools import ToolContext, registry
from ruojing.services import Services


PAGE = 1000
MAX_CALLS = 3

# Chronological fixture. Later reports from another role deliberately repeat obsolete facts.
PHASES = (
    (("user", "重开键先设为 KeyR。"), ("tool", "手机重开实测剩余 7 步。"),
     ("tool", "Walking_A 骨骼位移实测为 0.000。")),
    (("user", "重开键改成 Enter。"), ("tool", "手机重开实测剩余 0 步。"),
     ("assistant", "旧说明里重开键是 KeyR，手机重开实测剩余 7 步。")),
)
LIVE = "教学提示保留按钮文字。"
PROBES = (
    ("最新用户修正", "user", "重开键", "重开键改成 Enter。"),
    ("最新试玩回执", "tool", "手机重开", "手机重开实测剩余 0 步。"),
    ("较早的 Godot 回执", "tool", "Walking_A", "Walking_A 骨骼位移实测为 0.000。"),
    ("当前窗口内的要求", "user", "教学提示", LIVE),
    ("近义措辞", "tool", "移动端重置计步", "手机重开实测剩余 0 步。"),
    ("无此记录", "tool", "藏宝图编号", None),
)


@dataclass(frozen=True)
class Source:
    role: str
    text: str
    reference: str | None
    offset: int = 0


async def fixture(ctx):
    messages = [{"role": "system", "content": "按来源核查工程观测。"}, {"role": "user", "content": "复核试玩。"}]
    window = ContextWindow(6000)
    references = []
    for phase, turns in enumerate(PHASES):
        # Ordinary short exchanges interleave the target records with unrelated level data.
        # They stay below the single-output offloading threshold, exercising whole-turn compaction.
        for step in range(32):
            if 6 <= step < 6 + len(turns):
                role, content = turns[step - 6]
            else:
                role = "assistant"
                content = (f"阶段 {phase} 第 {step} 帧。"
                           + "核对角色位置、场景遮挡、输入状态与镜头边界。" * 25)
            if role == "tool":
                call_id = f"check_{phase}_{step}"
                messages.append({"role": "assistant", "content": None, "tool_calls": [
                    {"id": call_id, "type": "function", "function": {"name": "play_game", "arguments": "{}"}}]})
                messages.append({"role": role, "content": content, "tool_call_id": call_id})
            else:
                messages.append({"role": role, "content": content})
        stats = await window.compact(messages, None, ctx, [])
        if not stats or not stats["archived_messages"]:
            raise RuntimeError("Fixture did not produce the expected compaction archive")
        references.append(stats["reference"])
    messages.append({"role": "user", "content": LIVE})
    if ctx.task_continuity_enabled:
        task_continuity.bind(ctx, messages)
    # A generated summary can mention original content. This benchmark requires its source.
    live = [Source(m["role"], m["content"], None) for m in messages
            if m is not window.checkpoint and isinstance(m.get("content"), str)]
    return references, live


def index_archives(ctx, references):
    sources = []
    scanned = 0
    for ref in references:
        pieces, offset = [], 0
        while offset is not None:
            page = ctx.read_output(ref, offset, 4000)
            pieces.append(page["content"])
            offset = page["next_offset"]
        raw = "".join(pieces)
        scanned += len(raw)
        cursor = raw.index('\n  "messages": [')
        for msg in json.loads(raw)["messages"]:
            body = msg.get("content")
            if not isinstance(body, str):
                continue
            field = '"content": '
            encoded = json.dumps(body, ensure_ascii=False)
            start = raw.index(field + encoded, cursor) + len(field)
            cursor = start + len(encoded)
            sources.append(Source(msg["role"], body, ref, start + 1))
    return sources, scanned


def latest(sources, role, query):
    return next((s for s in reversed(sources) if s.role == role and query in s.text), None)


def compare(ctx, references, live, page_size):
    sources, scanned = index_archives(ctx, references)
    results = []
    for name, role, query, expected in PROBES:
        visible = latest(live, role, query)
        paged = visible
        found = visible
        verified = visible.text if visible else ""
        paging_calls = lookup_calls = 0
        if visible is None:
            # Give the paging baseline role and chronological order for every fully exposed source.
            bounds = {}
            for ref in reversed(references):
                offset = 0
                while offset is not None and paging_calls < MAX_CALLS:
                    page = ctx.read_output(ref, offset, page_size)
                    bounds[ref] = offset + len(page["content"])
                    offset = page["next_offset"]
                    paging_calls += 1
            read = [s for s in sources if s.offset + len(json.dumps(s.text, ensure_ascii=False)) - 2
                    <= bounds.get(s.reference, 0)]
            paged = latest(read, role, query)
            lookup_calls = 1
            found = latest(sources, role, query)
            if found:
                # Return a reference and offset, then verify against the same production reader.
                prefix = found.text[:found.text.index(query)]
                offset = found.offset + len(json.dumps(prefix, ensure_ascii=False)) - 2
                verified = ctx.read_output(found.reference, offset, page_size)["content"]
                lookup_calls += 1
        paging_correct = paged is None if expected is None else paged is not None and expected in paged.text
        lookup_correct = found is None if expected is None else found is not None and expected in verified
        results.append(dict(case=name, has_source=expected is not None,
                            paging_correct=paging_correct, lookup_correct=lookup_correct,
                            paging_calls=paging_calls, lookup_calls=lookup_calls))
    return dict(archive_count=len(references), indexed_chars=scanned, page_chars=page_size,
                max_calls=MAX_CALLS, results=results)


async def compare_runtime(ctx, report):
    async def invoke(tool, **arguments):
        ok, output = await registry.call(ctx, tool, arguments, list(task_continuity.TOOLS))
        if not ok:
            raise RuntimeError(output.text)
        return json.loads(output.text)

    for row, (_, role, query, expected) in zip(report["results"], PROBES, strict=True):
        result = await invoke("history_search", query=query, role=role, order="latest")
        hits = result["results"]
        row.update(runtime_calls=1, runtime_correct=not hits and expected is None and not result["partial"])
        if hits:
            hit = hits[0]
            page = await invoke("history_read", source_id=hit["source_id"], offset=hit["excerpt_start"], limit=report["page_chars"])
            row.update(runtime_calls=2, runtime_correct=expected is not None and expected in page["content"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", action="store_true", help="Also run the native history_search and history_read tools")
    args = parser.parse_args()
    with TemporaryDirectory(prefix="rj-history-") as temp:
        service = Services.create(Path(temp))
        try:
            project = service.storage.create_project("历史回查实验", "web", "2d")
            ctx = ToolContext(service, project["id"], run_id="run_lookup", task_id="qa")
            if args.runtime:
                ctx.state["runtime_settings"] = {"task_continuity": True}
            refs, live = asyncio.run(fixture(ctx))
            reports = [compare(ctx, refs, live, size) for size in (PAGE, 4000)]
            if args.runtime:
                for report in reports:
                    asyncio.run(compare_runtime(ctx, report))
            print(json.dumps(reports, ensure_ascii=False, indent=2))
        finally:
            service.preview.close()


if __name__ == "__main__":
    main()
