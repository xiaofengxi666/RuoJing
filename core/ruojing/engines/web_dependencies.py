"""Find static resource references in the files that will actually be published."""
import json
import posixpath
import re
from html.parser import HTMLParser
from pathlib import PurePosixPath
from urllib.parse import unquote, urlsplit

from ..preview import ordinary_file
from .web_markers import _template_end


_QUOTED = r"'(?:\\.|[^'\\])*'" r'|"(?:\\.|[^"\\])*"'
_CSS = re.compile(
    r"""url\(\s*(?:"([^"]*)"|'([^']*)'|([^'"()\s]+))\s*\)|@import\s+(?:"([^"]*)"|'([^']*)')"""
    + r"|/\*.*?\*/|" + _QUOTED,
    re.I | re.S,
)
_JS = re.compile(
    r"""(?<![\w$.])(?:import\s*(?:(?P<dynamic>\(\s*)|(?=['"])|[\w$\s,*{}]+\s+from\s*)|"""
    r"""export\s+(?:\*\s*(?:as\s+[\w$]+\s*)?|\{[^{};]*\})\s*from\s*)"""
    r"""(?:"(?P<double>[^"\\\r\n]+)"|'(?P<single>[^'\\\r\n]+)')"""
    r"""|(?<![\w$.])new\s+URL\(\s*(?:"(?P<asset_double>[^"\\\r\n]+)"|'(?P<asset_single>[^'\\\r\n]+)')"""
    r"""\s*,\s*import\.meta\.url\s*\)"""
    + r"|//[^\r\n]*|/\*.*?\*/|(?P<template>\x60)|" + _QUOTED,
    re.S,
)
_DYNAMIC_IMPORT_END = re.compile(r"\s*[,)]")
_SRCSET_CANDIDATE = re.compile(r"\s*((?:data:[^\s]+)|[^,\s]+)(?:\s+[^,]+)?\s*(?:,|$)", re.I)
_SOURCE_TAGS = {"script", "img", "audio", "video", "source", "track", "iframe", "embed", "input"}
_RESOURCE_LINKS = {"stylesheet", "icon", "apple-touch-icon", "manifest", "modulepreload", "preload"}
_MAX_ISSUES = 20


def stylesheet_references(text: str):
    for match in _CSS.finditer(text):
        if value := next((value for value in match.groups() if value), None):
            yield value


def _script_references(text):
    offset = 0
    while match := _JS.search(text, offset):
        offset = match.end()
        if match["template"]:
            offset = _template_end(text, match.start())
        elif specifier := match["double"] or match["single"]:
            if not match["dynamic"] or _DYNAMIC_IMPORT_END.match(text, offset):
                yield specifier, True
        elif path := match["asset_double"] or match["asset_single"]:
            yield path, False


class _Document(HTMLParser):
    def __init__(self):
        super().__init__()
        self.refs = []
        self.modules = []
        self.imports = {}
        self.capture = None
        self.base = None
        self.templates = 0

    def handle_starttag(self, tag, attrs):
        if tag == "template":
            self.templates += 1
        if self.templates:
            return
        attrs = dict(attrs)
        src = attrs.get("src")
        kind = (attrs.get("type") or "").strip().lower()
        if tag == "base" and self.base is None:
            self.base = attrs.get("href")
        if src and tag in _SOURCE_TAGS:
            self.refs.append(src)
        if tag in {"img", "source"} and attrs.get("srcset"):
            self.refs.extend(match[1] for match in _SRCSET_CANDIDATE.finditer(attrs["srcset"]))
        if tag == "link" and _RESOURCE_LINKS.intersection((attrs.get("rel") or "").lower().split()):
            self.refs.append(attrs.get("href"))
        if tag == "video":
            self.refs.append(attrs.get("poster"))
        if tag in {"image", "use"}:
            self.refs.append(attrs.get("href") or attrs.get("xlink:href"))
        if tag == "object":
            self.refs.append(attrs.get("data"))
        if style := attrs.get("style"):
            self.refs.extend(stylesheet_references(style))
        if tag == "style":
            self.capture = "style"
        if tag == "script" and not src:
            self.capture = kind if kind in {"module", "importmap"} else None

    def handle_endtag(self, tag):
        if tag == "template" and self.templates:
            self.templates -= 1
        if tag in {"script", "style"}:
            self.capture = None

    def handle_data(self, text):
        if self.capture == "style":
            self.refs.extend(stylesheet_references(text))
        elif self.capture == "module":
            self.modules.extend(_script_references(text))
        elif self.capture == "importmap":
            try:
                imports = json.loads(text).get("imports", {})
            except (ValueError, AttributeError):
                return
            if isinstance(imports, dict):
                self.imports.update((key, value) for key, value in imports.items() if isinstance(value, str))


def _local_path(value, owner):
    """Resolve a relative browser URL against its declaring file."""
    try:
        url = urlsplit(value.strip())
    except ValueError:
        return None
    if url.scheme or url.netloc or not url.path:
        return None
    path = unquote(url.path)
    return posixpath.normpath(posixpath.join(posixpath.dirname(owner), path))


def _import_path(ref, imports):
    if ref in imports:
        return imports[ref], True
    key = max((key for key in imports if key.endswith("/") and ref.startswith(key)), key=len, default="")
    if key:
        return imports[key] + ref[len(key):], True
    if ref.startswith((".", "/")):
        return ref, False
    return None, False


def publication_dependencies(root, files):
    """Check reachable HTML, CSS and literal module URLs against the published file list."""
    if "index.html" not in files:
        return ["发布包缺少入口 index.html"]
    queue = [("index.html", {}, "index.html")]
    seen = set()
    problems = []
    while queue:
        owner, imports, import_base = queue.pop()
        key = (owner, import_base, tuple(imports.items()))
        if key in seen:
            continue
        seen.add(key)
        suffix = PurePosixPath(owner).suffix.lower()
        if suffix not in {".html", ".htm", ".css", ".js", ".mjs", ".gltf"}:
            continue
        text = ordinary_file(root, owner).read_text("utf-8-sig", errors="replace")
        base, references = owner, []
        if suffix in {".html", ".htm"}:
            document = _Document()
            document.feed(text)
            document.close()
            if document.base:
                target = _local_path(document.base, owner)
                if target is None:
                    # The document may intentionally resolve resources against its hosting service.
                    continue
                base = posixpath.join(target, "index.html") if document.base.endswith("/") else target
            imports, import_base = document.imports, base
            references = [(ref, False) for ref in document.refs if ref] + document.modules
        elif suffix == ".css":
            references = [(ref, False) for ref in stylesheet_references(text)]
        elif suffix == ".gltf":
            try:
                model = json.loads(text)
                references = [(item["uri"], False) for name in ("buffers", "images")
                              for item in model.get(name, []) if isinstance(item.get("uri"), str)]
            except (ValueError, TypeError, AttributeError):
                continue
        else:
            references = _script_references(text)
        for ref, module in references:
            path, mapped = _import_path(ref, imports) if module else (ref, False)
            origin = import_base if mapped else base
            target = _local_path(path, origin) if path else None
            if target is None:
                continue
            if target not in files and (index := posixpath.join(target, "index.html")) in files:
                target = index
            if target in files:
                queue.append((target, imports, import_base))
                continue
            reason = "资源路径指向发布包外，请使用包内相对路径" if target.startswith("/") else "引用的资源缺失或未纳入发布包"
            issue = f"{owner} {reason}：{ref}"
            if issue not in problems:
                problems.append(issue)
            if len(problems) >= _MAX_ISSUES:
                return [*problems, f"最多显示 {_MAX_ISSUES} 项资源问题"]
    return problems
