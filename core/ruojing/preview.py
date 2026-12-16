"""Read-only, capability-scoped game origin, separate from the creator HTTP service."""
import contextlib
import html
import json
import mimetypes
import os
import re
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlsplit

from .paths import filesystem_path
from .storage import safe_join

EDIT_ASSETS = Path(__file__).with_name("preview_assets")
EDIT_FILES = {".ruojing-preview/" + name: EDIT_ASSETS / name for name in (
    "annotation.js", "modern-screenshot.mjs", "co-play.js", "timeline.js", "edit-clock.js")}


def game_content_type(path: Path) -> str:
    suffix = path.suffix.lower()
    # Local file associations on Windows can label JavaScript modules as plain text.
    if suffix in {".js", ".mjs"}:
        return "text/javascript; charset=utf-8"
    if suffix == ".webp":
        return "image/webp"
    mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    if mime.startswith("text/") or mime in {"application/javascript", "application/json"}:
        return mime + "; charset=utf-8"
    return mime


def ordinary_file(root: Path, relative: str) -> Path:
    relative = relative.replace("\\", "/")
    if relative.startswith("/") or any(part.startswith(".") or ":" in part for part in relative.split("/")):
        raise ValueError("不允许的资源路径")
    lexical = root / relative
    for part in (lexical, *lexical.parents):
        if part.is_symlink() or getattr(part, "is_junction", lambda: False)():
            raise ValueError("不允许链接资源")
        if part == root:
            break
    path = safe_join(root, relative)
    if not path.is_file():
        raise ValueError("资源不存在")
    return path


def _export_manifest(root: Path, entry: str) -> dict:
    """Track only the browser export, including nested engine data and streaming assets."""
    directory = filesystem_path(ordinary_file(root, entry)).parent
    prefix = Path(entry).parent
    manifest = {}
    for folder, dirs, names in os.walk(directory):
        folder = Path(folder)
        dirs[:] = [name for name in dirs if not name.startswith(".")
                   and not (folder / name).is_symlink() and not getattr(folder / name, "is_junction", lambda: False)()]
        for name in names:
            path = folder / name
            if name.startswith(".") or path.is_symlink() or not path.is_file():
                continue
            stat = path.stat()
            manifest[(prefix / path.relative_to(directory)).as_posix()] = (stat.st_size, stat.st_mtime_ns, stat.st_ino)
    return manifest


CONSOLE_HOOK = """<script>(function(){var parentOrigin=PARENT_ORIGIN,token=new URLSearchParams(location.search).get("__ruojing_smoke"),errors=0,sent=0;
function s(l,m,src,line){if(l==="error"){errors++;if(token)document.documentElement.setAttribute("data-ruojing-smoke-errors",String(errors))}
if(parent!==window&&sent++<200)parent.postMessage({type:"ruojing.preview.console",level:l,message:String(m).slice(0,2000),source:String(src||"").slice(0,500),line:Number(line)||0},parentOrigin)}
addEventListener("error",function(e){var t=e.target;if(t&&t!==window&&(t.src||t.href)){s("error","资源加载失败: "+(t.src||t.href),"",0)}else{s("error",e.message,e.filename,e.lineno)}},true);
addEventListener("unhandledrejection",function(e){var r=e.reason;s("error","Unhandled rejection: "+(r&&(r.stack||r.message)||r),"",0)});
var ce=console.error,cw=console.warn;console.error=function(){s("error",[].map.call(arguments,String).join(" "));return ce.apply(console,arguments)};console.warn=function(){s("warn",[].map.call(arguments,String).join(" "));return cw.apply(console,arguments)};
var recOn=false,recNative=true,recStart=0,recCount=0,recDown={},KEY_RE=/^(Arrow(Left|Right|Up|Down)|Space|Enter|Escape|ShiftLeft|Key[A-Z]|Digit[0-9])$/,ID_RE=/^[A-Za-z_][A-Za-z0-9_-]{0,60}$/;
function inspectSafe(){try{var v=window.__ruojingInspect&&window.__ruojingInspect();if(v&&typeof v==="object"){var raw=JSON.stringify(v);if(raw&&raw.length<=8000)return JSON.parse(raw)}}catch{}return null}
function safeSel(el){
  if(!el||el.nodeType!==1||el.tagName==="CANVAS")return "";
  var cur=el.closest("button,a,input[type=button],input[type=submit],[role=button],[data-rj-action],[data-action]");
  if(cur&&cur.id&&ID_RE.test(cur.id)&&document.querySelectorAll("#"+cur.id).length===1)return "#"+cur.id;
  cur=cur||el;
  for(var attr of cur.attributes){
    if(!/^(data-rj-[a-z0-9_-]+|data-action)$/.test(attr.name)||!/^[A-Za-z0-9_-]{1,40}$/.test(attr.value))continue;
    var selector='['+attr.name+'="'+attr.value+'"]';
    if(document.querySelectorAll(selector).length===1)return selector;
  }
  return "";
}
var recRequest="",recPending=[],recPointer=null,recClipped=false,recSerial=0,recLimit=64;
var fixed=new URLSearchParams(location.search).get("__ruojing_timeline")==="record";
var realFrame=fixed?requestAnimationFrame.bind(window):null;
function flushRec(){for(var payload of recPending.splice(0)){payload.state=payload.unreleased?null:inspectSafe();parent.postMessage(payload,parentOrigin)}}
// Sample the previous event after game listeners, before the next input or simulated tick.
function beforeRec(){if(fixed&&recPending.length)flushRec()}
function recFrame(request){
  if(!recOn||recRequest!==request)return;
  beforeRec();realFrame(function(){recFrame(request)})
}
function emitRec(payload){
  if(!recOn||parent===window)return;
  // From-start recordings have their own local timeline budget. Baseline requests remain bounded.
  if(recCount>=recLimit){
    if(!recClipped)parent.postMessage({type:"ruojing.record.limit",request:recRequest},parentOrigin);
    recClipped=true;return
  }
  // The recorder bar can resize the frame after the start message.
  if(!recCount){payload.width=window.innerWidth;payload.height=window.innerHeight}
  recCount++;payload.request=recRequest;recPending.push(payload);
  if(!fixed)setTimeout(flushRec,0)
}
function releaseKey(code,now,unreleased){
  var down=recDown[code],raw=Math.round(now-down.at);delete recDown[code];
  emitRec({type:"ruojing.record.event",kind:"key",code:code,t:Math.max(0,Math.round(down.at-recStart)),raw_ms:raw,
    order:[down.order,++recSerial],unreleased:unreleased,duration_ms:Math.max(60,Math.min(5000,raw))})
}
addEventListener("keydown",function(e){
  if(!recOn||e.repeat||!KEY_RE.test(e.code||""))return;
  beforeRec();recNative=recNative&&e.isTrusted;
  if(!(e.code in recDown))recDown[e.code]={at:performance.now(),order:++recSerial}
},true);
addEventListener("keyup",function(e){
  if(!recOn||!(e.code in recDown))return;
  beforeRec();recNative=recNative&&e.isTrusted;releaseKey(e.code,performance.now(),false)
},true);
addEventListener("pointerdown",beforeRec,true);
addEventListener("mousedown",function(e){
  if(!recOn||e.button!==0)return;
  beforeRec();recNative=recNative&&e.isTrusted&&!recPointer;
  recPointer={at:performance.now(),x:e.clientX,y:e.clientY,order:++recSerial}
},true);
addEventListener("click",function(e){
  if(!recOn||e.button!==0)return;
  beforeRec();recNative=recNative&&e.isTrusted;
  var same=recPointer&&Math.hypot(e.clientX-recPointer.x,e.clientY-recPointer.y)<6;
  if(!same)recNative=false;
  var raw=same?Math.round(performance.now()-recPointer.at):0,order=same?recPointer.order:++recSerial;recPointer=null;
  emitRec({type:"ruojing.record.event",kind:"click",raw_ms:raw,order:[order,++recSerial],
    x:Math.max(0,Math.min(1920,Math.round(e.clientX))),y:Math.max(0,Math.min(1200,Math.round(e.clientY))),
    selector:safeSel(e.target),t:Math.max(0,Math.round(performance.now()-recStart)),duration_ms:100})
},true);
addEventListener("message",function(event){
  const data=event.data;
  if(event.origin!==parentOrigin||event.source!==parent||parent===window||!data||typeof data.type!=="string")return;
  if(data.type==="ruojing.record.start"&&typeof data.request==="string"&&data.request.length<=80){
    recLimit=fixed&&!recRequest?512:64;
    flushRec();recOn=true;recNative=true;recRequest=data.request;recStart=performance.now();recCount=0;recDown={};recPointer=null;recClipped=false;recSerial=0;
    if(fixed)recFrame(recRequest);
    parent.postMessage({type:"ruojing.record.started",request:data.request,state:inspectSafe(),width:Math.round(window.innerWidth||0),height:Math.round(window.innerHeight||0)},parentOrigin);
    return;
  }
  if(data.type==="ruojing.record.stop"&&recOn&&data.request===recRequest){
    var now=performance.now();
    Object.keys(recDown).forEach(function(code){recNative=false;releaseKey(code,now,true)});
    flushRec();recOn=false;
    var text="";try{text=String(document.body&&document.body.innerText||"").trim().slice(0,600)}catch{}
    parent.postMessage({type:"ruojing.record.stopped",request:data.request,state:inspectSafe(),text:text,elapsed:Math.round(now-recStart),native:recNative&&!recPointer&&!recClipped&&recCount>0,clipped:recClipped},parentOrigin);
    return;
  }
  if(data.type!=="ruojing.tuning.preview"||
    typeof data.request!=="string"||data.request.length>80||typeof data.id!=="string"||
    !/^[a-z][a-z0-9_]{0,39}$/.test(data.id)||!Number.isFinite(data.value))return;
  let ok=false;
  try{ok=window.__ruojingSetTuning?.(data.id,data.value)===data.value}catch{}
  parent.postMessage({type:"ruojing.tuning.result",request:data.request,id:data.id,value:data.value,ok},parentOrigin);
});
if(token)addEventListener("load",function(){setTimeout(function(){document.documentElement.setAttribute("data-ruojing-smoke",token);document.documentElement.setAttribute("data-ruojing-smoke-url",location.href);document.documentElement.setAttribute("data-ruojing-smoke-errors",String(errors))},0)},{once:true});})();</script>"""


class PreviewServer:
    MAX_SNAPSHOT_BYTES = 64 * 1024 * 1024
    MAX_CACHE_BYTES = 256 * 1024 * 1024

    def __init__(self, storage):
        self.storage = storage
        self.server = None
        self.thread = None
        self.lock = threading.RLock()
        self.grants: dict[str, tuple[str, str, float]] = {}
        self.frozen: dict[str, tuple[str | None, dict[str, bytes]]] = {}

    def _expire(self):
        self.grants = {key: value for key, value in self.grants.items() if value[2] > time.monotonic()}
        self.frozen = {key: value for key, value in self.frozen.items() if key in self.grants}

    def grant_files(self, identity: str, files: dict[str, bytes], relative: str,
                    parent_origin: str, *, project_id: str | None = None) -> str:
        """Serve an immutable, bounded in-memory build on the existing game origin."""
        if relative not in files:
            raise ValueError("快照缺少试玩入口")
        size = sum(len(data) for data in files.values())
        if size > self.MAX_SNAPSHOT_BYTES:
            raise ValueError("稳定试玩快照超过 64 MiB，请精简资源后重试")
        if project_id is not None:
            self.storage.get_project(project_id)
        with self.lock:
            self._start()
            self._expire()
            # An engine can re-export different bytes without changing the source revision.
            key = next((k for k, value in self.grants.items() if value[:2] == (identity, parent_origin)
                        and self.frozen[k][1] == files), None)
            if key is None:
                while self.grants and (len(self.grants) >= 256 or
                        sum(len(data) for _, items in self.frozen.values() for data in items.values()) + size > self.MAX_CACHE_BYTES):
                    oldest = min(self.grants, key=lambda item: self.grants[item][2])
                    self.grants.pop(oldest)
                    self.frozen.pop(oldest, None)
                key = secrets.token_urlsafe(24)
                self.frozen[key] = (project_id, dict(files))
            self.grants[key] = (identity, parent_origin, time.monotonic() + 3600)
            return f"http://127.0.0.1:{self.server.server_port}/p/{key}/{quote(relative, safe='/')}"

    def snapshot(self, pid: str, relative: str, parent_origin: str, *, overrides: dict[str, bytes] | None = None,
                 additions: dict[str, bytes] | None = None) -> dict:
        """Freeze the playable files while keeping the source revision used for feedback."""
        from .delivery import current_delivery
        from .storage import FileConflictError
        with self.storage._lock:
            revision = self.storage.game_revision(pid)
            source_revision = self.storage.source_revision(pid)
            files, size = {}, 0
            root = self.storage.game_dir(pid)
            export = None
            if self.storage.get_project(pid)["engine"] == "dsl":
                from .web_artifact import DSL_WEB, web_build_files
                names = [(DSL_WEB / name).as_posix() for name in web_build_files(self.storage, pid, revision)]
            elif Path(relative).parent != Path("."):
                export = _export_manifest(root, relative)
                names = export.keys()
            else:
                names = (name for name in self.storage.list_game_files(pid)
                         if not any(part.startswith(".") for part in Path(name).parts))
            for name in names:
                path = filesystem_path(ordinary_file(root, name))
                replacement = (overrides or {}).get(name)
                length = len(replacement) if replacement is not None else path.stat().st_size
                if size + length > self.MAX_SNAPSHOT_BYTES:
                    raise ValueError("稳定试玩快照超过 64 MiB，请精简资源后重试")
                files[name] = path.read_bytes() if replacement is None else replacement
                size += len(files[name])
            if revision != self.storage.game_revision(pid) or (export is not None and export != _export_manifest(root, relative)):
                raise FileConflictError("工程正在变化，请稍后重新加载试玩")
            if additions:
                if export or self.storage.get_project(pid)["engine"] != "web":
                    raise ValueError("仅 Web 草稿可额外载入预览脚本。")
                for name, data in additions.items():
                    if not re.fullmatch(r"[a-z][a-z0-9-]{1,60}\.js", name) or name in files:
                        raise ValueError("预览脚本名称无效或文件已存在。")
                    files[name] = data
            accepted = not (overrides or additions) and current_delivery(self.storage, pid, revision=revision)["accepted"]
            identity = "draft" if overrides or additions else "snapshot"
            url = self.grant_files(f"{identity}:{pid}:{revision}", files, relative, parent_origin, project_id=pid)
            return dict(url=url, revision=revision, source_revision=source_revision, accepted=accepted, snapshot=True)

    def grant(self, pid: str, relative: str, parent_origin: str) -> str:
        self.storage.get_project(pid)
        ordinary_file(self.storage.game_dir(pid), relative)
        with self.lock:
            self._start()
            self._expire()
            # Reuse one project/origin grant while it remains active; refresh doesn't reset the game.
            key = next((k for k, v in self.grants.items() if v[:2] == (pid, parent_origin)), None) or secrets.token_urlsafe(24)
            if len(self.grants) >= 256 and key not in self.grants:
                removed = next(iter(self.grants))
                self.grants.pop(removed)
                self.frozen.pop(removed, None)
            self.grants[key] = (pid, parent_origin, time.monotonic() + 3600)
            return f"http://127.0.0.1:{self.server.server_port}/p/{key}/{quote(relative, safe='/')}"

    def _start(self):
        if self.server:
            return
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def setup(self):
                super().setup()
                self.connection.settimeout(5)

            def do_GET(self):
                try:
                    if self.headers.get("Host") != f"127.0.0.1:{self.server.server_port}":
                        raise ValueError("invalid host")
                    parts = unquote(urlsplit(self.path).path).split("/", 3)
                    if len(parts) != 4 or parts[1] != "p":
                        raise ValueError("invalid preview")
                    with owner.lock:
                        pid, parent_origin, expires = owner.grants.get(parts[2], (None, None, 0))
                        frozen = owner.frozen.get(parts[2])
                    if expires <= time.monotonic():
                        raise ValueError("expired preview")
                    name = parts[3] or "index.html"
                    if name in EDIT_FILES:
                        path = EDIT_FILES[name]
                        data = path.read_bytes()
                    elif frozen is not None:
                        project_id, files = frozen
                        if project_id is not None:
                            owner.storage.get_project(project_id)
                        data = files[name]
                        path = Path(name)
                    else:
                        owner.storage.get_project(pid)
                        with owner.storage._lock:
                            path = ordinary_file(owner.storage.published_game_dir(pid), parts[3] or "index.html")
                            data = path.read_bytes()
                    if path.suffix.lower() in {".html", ".htm"}:
                        page = data.decode("utf-8", errors="replace")
                        hook = CONSOLE_HOOK.replace("PARENT_ORIGIN", json.dumps(parent_origin).replace("<", "\\u003c"))
                        query = parse_qs(urlsplit(self.path).query)
                        seed = query.get("__ruojing_coplay", [""])[0]
                        coplay = frozen and re.fullmatch(r"[0-9]{1,10}", seed) and int(seed) <= 4294967295
                        timeline = coplay and query.get("__ruojing_timeline") in (["1"], ["record"])
                        if not timeline and (coplay or query.get("__ruojing_edit") == ["1"]):
                            hook += f'<script src="/p/{parts[2]}/.ruojing-preview/edit-clock.js"></script>'
                        if coplay:
                            if timeline:
                                hook += f'<script src="/p/{parts[2]}/.ruojing-preview/timeline.js"></script>'
                            hook += (f'<script src="/p/{parts[2]}/.ruojing-preview/co-play.js" data-seed="{seed}" '
                                     f'data-parent="{html.escape(parent_origin, quote=True)}"></script>')
                        if query.get("__ruojing_edit") == ["1"]:
                            hook += (f'<script src="/p/{parts[2]}/.ruojing-preview/annotation.js" '
                                     f'data-parent="{html.escape(parent_origin, quote=True)}"></script>')
                        head = re.search(r"<head\b[^>]*>", page, re.I)
                        index = head.end() if head else 0
                        data = (page[:index] + hook + page[index:]).encode("utf-8")
                except (ValueError, OSError, KeyError):
                    self.send_error(404)
                    return
                self.send_response(200)
                self.send_header("Content-Type", game_content_type(path))
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Referrer-Policy", "no-referrer")
                self.send_header("Cross-Origin-Opener-Policy", "same-origin")
                self.send_header("Content-Security-Policy", "sandbox allow-scripts allow-same-origin allow-pointer-lock; default-src 'self' data: blob:; "
                    "script-src 'self' 'unsafe-inline' 'wasm-unsafe-eval'; style-src 'self' 'unsafe-inline'; connect-src 'self' blob: data:; "
                    "object-src 'none'; frame-src 'none'; worker-src 'none'; base-uri 'none'; form-action 'none'")
                self.end_headers()
                if self.command != "HEAD":
                    with contextlib.suppress(OSError):
                        self.wfile.write(data)

            do_HEAD = do_GET

            def _reject_write(self):
                # Drain small request bodies before closing. On Windows, closing
                # with unread bytes can reset TCP before the client sees the 501.
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    if not self.headers.get("Transfer-Encoding") and 0 < length <= 65536:
                        self.rfile.read(length)
                except (ValueError, OSError):
                    pass
                self.send_error(501, "Unsupported method")

            do_POST = do_PUT = do_PATCH = do_DELETE = _reject_write

            def log_message(self, *_):
                pass  # Capability URLs must not enter console logs.

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": .05}, daemon=True)
        self.thread.start()

    def revoke(self, pid):
        with self.lock:
            self.grants = {key: value for key, value in self.grants.items()
                           if value[0] != pid and self.frozen.get(key, (None, {}))[0] != pid}
            self._expire()

    def close(self):
        if self.server:
            self.server.shutdown()
            self.server.server_close()
            self.thread.join(timeout=2)
            self.server = self.thread = None
        self.grants.clear()
        self.frozen.clear()
