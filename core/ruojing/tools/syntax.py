"""写入工程文件后的轻量语法预检：结果附在工具返回里提前提醒模型，不阻断保存。

- JSON：tsconfig/jsconfig、.vscode 下的配置和 .jsonc 按 JSONC 处理（允许注释与尾逗号）。
- Python：AST 解析。
- JavaScript：找到 node 时用 `node --check`（与网页引擎校验一致，.js/.mjs 按 ES 模块）；找不到则跳过。
- GDScript：缩进字符前后一致（Godot 混用制表符与空格会报错）+ 括号配对。
- C#：括号配对。
括号检查跳过字符串和注释，只报告第一处问题；完整校验仍以引擎的 validate 为准。
"""
import ast
import json
import re
from pathlib import PurePosixPath

from ..config import find_executable
from ..engines.base import run_process

SCAN_LIMIT = 1_000_000  # 逐字符扫描的上限，过大的生成文件不做预检
_JSONC_NAME = re.compile(r"^(?:tsconfig|jsconfig)(?:\.[\w-]+)*\.json$", re.I)
_PAIRS = {")": "(", "]": "[", "}": "{"}


def _strip_jsonc(text: str) -> str:
    """去掉注释（保留换行，行号不变）和尾逗号；字符串内容可能被改动，但只用于判断能否解析。"""
    out, i, n = [], 0, len(text)
    while i < n:
        if text[i] == '"':
            j = i + 1
            while j < n and text[j] not in '"\n':
                j += 2 if text[j] == "\\" else 1
            out.append(text[i:j + 1])
            i = j + 1
        elif text.startswith("//", i):
            j = text.find("\n", i)
            i = n if j < 0 else j
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2)
            j = n if j < 0 else j + 2
            out.append(re.sub(r"[^\n]", " ", text[i:j]))
            i = j
        else:
            out.append(text[i])
            i += 1
    return re.sub(r",(\s*[}\]])", r"\1", "".join(out))


def _json_hint(path: PurePosixPath, text: str) -> str:
    jsonc = path.suffix.lower() == ".jsonc" or _JSONC_NAME.match(path.name) or ".vscode" in path.parts
    try:
        json.loads(_strip_jsonc(text) if jsonc else text)
    except json.JSONDecodeError as error:
        return f"JSON 第 {error.lineno} 行第 {error.colno} 列解析失败：{error.msg}"
    return ""


def _python_hint(path: PurePosixPath, text: str) -> str:
    try:
        ast.parse(text, filename=str(path))
    except SyntaxError as error:
        return f"Python 第 {error.lineno or '?'} 行语法错误：{error.msg}"
    return ""


def _scan(text: str, *, comment: str, block: tuple[str, str] | None, triple: tuple[str, ...],
          verbatim: bool = False, indent: bool = False) -> str:
    """括号配对（跳过字符串与注释）；indent=True 时同时检查 GDScript 缩进字符是否前后一致。"""
    stack: list[tuple[str, int]] = []
    indent_char = ""
    i, n, line = 0, len(text), 1
    line_start = True
    while i < n:
        if line_start:
            line_start = False
            if indent and not stack:
                ws = re.match(r"[ \t]*", text[i:i + 400]).group(0)
                rest = text[i + len(ws):i + len(ws) + 1]
                if ws and rest not in {"", "\n", "\r", comment[0]}:
                    if " " in ws and "\t" in ws:
                        return f"第 {line} 行缩进混用了制表符和空格"
                    if not indent_char:
                        indent_char = ws[0]
                    elif ws[0] != indent_char:
                        used, before = ("制表符", "空格") if ws[0] == "\t" else ("空格", "制表符")
                        return f"第 {line} 行用{used}缩进，而文件前面用的是{before}"
        char = text[i]
        if char == "\n":
            line += 1
            # 反斜杠续行的下一行缩进不受限制
            line_start = not (i > 0 and text[i - 1] == "\\" or i > 1 and text[i - 2:i] == "\\\r")
            i += 1
            continue
        if text.startswith(comment, i):
            end = text.find("\n", i)
            i = n if end < 0 else end
            continue
        if block and text.startswith(block[0], i):
            end = text.find(block[1], i + len(block[0]))
            if end < 0:
                return f"第 {line} 行的块注释没有结束"
            line += text.count("\n", i, end)
            i = end + len(block[1])
            continue
        quote = next((q for q in triple if text.startswith(q, i)), None)
        if quote:
            end = text.find(quote, i + len(quote))
            if end < 0:
                return f"第 {line} 行的多行字符串没有结束"
            line += text.count("\n", i, end)
            i = end + len(quote)
            continue
        prefix = re.match(r'\$?@\$?"', text[i:i + 3]) if verbatim and char in "$@" else None
        if prefix:
            # C# 逐字字符串：可以跨行，"" 表示一个引号
            j = i + len(prefix.group(0))
            while j < n and not (text[j] == '"' and text[j + 1:j + 2] != '"'):
                j += 2 if text[j] == '"' else 1
            if j >= n:
                return f"第 {line} 行的字符串没有闭合"
            line += text.count("\n", i, j)
            i = j + 1
            continue
        if char in "\"'":
            j = i + 1
            while j < n and text[j] != char:
                if text[j] == "\n":
                    return f"第 {line} 行的字符串没有闭合"
                j += 2 if text[j] == "\\" else 1
            if j >= n:
                return f"第 {line} 行的字符串没有闭合"
            line += text.count("\n", i, j)
            i = j + 1
            continue
        if char in "([{":
            stack.append((char, line))
        elif char in _PAIRS:
            if not stack:
                return f"第 {line} 行多了一个「{char}」"
            opener, opened = stack.pop()
            if opener != _PAIRS[char]:
                return f"第 {line} 行的「{char}」与第 {opened} 行的「{opener}」不匹配"
        i += 1
    if stack:
        opener, opened = stack[-1]
        return f"第 {opened} 行的「{opener}」没有闭合"
    return ""


async def _javascript_hint(services, path: PurePosixPath, data: bytes) -> str:
    node = find_executable(services.settings.get("engines.node_path", ""), "NODE", ["node"])
    if not node:
        return ""
    module = path.suffix.lower() != ".cjs"
    code, log = await run_process([node, f"--input-type={'module' if module else 'commonjs'}", "--check"],
                                  timeout=15, input=data)
    if code == 0 or code == -1:  # -1：超时，不当作语法错误
        return ""
    where = re.search(r"\[stdin\]:(\d+)", log)
    error = next((ln.strip() for ln in log.splitlines() if re.match(r"\s*\w*Error\b", ln)), "")
    return f"JavaScript{f' 第 {where.group(1)} 行' if where else ''}语法错误：{error or log.strip()[:200]}"


async def syntax_hint(services, path: str, data: bytes) -> str:
    """返回「（语法提醒：…）」或空字符串；任何检查器自身的异常都不影响写入结果。"""
    target = PurePosixPath(path.replace("\\", "/"))
    suffix = target.suffix.lower()
    try:
        text = data.decode("utf-8").lstrip("\ufeff")
    except UnicodeDecodeError:
        return ""
    try:
        if suffix in {".json", ".jsonc"}:
            problem = _json_hint(target, text)
        elif suffix == ".py":
            problem = _python_hint(target, text)
        elif suffix in {".js", ".mjs", ".cjs"}:
            problem = await _javascript_hint(services, target, data)
        elif suffix == ".gd" and len(text) <= SCAN_LIMIT:
            problem = _scan(text, comment="#", block=None, triple=('"""', "'''"), indent=True)
            problem = problem and f"GDScript {problem}"
        elif suffix == ".cs" and len(text) <= SCAN_LIMIT:
            problem = _scan(text, comment="//", block=("/*", "*/"), triple=('"""',), verbatim=True)
            problem = problem and f"C# {problem}"
        else:
            problem = ""
    except OSError:
        return ""
    return f"（语法提醒：{problem}）" if problem else ""
