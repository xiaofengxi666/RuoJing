"""Compile a local web game to one HTML artifact without model-generated copies."""
import base64
import html
import json
import os
import posixpath
import re
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit

from ..preview import game_content_type
from .base import run_process


MAX_BUNDLE_BYTES = 40_000_000
MAX_BUNDLE_FILES = 1000
BUNDLE_SUFFIXES = {".html", ".htm", ".js", ".mjs", ".css", ".json", ".png", ".jpg", ".jpeg", ".gif",
                   ".webp", ".avif", ".svg", ".ico", ".woff", ".woff2", ".ttf", ".otf", ".mp3", ".ogg",
                   ".wav", ".mp4", ".webm", ".glb", ".gltf", ".bin", ".wasm"}
LICENSE_NAMES = {"license", "license.txt", "license.md", "copying", "notice"}


def esbuild_module(node: str) -> Path | None:
    """Desktop carries the same esbuild dependency used by the source build."""
    candidates = [Path(node).resolve().parent / "node_modules/esbuild/lib/main.js",
                  Path(__file__).resolve().parents[3] / "node/node_modules/esbuild/lib/main.js",
                  Path(__file__).resolve().parents[3] / "web/node_modules/esbuild/lib/main.js"]
    return next((path for path in candidates if path.is_file()
                 and (path.parents[2] / "@babel/parser/lib/index.js").is_file()), None)


def bundled_node() -> str | None:
    candidate = Path(__file__).resolve().parents[3] / "node" / ("node.exe" if os.name == "nt" else "node")
    return str(candidate) if candidate.is_file() else None


def local_reference(value: str, source: str) -> str:
    url = urlsplit(value)
    if url.scheme or url.netloc or url.query or url.fragment:
        raise ValueError(f"单文件打包需要不带查询参数的本地资源路径：{value[:160]}")
    path = unquote(url.path).replace("\\", "/")
    return posixpath.normpath(path.lstrip("/") if path.startswith("/") else posixpath.join(posixpath.dirname(source), path))


def data_url(content: bytes, path: str) -> str:
    mime = game_content_type(Path(path)).split(";", 1)[0]
    return f"data:{mime};base64," + base64.b64encode(content).decode("ascii")


class BundleDocument(HTMLParser):
    def __init__(self, entry: str, snapshot: dict[str, bytes]):
        super().__init__(convert_charrefs=False)
        self.entry = entry
        self.files = dict(snapshot)
        self.parts = []
        self.entries = []
        self.imports = {}
        self.used = {entry}
        self.capture = None
        self.template_depth = 0
        self.serial = 0

    def virtual(self, suffix: str, content: str) -> str:
        while True:
            self.serial += 1
            path = posixpath.join(posixpath.dirname(self.entry), f"__ruojing_inline_{self.serial}{suffix}")
            if path not in self.files:
                self.files[path] = content.encode("utf-8")
                self.entries.append(path)
                return path

    def resource(self, value: str, source: str | None = None) -> str:
        if value.startswith(("data:", "#")):
            return value
        path = local_reference(value, source or self.entry)
        if path not in self.files:
            raise ValueError(f"打包资源不存在：{path}")
        self.used.add(path)
        return data_url(self.files[path], path)

    def inline_style(self, value: str) -> str:
        return re.sub(r"url\(\s*(['\"]?)(.*?)\1\s*\)",
                      lambda match: 'url("' + self.resource(match[2]) + '")', value, flags=re.I)

    @staticmethod
    def tag(name: str, attrs: list, close=False) -> str:
        attributes = "".join(" " + key + (f'="{html.escape(value, quote=True)}"' if value is not None else "")
                             for key, value in attrs)
        return f"<{name}{attributes}{' /' if close else ''}>"

    def handle_starttag(self, tag, attrs, *, close=False):
        values = dict(attrs)
        if tag == "template":
            self.template_depth += 1
        if self.template_depth:
            self.parts.append(self.get_starttag_text())
            return
        if tag == "base":
            raise ValueError("单文件打包暂不支持 base 标签；请使用工程内的相对资源路径。")
        if tag == "script" or tag == "style":
            self.capture = (tag, attrs, [])
            return
        if tag == "link" and "stylesheet" in (values.get("rel") or "").split():
            path = local_reference(values.get("href", ""), self.entry)
            if path not in self.files:
                raise ValueError(f"样式文件不存在：{path}")
            media = values.get("media") or ""
            self.virtual(".css", f"@import {json.dumps('/' + path)} {media};")
            return
        if tag == "link" and "modulepreload" in (values.get("rel") or "").split():
            return  # The compiled module has no separate script files to preload.
        resources = {"img": {"src"}, "audio": {"src"}, "video": {"src", "poster"},
                     "source": {"src"}, "track": {"src"}, "input": {"src"}}
        if tag == "link" and "icon" in (values.get("rel") or "").split():
            resources["link"] = {"href"}
        updated = []
        for key, value in attrs:
            if key == "srcset" and value:
                raise ValueError("单文件打包暂不支持 srcset；请使用单一 src 资源。")
            if value and key in resources.get(tag, set()):
                value = self.resource(value)
            elif key == "style" and value:
                value = self.inline_style(value)
            updated.append((key, value))
        self.parts.append(self.tag(tag, updated, close=close))

    def handle_startendtag(self, tag, attrs):
        # In inline SVG the closing slash determines the tree. Dropping it
        # can nest every subsequent layer inside a non-rendering path or use.
        self.handle_starttag(tag, attrs, close=True)
        if tag in {"script", "style"}:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        if self.template_depth:
            self.parts.append(f"</{tag}>")
            if tag == "template":
                self.template_depth -= 1
            return
        if self.capture and self.capture[0] == tag:
            _, attrs, body = self.capture
            self.capture = None
            values, text = dict(attrs), "".join(body)
            if tag == "style":
                if values.get("media"):
                    text = f"@media {values['media']} {{\n{text}\n}}"
                self.virtual(".css", text)
            elif values.get("type", "").lower() == "importmap":
                mapping = json.loads(text)
                if mapping.get("scopes"):
                    raise ValueError("单文件打包暂不支持带 scopes 的 importmap。")
                for key, value in mapping.get("imports", {}).items():
                    mapped = local_reference(value, self.entry)
                    self.imports[key] = mapped.rstrip("/") + ("/" if value.endswith("/") else "")
            elif values.get("type", "").lower() == "module":
                if "async" in values:
                    raise ValueError("单文件打包暂不支持 async 模块入口；请使用默认的延迟执行模块。")
                if values.get("src"):
                    path = local_reference(values["src"], self.entry)
                    if path not in self.files:
                        raise ValueError(f"模块入口不存在：{path}")
                    self.entries.append(path)
                else:
                    self.virtual(".js", text)
            else:
                if values.get("src"):
                    if "async" in values or "defer" in values:
                        raise ValueError("单文件打包暂不支持 async/defer 传统脚本；请使用模块入口或同步传统脚本。")
                    path = local_reference(values["src"], self.entry)
                    if path not in self.files:
                        raise ValueError(f"脚本文件不存在：{path}")
                    self.used.add(path)
                    text = re.sub(r"</script", lambda _: "<\\/script", self.files[path].decode("utf-8-sig"), flags=re.I)
                    attrs = [(key, value) for key, value in attrs if key not in {"src", "integrity"}]
                self.parts.append(self.tag(tag, attrs) + text + f"</{tag}>")
            return
        self.parts.append(f"</{tag}>")

    def handle_data(self, data):
        (self.capture[2] if self.capture else self.parts).append(data)

    def handle_entityref(self, name):
        self.handle_data(f"&{name};")

    def handle_charref(self, name):
        self.handle_data(f"&#{name};")

    def handle_comment(self, data):
        self.handle_data(f"<!--{data}-->")

    def handle_decl(self, decl):
        self.parts.append(f"<!{decl}>")


async def bundle_html(entry: str, snapshot: dict[str, bytes], node: str, compiler: Path) -> tuple[str, dict]:
    document = BundleDocument(entry, snapshot)
    document.feed(snapshot[entry].decode("utf-8-sig"))
    document.close()
    if document.capture:
        raise ValueError("HTML 中存在未闭合的 script/style 标签。")
    result = {"code": "", "css": "", "inputs": [], "warnings": []}
    if document.entries:
        payload = dict(entries=document.entries, document=entry, imports=document.imports, maxBytes=MAX_BUNDLE_BYTES,
                       files={path: base64.b64encode(content).decode("ascii") for path, content in document.files.items()})
        status, output = await run_process([node, str(Path(__file__).with_name("scripts") / "web_bundle.cjs"), str(compiler)],
                                          timeout=60, input=json.dumps(payload).encode("utf-8"))
        try:
            result = json.loads(output)
        except ValueError:
            raise ValueError("本地打包器未正常返回：" + output[-1000:]) from None
        if status or result.get("error"):
            raise ValueError("单文件打包未完成：" + result.get("error", output[-1000:]))
    used = document.used | {path for path in result["inputs"] if path in snapshot}
    text = "".join(document.parts)
    if result["css"]:
        css = re.sub(r"</style", lambda _: "<\\/style", result["css"], flags=re.I)
        style = "<style>\n" + css + "\n</style>"
        text = re.sub(r"</head\s*>", lambda _: style + "</head>", text, count=1, flags=re.I) if re.search(r"</head\s*>", text, re.I) else style + text
    script = ""
    if result["code"]:
        code = re.sub(r"</script", lambda _: "<\\/script", result["code"], flags=re.I)
        script = '<script type="module">\n' + code + "\n</script>"
    licenses = [(path, content.decode("utf-8", errors="replace")) for path, content in snapshot.items()
                if posixpath.basename(path).lower() in LICENSE_NAMES]
    if licenses:
        used.update(path for path, _ in licenses)
        script += '<template id="ruojing-bundle-licenses"><pre>' + html.escape("\n\n".join(
            f"{path}\n{license_text}" for path, license_text in licenses)) + "</pre></template>"
    text = re.sub(r"</body\s*>", lambda _: script + "</body>", text, count=1, flags=re.I) if re.search(r"</body\s*>", text, re.I) else text + script
    if len(text.encode("utf-8")) > MAX_BUNDLE_BYTES:
        raise ValueError("单文件产物超过 40 MB，请减少资产或使用目录发布。")
    return text, {"inputs": sorted(used), "warnings": result["warnings"][:5]}
