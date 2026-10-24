"""Detect reserved continuation comments without treating example strings as unfinished code."""
import os
import re
from html.parser import HTMLParser
from pathlib import Path

from ..storage import IGNORED_DIRS


_PART = re.compile(r"\s*(PART-[0-9]+)\s*")
_BLOCK_PART = re.compile(r"/\*[ \t]*(PART-[0-9]+)[ \t]*\*/")
# Skip quoted strings (including multiline template text) and ordinary comments.
# Only standalone block markers are reserved, so slash sequences inside regex
# literals or unquoted CSS URLs cannot themselves be mistaken for a marker line.
_CODE_TOKENS = re.compile(r"""'(?:\\.|[^'\\])*'|"(?:\\.|[^"\\])*"|`|//[^\r\n]*|/\*.*?\*/""", re.S)
_REGEX_TOKEN = re.compile(r"/(?:\\[^\r\n]|\[(?:\\[^\r\n]|[^\]\\\r\n])*\]|[^/\\\[\r\n])+/[a-z]*")


def _template_end(text: str, start: int) -> int:
    # Treat a whole template as an example, including nested templates in ${...}.
    # Zero means template text; positive values track interpolation brace depth.
    stack, i = [0], start + 1
    while stack and i < len(text):
        if stack[-1] == 0:
            if text[i] == "\\":
                i += 2
                continue
            if text[i] == "`":
                stack.pop()
            elif text.startswith("${", i):
                stack[-1] = 1
                i += 2
                continue
        else:
            if token := _CODE_TOKENS.match(text, i):
                if token.group() == "`":
                    stack.append(0)
                i = token.end()
                continue
            if text[i] == "/":
                prefix = text[max(0, i - 40):i].rstrip()
                if prefix and (prefix[-1] in "=(:,[!?&|;>{" or re.search(r"\b(?:return|throw|yield)\Z", prefix)):
                    if token := _REGEX_TOKEN.match(text, i):
                        i = token.end()
                        continue
            if text[i] == "{":
                stack[-1] += 1
            elif text[i] == "}":
                stack[-1] -= 1
        i += 1
    return i


def _code_markers(text: str):
    skip_to = 0
    for token in _CODE_TOKENS.finditer(text):
        if token.start() < skip_to:
            continue
        if token.group() == "`":
            skip_to = _template_end(text, token.start())
            continue
        marker = _BLOCK_PART.fullmatch(token.group())
        if not marker:
            continue
        start = text.rfind("\n", 0, token.start()) + 1
        end = text.find("\n", token.end())
        end = len(text) if end < 0 else end
        if not text[start:token.start()].strip() and not text[token.end():end].strip():
            yield text.count("\n", 0, token.start()) + 1, marker[1]


class _MarkerDocument(HTMLParser):
    def __init__(self):
        super().__init__()
        self.markers = []
        self.raw_tag = None
        self.scan_raw = False

    def handle_comment(self, data):
        if self.raw_tag in {"textarea", "title"}:
            return
        if marker := _PART.fullmatch(data):
            self.markers.append((self.getpos()[0] + data.count("\n", 0, marker.start(1)), marker[1]))

    def handle_starttag(self, tag, attrs):
        if self.raw_tag in {"textarea", "title"}:
            return
        if tag in {"textarea", "title"}:
            self.raw_tag, self.scan_raw = tag, False
            return
        if tag not in {"script", "style"}:
            return
        attrs = dict(attrs)
        kind = (attrs.get("type") or "").strip().lower()
        self.raw_tag = tag
        self.scan_raw = (kind in {"", "text/css"} if tag == "style" else
                         not attrs.get("src") and kind in {"", "module", "text/javascript", "application/javascript"})

    def handle_data(self, data):
        if self.raw_tag and self.scan_raw:
            self.markers.extend((self.getpos()[0] + line - 1, marker) for line, marker in _code_markers(data))

    def handle_endtag(self, tag):
        if tag == self.raw_tag:
            self.raw_tag = None
            self.scan_raw = False


def _source_texts(game_dir: Path):
    for directory, dirs, files in os.walk(game_dir, followlinks=False):
        folder = Path(directory)
        dirs[:] = sorted(name for name in dirs if name not in IGNORED_DIRS and name != "vendor"
                         and not (folder / name).is_symlink()
                         and not getattr(folder / name, "is_junction", lambda: False)())
        for name in sorted(files):
            path = folder / name
            if path.suffix.lower() not in {".html", ".htm", ".js", ".mjs", ".cjs", ".css"} or path.is_symlink():
                continue
            yield path, path.read_text("utf-8-sig", errors="replace")


def unfinished_parts(game_dir: Path) -> list[str]:
    """Check authored Web sources; dependency/build folders and linked files are excluded."""
    problems = []
    for path, text in _source_texts(game_dir):
        if "PART-" not in text:
            continue
        if path.suffix.lower() in {".html", ".htm"}:
            document = _MarkerDocument()
            document.feed(text)
            document.close()
            markers = document.markers
        else:
            markers = _code_markers(text)
        for line, marker in markers:
            problems.append(f"{path.relative_to(game_dir).as_posix()}:{line} 未完成续写标记 {marker}；"
                            "请补齐对应实现并移除标记后重新校验")
            if len(problems) == 30:
                return [*problems, "续写标记检查最多显示 30 处，请修复后重新检查。"]
    return problems


_WARNING_TOKENS = re.compile(_CODE_TOKENS.pattern + r"|/", re.S)
_RESIDUAL = re.compile(r"\bconsole\s*(?:\.|\?\.)\s*log\s*\(|\b__dbg\b|\bdebugger\b(?=\s*(?:;|\}|$))")


def _code_warnings(text: str, javascript=True):
    """Advisory lexical scan, not a JS parser; template examples are excluded."""
    masked = list(text)
    offset = 0
    while token := _WARNING_TOKENS.search(text, offset):
        start, end = token.span()
        value = token.group()
        if value == "`":
            end = _template_end(text, start)
        elif value == "/":
            prefix = text[max(0, start - 40):start].rstrip()
            if javascript and (not prefix or prefix[-1] in "=(:,[!?&|;>{" or re.search(r"\b(?:return|throw|yield)\Z", prefix)):
                if regex := _REGEX_TOKEN.match(text, start):
                    end = regex.end()
        elif value.startswith(("//", "/*")):
            for todo in re.finditer(r"\bTODO\b", value):
                yield text.count("\n", 0, start + todo.start()) + 1, "TODO 注释"
        masked[start:end] = ["\n" if ch == "\n" else " " for ch in text[start:end]]
        offset = end
    if javascript:
        for token in _RESIDUAL.finditer("".join(masked)):
            label = "console.log" if token.group().startswith("console") else token.group()
            yield text.count("\n", 0, token.start()) + 1, label


class _ResidualDocument(_MarkerDocument):
    def handle_comment(self, data):
        if self.raw_tag not in {"textarea", "title"}:
            for todo in re.finditer(r"\bTODO\b", data):
                self.markers.append((self.getpos()[0] + data.count("\n", 0, todo.start()), "TODO 注释"))

    def handle_data(self, data):
        if self.raw_tag and self.scan_raw:
            self.markers.extend((self.getpos()[0] + line - 1, label)
                                for line, label in _code_warnings(data, self.raw_tag == "script"))


def residual_warnings(game_dir: Path) -> list[str]:
    warnings = []
    for path, text in _source_texts(game_dir):
        if path.suffix.lower() in {".html", ".htm"}:
            document = _ResidualDocument()
            document.feed(text)
            document.close()
            findings = document.markers
        else:
            findings = _code_warnings(text, path.suffix.lower() != ".css")
        for line, label in sorted(set(findings)):
            warnings.append(f"提示：{path.relative_to(game_dir).as_posix()}:{line} 含 {label}，请确认是否保留（不影响通过判定）")
            if len(warnings) == 30:
                return [*warnings, "残留提示最多显示 30 处。"]
    return warnings
