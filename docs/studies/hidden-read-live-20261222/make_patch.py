"""Apply only the hidden-read fix to a copy of the round-seven frozen modules."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
FROZEN = ROOT / ".validation/f22b/after/core/ruojing"
CURRENT = ROOT / "core/ruojing"
FILES = ("runtime/agent.py", "runtime/draft_context.py", "runtime/starter_context.py", "tools/builtin.py")


def sub(texts, path, old, new):
    assert texts[path].count(old) == 1, (path, old[:80])
    texts[path] = texts[path].replace(old, new)


def grab(text, name):
    start = text.index(f"def {name}(")
    end = text.index("\ndef ", start + 1)
    return text[start:end].rstrip("\n") + "\n\n\n"


def patched():
    texts = {f: (FROZEN / f).read_text("utf8") for f in FILES}
    sub(texts, "tools/builtin.py", "def numbered_page(chunk, offset, total):",
        'PAGE_CONTINUATION = "，用 offset 继续读取；需要多段时在同一步一起发出"\n\n\n'
        "def numbered_page(chunk, offset, total):")
    sub(texts, "tools/builtin.py", 'f"\\n…（还有 {more} 行，用 offset 继续读取；需要多段时在同一步一起发出）"',
        'f"\\n…（还有 {more} 行{PAGE_CONTINUATION}）"')
    guide = "已核对 src/main.js 初始移动示例，可直接用 write_file 替换。需要原文时用 read_file。"
    sub(texts, "runtime/starter_context.py", f'        "src/main.js": "{guide}",', '        "src/main.js": STARTER_SCRIPT_GUIDE,')
    current = (CURRENT / "runtime/starter_context.py").read_text("utf8")
    line = next(s for s in current.splitlines() if s.startswith("STARTER_SCRIPT_GUIDE ="))
    after = current[current.index(line) + len(line):].lstrip("\n").splitlines()[0]
    sub(texts, "runtime/starter_context.py", after + "\n", line + "\n\n\n" + after + "\n")
    current = (CURRENT / "runtime/draft_context.py").read_text("utf8")
    sub(texts, "runtime/draft_context.py", "def _current_page(ctx, args, raw, body):",
        grab(current, "_play_page") + grab(current, "_focus_starter") + "def _current_page(ctx, args, raw, body):")
    sub(texts, "runtime/draft_context.py",
        '        tools = [tool for tool in tools if tool["function"]["name"] in allowed]\n    can_read',
        '        tools = [tool for tool in tools if tool["function"]["name"] in allowed]\n'
        "        _focus_starter(output)\n    can_read")
    sub(texts, "runtime/draft_context.py", """            output[index] = dict(msg, content=note + msg["content"][len(raw):])
        elif path in sources and writes[path] < index < latest:
            page = _short_page(raw, args, sources[path], can_read=can_read)
            if page != raw:
                output[index] = dict(msg, content=page + msg["content"][len(raw):])""",
        """            output[index] = dict(msg, content=note + msg["content"][len(raw):])
            continue
        page = raw
        if path in sources and writes[path] < index < latest:
            page = _short_page(raw, args, sources[path], can_read=can_read)
        if focused:
            page = _play_page(page)
        if page != raw:
            output[index] = dict(msg, content=page + msg["content"][len(raw):])""")
    sub(texts, "runtime/agent.py", '                hint = f"已读过当前入口或主脚本。本轮优先用 play_game 实测 {devices}。"',
        '                shown = "、".join(t["function"]["name"] for t in tools)\n'
        '                hint = (f"本次仅可调用 {shown}。文件读取和归档翻页已暂停。"\n'
        '                        f"按题面和已有操作线索，本轮优先用 play_game 实测 {devices}。")')
    sub(texts, "runtime/agent.py", '                    hint += "同批补齐缺少的工程检查。"\n            notice',
        '                    hint += "同批补齐缺少的工程检查。"\n'
        '                hint += "线索不足时用文字说明缺项。"\n            notice')
    for f, text in texts.items():
        compile(text, f, "exec")
    return texts


if __name__ == "__main__":
    out = Path(sys.argv[1])
    for f, text in patched().items():
        (out / f).parent.mkdir(parents=True, exist_ok=True)
        (out / f).write_text(text, "utf8", newline="")
    print("ok")
