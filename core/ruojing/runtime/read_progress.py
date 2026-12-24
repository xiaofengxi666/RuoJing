"""Track the pages a Web maker actually saw, separately from editable file revisions."""
import hashlib
import json
import re

from .opening_progress import READS
from .quality_preview import archived_reference


MAX_FILES = 24
MAX_RANGES = 8
MAX_LOOKUPS = 48
PAUSED = frozenset({"read_project", "search_files", "list_files", "read_tool_output"})
WRITES = frozenset({"write_file", "edit_file", "patch_files", "delete_file"})
EXPORT = re.compile(r"^\s*export\s+(?:default\s+)?(?:async\s+)?(function|class|const|let|var)\s+([\w$]{1,48})\b")
PARAMETERS = re.compile(r"\s*\(([^()\n]{1,64})\)")
IDENTIFIER = re.compile(r"[a-zA-Z_$][\w$]*")
NUMBERED = re.compile(r"^ *(\d{1,9})\| (.*)$")


def _export_label(line):
    """Keep a short public signature only when the entire parameter list is plain identifiers."""
    match = EXPORT.match(line)
    if not match:
        return None
    kind, name = match.groups()
    if kind == "function" and (params := PARAMETERS.match(line, match.end())):
        names = [part.strip() for part in params[1].split(",")]
        if all(IDENTIFIER.fullmatch(param) for param in names):
            return f"{name}({', '.join(names)})"
    return name


def _page(memory, args, text, revision):
    """A different limit/offset can still describe an already covered range."""
    path = args.get("path")
    if (args.get("source", "game") != "game" or not isinstance(path, str) or not path or len(path) > 256
            or not revision or archived_reference(text)):
        return None
    start = int(args.get("offset", 0)) + 1
    end, exports = start - 1, []
    for line in text.split("\n"):
        match = NUMBERED.match(line)
        if not match or int(match[1]) != end + 1:
            break
        end += 1
        if len(exports) < 8 and (symbol := _export_label(match[2])):
            exports.append(symbol)
    if end < start:
        return None
    files = memory.setdefault("files", {})
    row = files.pop(path, None)
    if not row or row["revision"] != revision:
        row = {"revision": revision, "ranges": [], "exports": []}
    covered = any(a <= start and end <= b for a, b in row["ranges"])
    merged = []
    for a, b in sorted([*row["ranges"], [start, end]]):
        if merged and a <= merged[-1][1] + 1:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    row["ranges"] = merged[-MAX_RANGES:]
    row["exports"] = list(dict.fromkeys(row["exports"] + exports))[:8]
    files[path] = row
    if len(files) > MAX_FILES:
        del files[next(iter(files))]
    return [path, revision, start, end], covered


def observe(state, call, output, *, count=True):
    """Record successful reads in model order, including batches split across checkpoints."""
    if call.name == "read_file" or call.name in WRITES:
        try:
            args = json.loads(call.arguments)
        except (ValueError, TypeError):
            return
        if not isinstance(args, dict):
            return
    if call.name not in READS:
        if call.name in WRITES:
            files = state.get("read_progress", {}).get("files", {})
            for item in args.get("files", []) if call.name == "patch_files" else [args]:
                files.pop(item.get("path"), None)
        return
    memory = state.setdefault("read_progress", {})
    text = output.model_text if output.model_text is not None else output.text
    page = None
    if call.name == "read_file":
        result = _page(memory, args, text, output.observation_digest)
        if not result:
            return
        page, repeated = result
        if count and repeated:
            memory["file_repeats"] = memory.get("file_repeats", 0) + 1
    else:
        signature = hashlib.sha256((call.name + "\0" + call.arguments + "\0" + text).encode()).hexdigest()
        seen = memory.setdefault("lookups", [])
        repeated = signature in seen
        if not repeated:
            seen.append(signature)
            del seen[:-MAX_LOOKUPS]
    if count and repeated:
        memory["repeats"] = memory.get("repeats", 0) + 1
    return page


def fold_visible(messages):
    """Shorten later reads only if the complete numbered lines still occur in the outgoing prefix."""
    seen, result, saved = {}, list(messages), 0
    for i, message in enumerate(messages):
        page = message.get("_read_page")
        if not page:
            continue
        path, version, start, end = page
        text = message["content"]
        if archived_reference(text):
            continue
        count = end - start + 1
        parts = text.split("\n", count)
        lines = parts[:count]
        if len(lines) != count or not lines[0].startswith(f"{start:>5}| "):
            continue
        visible = seen.setdefault((path, version), set())
        if len(text) > 400 and visible.issuperset(lines):
            note = f"同版本第 {start}–{end} 行已在上文完整显示，内容未变。"
            if len(parts) > count:
                note += "\n" + parts[-1]
            if len(note) < len(text):
                result[i] = {**message, "content": note}
                saved += len(text) - len(note)
        else:
            visible.update(lines)
    return result, saved


def finish_batch(state, calls, diagnostics):
    memory = state.get("read_progress")
    if not memory:
        return
    repeats = memory.pop("repeats", 0)
    repeated_pages = memory.pop("file_repeats", 0)
    if (not calls or state["failures"] or state["successes"] != len(calls)
            or not all(c.name in READS for c in calls)):
        memory.pop("streak", None)
        return
    # New search queries mixed with old pages do not hide repeated file sweeps.
    # A single newly covered source page or a new archived result breaks the streak.
    sweep = (repeated_pages and repeated_pages == sum(c.name == "read_file" for c in calls)
             and all(c.name in {"read_file", "search_files", "read_project", "list_files"} for c in calls))
    streak = memory["streak"] = memory.get("streak", 0) + 1 if sweep or repeats == len(calls) else 0
    if repeats:
        stats = diagnostics.setdefault("read_progress", {"repeated_calls": 0, "longest_streak": 0})
        stats["repeated_calls"] += repeats
        stats["longest_streak"] = max(streak, stats["longest_streak"])


def index(state):
    files = state.get("read_progress", {}).get("files", {})
    lines = []
    for path, row in reversed(files.items()):
        ranges = ",".join(f"{a}-{b}" for a, b in row["ranges"])
        line = f'{json.dumps(path, ensure_ascii=False)} @{row["revision"][:10]} L{ranges}'
        if row["exports"]:
            line += " " + ", ".join(row["exports"])
        lines.append(line)
    return "\n".join(lines)


def focus(agent, tools):
    state = agent.execution
    streak = state.get("read_progress", {}).get("streak", 0)
    if (streak < 3 or agent.ctx.budget_phase not in (None, "build") or state.get("opening_watch")
            or not any(t["function"]["name"] in {"write_file", "edit_file", "patch_files"} for t in tools)):
        return tools
    if streak == 3 or streak % 5 == 0:
        state["read_reminder_step"] = state["step"]
    if streak % 5 == 0:
        state["read_focus_step"] = state["step"]
        return [t for t in tools if t["function"]["name"] not in PAUSED]
    return tools


def reminder(state):
    if not state.get("step") or state.get("read_reminder_step") != state["step"]:
        return ""
    streak = state["read_progress"]["streak"]
    note = (f"连续 {streak} 轮重复查阅，未读到新源码。优先完成下一处修改，已有可玩入口时直接试玩。"
            "若需确认待改文件版本，只按行读取必要原文。")
    if state.get("read_focus_step") == state["step"]:
        note += "本轮暂停工程概览、列目录、全文搜索和归档翻页，下一轮恢复。"
    if files := index(state):
        note += "\n已读文件（历史版本，仅供定位）。先查下列接口，只补读缺失细节。\n" + files[:1000]
    return note
