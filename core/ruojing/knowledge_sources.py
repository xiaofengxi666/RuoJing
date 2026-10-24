"""Incremental knowledge sources with atomic provenance and conflict-aware updates."""
import copy
import asyncio
import hashlib
import logging
import os
import re
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator

from .events import now
from .library import KnowledgeInput, LibraryConflict, MAX_KNOWLEDGE
from .preview import ordinary_file
from .storage import new_id
from .knowledge_remote import normalize_config, scan_remote

MAX_FILE_BYTES = 512 * 1024
MAX_SOURCE_FILES = 200
SKIP_DIRECTORIES = {"node_modules", "dist", "build", "__pycache__", "knowledge_versions", "venv"}


def _interval(value):
    if value is not None and value != 0 and not 900 <= value <= 604800:
        raise ValueError("同步间隔须为 15 分钟至 7 天，或 0（仅手动）")
    return value


class SourceCancelled(LibraryConflict):
    pass


class SourceInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=80)
    provider: Literal["local", "github", "juejin", "atomgit", "feishu"] = "local"
    root_dir: str = Field("", max_length=2000)
    url: str = Field("", max_length=500)
    ref: str = Field("", max_length=200)
    subdir: str = Field("", max_length=500)
    article_urls: list[str] = Field(default_factory=list, max_length=20)
    author_url: str = Field("", max_length=500)
    max_articles: int = Field(20, ge=1, le=100, strict=True)
    app_id: str = Field("", max_length=200)
    app_secret: SecretStr = Field(default_factory=lambda: SecretStr(""))
    token: SecretStr = Field(default_factory=lambda: SecretStr(""))
    project_id: str | None = None
    tags: list[str] = Field(default_factory=list, max_length=12)
    roles: list[str] = Field(default_factory=list)
    engines: list[str] = Field(default_factory=list)
    auto_publish: bool = False
    use_enabled: bool = True
    interval_seconds: int = Field(0, ge=0, le=604800, strict=True)

    _validate_interval = field_validator("interval_seconds")(_interval)


class SourcePatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: int = Field(ge=1)
    use_enabled: bool | None = None
    auto_publish: bool | None = None
    interval_seconds: int | None = Field(None, ge=0, le=604800, strict=True)
    token: SecretStr | None = None
    app_id: str | None = Field(None, max_length=200)
    app_secret: SecretStr | None = None

    _validate_interval = field_validator("interval_seconds")(_interval)


class SyncInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: int = Field(ge=1)


class ResolveInput(SyncInput):
    path: str = Field(min_length=1, max_length=2000)
    action: Literal["use_source", "keep_local", "resume"]


def _hash(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _fingerprint(item: dict) -> str:
    return _hash("\0".join(item[key] for key in ("title", "content", "source")).encode("utf-8"))


def _linked(path: Path) -> bool:
    return path.is_symlink() or getattr(path, "is_junction", lambda: False)()


class KnowledgeSources:
    def __init__(self, library):
        self.library = library
        self._sync_lock = threading.Lock()
        self._running: set[str] = set()
        self._cancels: dict[str, threading.Event] = {}
        self._closing = threading.Event()
        self._wake: asyncio.Event | None = None
        self._scheduler: asyncio.Task | None = None

    @staticmethod
    def _clock():
        return datetime.now(timezone.utc).timestamp()

    def _next_sync(self, interval):
        return datetime.fromtimestamp(self._clock() + interval, timezone.utc).isoformat() if interval else None

    def start(self):
        if self._scheduler is None:
            self._closing.clear()
            self._wake = asyncio.Event()
            self._scheduler = asyncio.create_task(self._schedule(), name="knowledge-source-scheduler")

    async def close(self):
        self._closing.set()
        with self.library._lock:
            for cancel in self._cancels.values():
                cancel.set()
        if self._wake:
            self._wake.set()
        if self._scheduler:
            await self._scheduler
            self._scheduler = None

    async def _schedule(self):
        while not self._closing.is_set():
            try:
                await asyncio.to_thread(self.tick)
            except Exception:
                logging.getLogger(__name__).warning("Knowledge scheduler could not complete a cycle")
            try:
                await asyncio.wait_for(self._wake.wait(), timeout=5)
            except asyncio.TimeoutError:
                pass

    def tick(self):
        """One bounded catch-up round; never replay missed intervals in a burst."""
        for source in self.list():
            if self._closing.is_set():
                return
            if not source["interval_seconds"] or not source.get("next_sync_at"):
                continue
            if datetime.fromisoformat(source["next_sync_at"]).timestamp() > self._clock():
                continue
            try:
                self.sync(source["id"], source["version"], trigger="scheduled")
            except (ValueError, KeyError, OSError):
                # sync persists a bounded retry time for failed attempts; a concurrent
                # manual sync or config change will be observed on the next tick.
                continue

    def cancel(self, source_id):
        with self.library._lock:
            source = self._source(self.library._data, source_id)
            if event := self._cancels.get(source_id):
                event.set()
            return self._public(source)

    def _check_cancel(self, source_id):
        event = self._cancels.get(source_id)
        if self._closing.is_set() or (event and event.is_set()):
            raise SourceCancelled("同步已停止，本轮知识修改未提交")

    @staticmethod
    def usable(document, sources):
        origin = document.get("origin", {})
        source = next((entry for entry in sources if entry["id"] == origin.get("source_id")), None)
        if not source:
            return True
        entry = source["files"].get(origin["path"], {})
        return source["use_enabled"] and (entry.get("detached") or entry.get("state") == "ready")

    def list(self):
        with self.library._lock:
            return [self._public(source) for source in self.library._data["knowledge_sources"]]

    def _public(self, source):
        return copy.deepcopy({**{key: value for key, value in source.items() if key not in {"files", "token", "app_secret"}},
                              "provider": source.get("provider", "local"),
                              "has_token": bool(source.get("token")),
                              "has_app_secret": bool(source.get("app_secret")),
                              "interval_seconds": source.get("interval_seconds", 0),
                              "next_sync_at": source.get("next_sync_at"),
                              "last_status": source.get("last_status", "idle"),
                              "running": source["id"] in self._running,
                              "detached_paths": [path for path, entry in source["files"].items() if entry.get("detached")],
                              "file_count": len(source["files"]),
                              "document_count": sum(len(entry.get("parts", [])) for entry in source["files"].values())})

    @staticmethod
    def _source(data, source_id, version=None):
        source = next((source for source in data["knowledge_sources"] if source["id"] == source_id), None)
        if source is None:
            raise KeyError(source_id)
        if version is not None and version != source["version"]:
            raise LibraryConflict("来源已更新，请刷新后重试")
        return source

    def create(self, body: SourceInput):
        config = normalize_config({**body.model_dump(exclude={"token", "app_secret"}), "token": body.token.get_secret_value(),
                                   "app_secret": body.app_secret.get_secret_value()})
        root = None
        if body.provider == "local":
            root = Path(body.root_dir).expanduser()
            if not root.is_absolute() or not root.is_dir():
                raise ValueError("请选择后端所在电脑上已存在的文件夹绝对路径")
            root = root.resolve()
            if root == Path(root.anchor) or root == self.library.path.parent.resolve():
                raise ValueError("请选择具体的资料文件夹，不能使用磁盘根目录或应用存储目录")
            config.update(root_dir=str(root), url="", ref="", subdir="", article_urls=[])
        # Reuse the existing knowledge scope/tag validation.
        scope = KnowledgeInput(title="校验来源", content="校验", project_id=body.project_id,
                               tags=body.tags, roles=body.roles, engines=body.engines)
        with self.library._lock:
            data = copy.deepcopy(self.library._data)
            if len(data["knowledge_sources"]) >= 30:
                raise ValueError("最多添加 30 个资料来源")
            for source in data["knowledge_sources"]:
                if root and source.get("provider", "local") == "local":
                    existing = Path(source["root_dir"])
                    if root == existing or root.is_relative_to(existing) or existing.is_relative_to(root):
                        raise ValueError("这个文件夹与已有来源重叠，请使用已有来源")
                elif body.provider != "local" and all(source.get(key, "") == config[key] for key in ("provider", "url", "ref", "subdir", "article_urls", "author_url")):
                    raise ValueError("此资料来源已存在，请使用已有来源")
            source = {**config, "tags": scope.tags,
                      "roles": scope.roles, "engines": scope.engines, "id": new_id("src"),
                      "version": 1, "created_at": now(), "files": {}, "last_result": None, "last_error": "",
                      "next_sync_at": self._next_sync(body.interval_seconds), "last_status": "idle"}
            data["knowledge_sources"].append(source)
            self.library._commit(data)
            return self._public(source)

    def patch(self, source_id, body: SourcePatch):
        with self.library._lock:
            data = copy.deepcopy(self.library._data)
            source = self._source(data, source_id, body.expected_version)
            if body.interval_seconds is not None and body.interval_seconds != source.get("interval_seconds", 0):
                source["next_sync_at"] = self._next_sync(body.interval_seconds)
            source.update(body.model_dump(exclude={"expected_version", "token", "app_secret", "app_id"}, exclude_none=True))
            if body.token is not None or body.app_id is not None or body.app_secret is not None:
                if body.app_id is not None and body.app_id != source.get('app_id', '') and body.app_secret is None:
                    raise ValueError('更换飞书 App ID 时须同时提供新的 App Secret')
                candidate = {**source}
                for key in ("token", "app_secret"):
                    if (value := getattr(body, key)) is not None:
                        candidate[key] = value.get_secret_value()
                if body.app_id is not None:
                    candidate['app_id'] = body.app_id
                normalize_config(candidate)
                source.update({key: candidate.get(key, "") for key in ("token", "app_secret", "app_id")})
            source["version"] += 1
            self.library._commit(data)
            return self._public(source)

    @staticmethod
    def _revise(data, body, old=None, origin=None):
        stamp = now()
        item = {**body.model_dump(exclude={"expected_version"}), "id": old["id"] if old else new_id("kn"),
                "version": old["version"] + 1 if old else 1,
                "created_at": old["created_at"] if old else stamp, "updated_at": stamp,
                "history": (old.get("history", []) + [{k: v for k, v in old.items() if k != "history"}])[-20:] if old else []}
        if origin:
            item["origin"] = origin
        data["knowledge"] = [item if entry["id"] == item["id"] else entry for entry in data["knowledge"]] if old else [item, *data["knowledge"]]
        return item

    def delete(self, source_id, version):
        with self.library._lock:
            data = copy.deepcopy(self.library._data)
            self._source(data, source_id, version)
            for item in list(data["knowledge"]):
                if item.get("origin", {}).get("source_id") == source_id and item["status"] != "archived":
                    body = KnowledgeInput(**{key: item[key] for key in KnowledgeInput.model_fields if key in item})
                    self._revise(data, body.model_copy(update={"status": "archived"}), item, item.get("origin"))
            data["knowledge_sources"] = [source for source in data["knowledge_sources"] if source["id"] != source_id]
            self.library._commit(data)

    def _scan(self, source):
        if source.get("provider", "local") != "local":
            return scan_remote(source, lambda: self._check_cancel(source["id"]))
        root = Path(source["root_dir"])
        if not root.is_dir() or _linked(root) or root.resolve() != root:
            raise ValueError("来源文件夹不可用或已被替换，请恢复文件夹后重试")
        found, visited = {}, 0
        def fail(error):
            raise ValueError("部分文件夹无法读取，本轮未提交，请检查目录访问权限") from error
        for folder, directories, files in os.walk(root, followlinks=False, onerror=fail):
            self._check_cancel(source["id"])
            visited += len(directories) + len(files)
            if visited > 10000:
                raise ValueError("目录内容过多，请选择更具体的资料文件夹")
            directories[:] = sorted(name for name in directories if not name.startswith(".")
                                    and name.lower() not in SKIP_DIRECTORIES and not _linked(Path(folder) / name)
                                    and (Path(folder) / name).resolve() != self.library.path.parent.resolve())
            for name in sorted(files):
                self._check_cancel(source["id"])
                path = Path(folder) / name
                if name.startswith(".") or path.suffix.lower() not in {".md", ".txt"}:
                    continue
                relative = path.relative_to(root).as_posix()
                if len(found) >= MAX_SOURCE_FILES:
                    raise ValueError(f"来源超过 {MAX_SOURCE_FILES} 个文档，请拆分资料文件夹")
                try:
                    path = ordinary_file(root, relative)
                    with path.open("rb") as stream:
                        raw = stream.read(MAX_FILE_BYTES + 1)
                    if len(raw) > MAX_FILE_BYTES:
                        raise ValueError("文档超过 512 KB，请拆分后同步")
                    content = raw.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n").strip()
                    if not content or "\0" in content:
                        raise ValueError("文档为空或不是文本")
                    found[relative] = {"hash": _hash(raw), "content": content}
                except (OSError, ValueError) as error:
                    found[relative] = {"error": "文档不是 UTF-8 编码" if isinstance(error, UnicodeError) else str(error)}
        return found

    @staticmethod
    def _bodies(source, relative, incoming, old_items):
        content = incoming["content"]
        heading = re.search(r"^#\s+(.+)$", content, re.M)
        title = (heading.group(1).strip() if heading else Path(relative).stem)[:140]
        chunks = [content[start:start + 16000].strip() for start in range(0, len(content), 16000)]
        chunks = [chunk for chunk in chunks if chunk]
        bodies = []
        for index, chunk in enumerate(chunks):
            old = old_items[index] if index < len(old_items) else None
            fields = {key: old[key] for key in ("tags", "roles", "engines", "project_id", "status")} if old else {
                **{key: source[key] for key in ("tags", "roles", "engines", "project_id")},
                "status": old_items[0]["status"] if old_items else "published" if source["auto_publish"] else "draft"}
            bodies.append(KnowledgeInput(**fields, title=title + (f" · {index + 1}/{len(chunks)}" if len(chunks) > 1 else ""),
                                         content=chunk, source=incoming.get("url") or (Path(source["root_dir"]) / relative).as_uri()))
        return bodies

    def _record_failure(self, source_id, version, error):
        with self.library._lock:
            data = copy.deepcopy(self.library._data)
            current = self._source(data, source_id, version)
            cancelled = isinstance(error, SourceCancelled)
            current.update(last_error="" if cancelled else str(error), version=current["version"] + 1,
                           last_status="cancelled" if cancelled else "failed", last_attempt_at=now(),
                           next_sync_at=self._next_sync(current.get("interval_seconds", 0)))
            self.library._commit(data)

    def sync(self, source_id, version, resolution: ResolveInput | None = None, *, trigger="manual"):
        if not self._sync_lock.acquire(blocking=False):
            raise LibraryConflict("已有来源正在同步，请稍后重试")
        try:
            with self.library._lock:
                source = copy.deepcopy(self._source(self.library._data, source_id, version))
                self._running.add(source_id)
                self._cancels[source_id] = threading.Event()
            if resolution and resolution.action in {"keep_local", "resume"}:
                with self.library._lock:
                    data = copy.deepcopy(self.library._data)
                    current = self._source(data, source_id, version)
                    entry = current["files"].get(resolution.path)
                    resume = resolution.action == "resume"
                    if not entry or (not entry.get("detached") if resume else entry["state"] not in {"conflict", "missing", "error"}):
                        raise LibraryConflict("此文件已没有待处理的问题，请刷新")
                    entry.update(detached=not resume, state="ready")
                    current["version"] += 1
                    if current["last_result"]:
                        current["last_result"]["issues"] = [issue for issue in current["last_result"]["issues"] if issue["path"] != resolution.path]
                        current["last_result"]["detached"] = sum(bool(file.get("detached")) for file in current["files"].values())
                    self.library._commit(data)
                    return {**self._public(current), "running": False}
            try:
                self._check_cancel(source_id)
                incoming = self._scan(source)
                self._check_cancel(source_id)
            except (OSError, ValueError) as error:
                if isinstance(error, SourceCancelled):
                    raise
                self._record_failure(source_id, version, error)
                raise ValueError(str(error)) from error
            with self.library._lock:
                data = copy.deepcopy(self.library._data)
                source = self._source(data, source_id, version)
                result = dict(at=now(), trigger=trigger, created=0, updated=0, unchanged=0, detached=0, retained=0, issues=[])
                if resolution:
                    entry = source["files"].get(resolution.path, {})
                    conflict = entry.get("conflict", {})
                    actual = {item["id"]: item["version"] for item in data["knowledge"] if item["id"] in conflict.get("versions", {})}
                    if (not conflict or actual != conflict["versions"] or
                            incoming.get(resolution.path, {}).get("hash") != conflict.get("hash")):
                        raise LibraryConflict("源文件或知识已再次变化，请先重新同步并核对冲突")
                for relative in sorted(set(incoming) | set(source["files"])):
                    entry = source["files"].setdefault(relative, {"parts": [], "state": "ready"})
                    if entry.get("detached"):
                        result["detached"] += 1
                        continue
                    file = incoming.get(relative)
                    if file is None and getattr(incoming, "retain_unseen", False):
                        result["retained"] += 1
                        if entry.get('state') in {'conflict', 'missing', 'error'}:
                            previous = next((issue for issue in (source.get('last_result') or {}).get('issues', []) if issue['path'] == relative), None)
                            result['issues'].append(copy.deepcopy(previous) if previous else dict(path=relative,
                                kind=entry['state'], message='本篇不在本轮文章窗口内，先前问题仍未解决，暂不用于新任务'))
                        continue
                    if file is None or file.get("error"):
                        state = "missing" if file is None else "error"
                        entry["state"] = state
                        result["issues"].append(dict(path=relative, kind=state, message="源文件已移除，已有知识保留并暂停用于新任务" if file is None else file["error"]))
                        continue
                    by_id = {item["id"]: item for item in data["knowledge"]}
                    originals = [by_id.get(part["id"]) for part in entry["parts"]]
                    changed = file["hash"] != entry.get("hash")
                    conflict = any(item is None or (changed and _fingerprint(item) != part["fingerprint"])
                                   for item, part in zip(originals, entry["parts"]))
                    force = resolution is not None and resolution.path == relative
                    if conflict and not force:
                        entry.update(state="conflict", conflict={"hash": file["hash"], "versions": {item["id"]: item["version"] for item in originals if item}})
                        result["issues"].append(dict(path=relative, kind="conflict", message="知识已手工修改或删除，请选择保留知识或采用源文件"))
                        continue
                    if not changed and not force:
                        entry["state"] = "ready"
                        result["unchanged"] += 1
                        continue
                    old_items = [item for item in originals if item]
                    try:
                        bodies = self._bodies(source, relative, file, old_items)
                        if len(data["knowledge"]) + max(0, len(bodies) - len(old_items)) > MAX_KNOWLEDGE:
                            raise ValueError(f"知识总量超过 {MAX_KNOWLEDGE} 条，请先清理")
                    except ValueError as error:
                        entry["state"] = "error"
                        result["issues"].append(dict(path=relative, kind="error", message=str(error)))
                        continue
                    parts = []
                    for index, body in enumerate(bodies):
                        old = old_items[index] if index < len(old_items) else None
                        origin = dict(source_id=source_id, provider=source.get("provider", "local"), path=relative,
                                      sha256=file["hash"], collected_at=result["at"], part=index + 1, total_parts=len(bodies))
                        if file.get("revision"):
                            origin["revision"] = file["revision"]
                        item = self._revise(data, body, old, origin)
                        parts.append(dict(id=item["id"], fingerprint=_fingerprint(item)))
                        result["updated" if old else "created"] += 1
                    # A shorter source retires surplus pages without erasing history.
                    for old in old_items[len(bodies):]:
                        body = KnowledgeInput(**{key: old[key] for key in KnowledgeInput.model_fields if key in old}).model_copy(update={"status": "archived"})
                        self._revise(data, body, old, old.get("origin"))
                    entry.update(hash=file["hash"], parts=parts, state="ready")
                    entry.pop("conflict", None)
                source["version"] += 1
                source["last_result"] = result
                source["last_error"] = ""
                source.update(last_status="completed", last_attempt_at=result["at"],
                              next_sync_at=self._next_sync(source.get("interval_seconds", 0)))
                self._check_cancel(source_id)
                self.library._commit(data)
                return {**self._public(source), "running": False}
        except SourceCancelled as error:
            self._record_failure(source_id, version, error)
            raise
        finally:
            with self.library._lock:
                self._running.discard(source_id)
                self._cancels.pop(source_id, None)
            self._sync_lock.release()
