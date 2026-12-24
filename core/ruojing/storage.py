"""Projects are plain folders so users (and engines) can open them directly:

    projects/<pid>/project.json   metadata
    projects/<pid>/assets.json    asset index
    projects/<pid>/assets/...     generated images, models, renders
    projects/<pid>/game/...       the engine project the experts write
    projects/<pid>/runs/<rid>.json
"""
import codecs
import hashlib
import heapq
import io
import json
import logging
import os
import re
import shutil
import sqlite3
import tempfile
import threading
import time
import uuid
import zipfile
from contextlib import contextmanager
from contextvars import ContextVar
from itertools import chain, islice
from pathlib import Path

from .events import now
from .paths import filesystem_path
from .quality import PROFILES
from .run_status import ACTIVE, EXECUTING
from .task_changes import notify as notify_game_change

TEXT_SUFFIXES = {".rj", ".gd", ".tscn", ".tres", ".godot", ".cfg", ".js", ".mjs", ".ts", ".html", ".css", ".json", ".md",
                 ".txt", ".cs", ".cpp", ".h", ".uproject", ".ini", ".yaml", ".yml", ".py", ".shader", ".gdshader",
                 ".glsl", ".csv", ".xml", ".svg", ".meta", ".scene", ".prefab", ".asmdef", ".unity", ".asset",
                 ".rs", ".toml", ".lock", ".java", ".kt", ".kts", ".gradle", ".properties", ".wxml", ".wxss", ".wxs", ".log"}
VCS_DIRS = frozenset({".git", ".hg", ".svn"})
IGNORED_DIRS = {".godot", ".import", *VCS_DIRS, ".venv", "__pycache__", ".pytest_cache",
                "node_modules", "Library", "Temp", "Intermediate", "Saved", "build", "temp", ".gradle", ".idea"}
_ANY_REVISION = object()
PROJECT_RULES_LIMIT = 16_000


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


class PathError(ValueError):
    pass


class FileConflictError(ValueError):
    """An agent attempted to change a file without observing its current contents."""


def content_revision(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def event_log_lines(stream, boundary):
    """Read physical lines within an append-only log snapshot, including a torn last line."""
    position = 0
    stream.seek(0)
    while position < boundary:
        raw = stream.readline(boundary - position)
        if not raw:
            raise OSError("运行日志在读取期间被截短")
        yield position, raw
        position += len(raw)


def scan_text_lines(stream, size, visit, *, offset=0, limit=None, digest=None) -> int:
    """Visit the requested numbered lines and count all lines using str.splitlines() semantics."""
    decoder = io.IncrementalNewlineDecoder(codecs.getincrementaldecoder("utf-8")(errors="replace"), translate=True)
    fragments = []
    count = 0
    end = size if limit is None else offset + limit  # A file has at most one line per byte.
    remaining = size
    has_tail = False
    while True:
        block = stream.read(16 * 1024)
        remaining -= len(block)
        if remaining < 0 or (not block and remaining):
            raise FileConflictError("文件大小在读取期间改变，请重新读取")
        if digest is not None:
            digest.update(block)
        text = decoder.decode(block, final=not block)
        if text:
            # The decoder normalizes CR/LF across blocks. splitlines() also recognizes Unicode line breaks.
            parts = text.splitlines()
            has_tail = text[-1] not in "\n\v\f\x1c\x1d\x1e\x85\u2028\u2029"
            complete = len(parts) - int(has_tail)
            if fragments and complete:
                fragments.append(parts[0])
                parts[0] = "".join(fragments)
                fragments.clear()
            for index in range(max(0, offset - count), min(complete, end - count)):
                visit(count + index + 1, parts[index])
            count += complete
            if has_tail and offset <= count < end:
                fragments.append(parts[-1])
        if not block:
            break
    if has_tail:
        count += 1
        if fragments:
            visit(count, "".join(fragments))
    return count


def checked_directory(value: str, *, must_exist: bool = True) -> Path:
    """Resolve a user-selected directory without silently following junctions or links."""
    value = value.strip().strip('"').strip()
    if not value or len(value) > 2000 or any(ord(c) < 32 for c in value):
        raise PathError("请填写有效的文件夹绝对路径")
    path = Path(value).expanduser()
    if not path.is_absolute():
        raise PathError("文件夹位置必须是绝对路径")
    for part in (path, *path.parents):
        if part.is_symlink() or getattr(part, "is_junction", lambda: False)():
            raise PathError("请选择实际文件夹，不支持符号链接或目录联接")
    path = path.resolve()
    if path.exists() and not path.is_dir():
        raise PathError("所选位置不是文件夹")
    if must_exist and not path.is_dir():
        raise PathError("工程文件夹不存在或已移动，请恢复原位置后重试")
    return path


def safe_join(root: Path, relative: str) -> Path:
    """Resolve a model-supplied relative path, refusing anything that escapes root."""
    relative = (relative or "").replace("\\", "/").lstrip("/")
    if relative.startswith("res://"):
        relative = relative[len("res://"):]
    target = (root / relative).resolve()
    if target != root.resolve() and root.resolve() not in target.parents:
        raise PathError(f"路径越界：{relative}")
    return target


def _rename_with_retry(source: Path, target: Path, *, replace: bool = False) -> None:
    # An indexer can briefly hold a Windows file or directory without delete sharing.
    rename = os.replace if replace else os.rename
    for attempt in range(5):
        try:
            rename(source, target)
            return
        except PermissionError as error:
            if getattr(error, "winerror", None) not in {5, 32, 33} or attempt == 4:
                raise
            time.sleep(.02 * (2 ** attempt))


def _atomic_write(path: Path, content: bytes) -> None:
    """Publish a complete file; unique temporary paths also protect concurrent JSON saves."""
    path = filesystem_path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    tmp = Path(name)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        _rename_with_retry(tmp, path, replace=True)
    finally:
        tmp.unlink(missing_ok=True)


def _write_json(path: Path, data) -> None:
    _atomic_write(path, json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8"))


def write_archive(root: Path, destination: Path, *, exclude: tuple[str, ...] = (), source_subtree: Path | None = None) -> int:
    """Package ordinary files only, excluding engine caches and the archive itself."""
    root, destination = filesystem_path(root), filesystem_path(destination)
    sources = [root]
    if source_subtree is not None:
        subtree = filesystem_path(source_subtree)
        parts = subtree.relative_to(root).parts
        if any(part.lower() in VCS_DIRS for part in parts):
            raise PathError("版本库元数据不能作为工程源码目录")
        if any(part in IGNORED_DIRS for part in parts):
            sources.append(subtree)
    count = 0
    with zipfile.ZipFile(destination, "w", zipfile.ZIP_DEFLATED) as archive:
        for directory, dirs, files in chain.from_iterable(os.walk(source, followlinks=False) for source in sources):
            folder = Path(directory)
            dirs[:] = sorted(name for name in dirs if name not in IGNORED_DIRS
                             and not (folder / name).is_symlink()
                             and not getattr(folder / name, "is_junction", lambda: False)())
            for name in sorted(files):
                if name in VCS_DIRS or name in exclude or Path(name).suffix.lower() in exclude:
                    continue
                path = folder / name
                if path.is_symlink() or not path.is_file() or path.resolve() == destination.resolve():
                    continue
                relative = path.relative_to(root).as_posix()
                archive.write(safe_join(root, relative), relative)
                count += 1
    return count


class Storage:
    def __init__(self, root: Path):
        self.root = root / "projects"
        self.root.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._game_override = ContextVar("run_game_directory", default=None)
        self._reserved_writes = ContextVar("other_task_files", default=None)
        self._event_cursors: dict[str, int] = {}
        self._stat_hash_cache: dict[str, tuple[int, int, str]] = {}
        from .run_index import RunIndex
        self.run_index = RunIndex(self)
        from .history import ProjectHistory
        self.history = ProjectHistory(self)
        from .project_memory import ProjectMemory
        self.memory = ProjectMemory(self)
        from .project_baselines import ProjectBaselines
        self.baselines = ProjectBaselines(self)
        from .conversations import ProjectConversations
        self.conversations = ProjectConversations(self)

    # ---- projects -------------------------------------------------------------------------------
    def project_dir(self, pid: str) -> Path:
        if not re.fullmatch(r"prj_[A-Za-z0-9_]+", pid):
            raise KeyError(pid)
        return self.root / pid

    def game_dir(self, pid: str) -> Path:
        active = self._game_override.get()
        if active and active[0] == pid:
            return active[1]
        return self.published_game_dir(pid)

    @contextmanager
    def use_game_dir(self, pid: str, directory: Path):
        """Route this task and its child workers to the same candidate directory."""
        token = self._game_override.set((pid, directory))
        try:
            yield
        finally:
            self._game_override.reset(token)

    @contextmanager
    def protect_task_files(self, pid: str, reserved: dict[str, str]):
        """Keep an independent worker's declared paths out of this worker's file tools."""
        token = self._reserved_writes.set((pid, reserved))
        try:
            yield
        finally:
            self._reserved_writes.reset(token)

    def run_host_path(self, pid: str, path: Path) -> Path:
        """Resolve explicit project paths from a tool against its working copy as well."""
        active = self._game_override.get()
        if active and active[0] == pid:
            live = self.published_game_dir(pid)
            if path.is_relative_to(live):
                return safe_join(active[1], path.relative_to(live).as_posix())
        return path

    def published_game_dir(self, pid: str) -> Path:
        project = self.get_project(pid)
        if project.get("workspace_path"):
            # Never recreate a missing external drive/folder as an empty project.
            return checked_directory(project["workspace_path"])
        path = safe_join(self.project_dir(pid), "game")
        path.mkdir(parents=True, exist_ok=True)
        return path

    def _check_workspace_location(self, path: Path) -> None:
        data_root = self.root.parent.resolve()
        if path == Path(path.anchor) or path == Path.home().resolve():
            raise PathError("请选择独立的游戏工程文件夹")
        if path.is_relative_to(data_root) or data_root.is_relative_to(path):
            raise PathError("自选工程目录不能包含或位于若境内部数据目录中")
        for project in self.list_projects():
            registered = Path(project["directory"]).resolve()
            if path.is_relative_to(registered) or registered.is_relative_to(path):
                raise PathError(f"所选目录与已有项目「{project['name']}」重叠，请直接打开已有项目")

    def create_project(self, name: str, engine: str, dimension: str, description: str = "", quality: str = "high", *,
                       parent_directory: str = "", source_directory: str = "", creation_stage: str | None = None,
                       validation_brief: dict | None = None) -> dict:
        with self._lock:
            project = self.prepare_project(name, engine, dimension, description, quality,
                parent_directory=parent_directory, source_directory=source_directory,
                creation_stage=creation_stage, validation_brief=validation_brief)
            return self.materialize_project(project)

    def prepare_project(self, name: str, engine: str, dimension: str, description: str = "", quality: str = "high", *,
                        parent_directory: str = "", source_directory: str = "", creation_stage: str | None = None,
                        validation_brief: dict | None = None) -> dict:
        """Choose a stable identity and location before creating any resource."""
        if quality not in PROFILES:
            raise ValueError("未知制作质量")
        from .iteration import STAGES, ValidationBrief
        if creation_stage is not None and creation_stage not in STAGES:
            raise ValueError("请选择有效的创作阶段")
        brief = ValidationBrief.model_validate(validation_brief).model_dump() if validation_brief is not None else None
        with self._lock:
            workspace = None
            if source_directory:
                workspace = checked_directory(source_directory)
                self._check_workspace_location(workspace)
                markers = {"web": ("index.html",), "godot": ("project.godot",), "unity": ("Assets", "ProjectSettings"),
                           "cocos": ("package.json",), "aot": ("Cargo.toml", "src/lib.rs", "src/main.rs", "web/index.html"),
                           "wechat": ("project.config.json",), "android": ("app/src/main/AndroidManifest.xml",)}
                valid = any(workspace.glob("*.uproject")) if engine == "unreal" else all(
                    (workspace / marker).exists() for marker in markers.get(engine, ()))
                if engine == "dsl" and not any(entry.name.endswith((".rj", ".rj.ts")) and not entry.is_symlink()
                                               and entry.is_file() for entry in workspace.iterdir()):
                    raise PathError("所选目录缺少 .rj 或 .rj.ts 源文件，请选择已有 DSL 工程的根目录；空目录请使用新建项目")
                if engine == "android":
                    valid = valid and any((workspace / marker).is_file() for marker in ("settings.gradle", "settings.gradle.kts"))
                if not valid:
                    raise PathError("所选目录缺少该引擎的工程入口，请选择工程根目录并核对引擎")
            elif parent_directory:
                parent = checked_directory(parent_directory, must_exist=False)
                slug = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .")[:80] or "game"
                if re.fullmatch(r"(?i:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\..*)?", slug):
                    slug = "game-" + slug
                for suffix in range(1000):
                    workspace = parent / (slug if not suffix else f"{slug}-{suffix + 1}")
                    if workspace.exists():
                        continue
                    self._check_workspace_location(workspace)
                    break
                else:
                    raise PathError("同名工程文件夹过多，请更换名称或保存位置")
            pid = new_id("prj")
            project = dict(id=pid, name=name, engine=engine, dimension=dimension, description=description, quality=quality,
                           created_at=now(), updated_at=now(), preview_url=None, workspace_path=str(workspace) if workspace else None,
                           source="existing" if source_directory else "created")
            if creation_stage is not None:
                project["creation_stage"] = creation_stage
            if brief is not None:
                project["validation_brief"] = brief
            return project

    def materialize_project(self, project: dict, *, request_key: str | None = None, resume: bool = False) -> dict:
        """Finish a reserved project; an ambiguous external directory is never adopted."""
        with self._lock:
            pid = project["id"]
            directory = self.project_dir(pid)
            if directory.is_symlink() or getattr(directory, "is_junction", lambda: False)():
                raise FileConflictError("项目目录为链接，已停止初始化")
            marker = directory / ".creation-request.json"
            owner = dict(request_key=request_key, workspace_ready=False)
            if resume:
                try:
                    owner = json.loads(marker.read_text("utf-8"))
                except (OSError, ValueError) as error:
                    raise FileConflictError("项目初始化状态无法确认，请检查原项目，不会另建副本") from error
                if (not request_key or owner.get("request_key") != request_key
                        or type(owner.get("workspace_ready")) is not bool):
                    raise FileConflictError("项目目录不属于该创建请求，已停止恢复")
            else:
                directory.mkdir(parents=True, exist_ok=False)
                if request_key:
                    _write_json(marker, owner)
            workspace = project.get("workspace_path")
            if workspace:
                location = checked_directory(workspace, must_exist=False)
                if project.get("source") == "created" and not owner["workspace_ready"]:
                    self._check_workspace_location(location)
                    if location.exists():
                        raise FileConflictError("预留工程目录已存在，无法确认创建结果；请检查原目录")
                    location.parent.mkdir(parents=True, exist_ok=True)
                    location.mkdir()
                    owner["workspace_ready"] = True
                    if request_key:
                        _write_json(marker, owner)
                else:
                    checked_directory(workspace)
            for sub in ("assets/images", "assets/models", "runs", *(() if workspace else ("game",))):
                (directory / sub).mkdir(parents=True, exist_ok=True)
            from .workspaces import initial_workspace
            # Publish project.json last. A visible project always has its initial indexes.
            for filename, value in (("assets.json", []), ("workspace.json", initial_workspace())):
                if not (directory / filename).exists():
                    _write_json(directory / filename, value)
            _write_json(directory / "project.json", project)
            return self.get_project(pid)

    def _project_location(self, project: dict) -> dict:
        return {**project, "directory": project.get("workspace_path") or str((self.project_dir(project["id"]) / "game").resolve())}

    def list_projects(self) -> list[dict]:
        projects = []
        for path in self.root.glob("prj_*/project.json"):
            try:
                projects.append(self._project_location(json.loads(path.read_text("utf-8"))))
            except (OSError, json.JSONDecodeError):
                continue
        return sorted(projects, key=lambda p: p["updated_at"], reverse=True)

    def get_project(self, pid: str) -> dict:
        path = self.project_dir(pid) / "project.json"
        if not path.is_file():
            raise KeyError(pid)
        return self._project_location(json.loads(path.read_text("utf-8")))

    def update_project(self, pid: str, **fields) -> dict:
        with self._lock:
            project = self.get_project(pid)
            project.update(fields, updated_at=now())
            _write_json(self.project_dir(pid) / "project.json", project)
            return project

    @staticmethod
    def _component_files(component, effect_asset_ids, previous=None):
        root = f"ruojing-components/{component['id']}/{component['version']}"
        manifest_path = f"{root}/component.json"
        manifest = json.dumps(component, ensure_ascii=False, indent=2).encode("utf-8")
        writes = [(f"{root}/{item['path']}", item["content"].encode("utf-8"), None)
                  for item in component["files"]]
        installed = {key: value for key, value in component.items() if key != "files"}
        installed.update(
            files=[{"path": path, "size": len(data)} for path, data, _ in writes],
            manifest_path=manifest_path, package_sha256=content_revision(manifest),
            effect_asset_ids=list(dict.fromkeys(effect_asset_ids)),
            installed_at=previous.get("installed_at") if previous and previous.get("version") == component["version"] else now(),
        )
        return installed, [*writes, (manifest_path, manifest, None)]

    def install_starter_components(self, pid, revision, packages, bindings):
        """Publish a fresh project's built-ins, entry links and bindings as one checked batch."""
        with self._lock:
            project = self.get_project(pid)
            if (project.get("game_components") or self.game_revision(pid) != revision
                    or self.game_dir(pid) != self.published_game_dir(pid)):
                raise FileConflictError("组件准备期间工程已发生变化")
            components, writes = [], list(bindings)
            for package in packages:
                item, files = self._component_files(package, [])
                components.append(item)
                writes.extend(files)
            restore = [(path, self.read_game_bytes_snapshot(pid, path)[0], content_revision(data))
                       for path, data, previous in writes if previous is not None]
            remove = [(path, content_revision(data)) for path, data, previous in writes if previous is None]
            self.apply_game_changes(pid, writes, [])
            try:
                self.update_project(pid, game_components=components)
            except OSError:
                # Only restore bytes still matching this installation.
                self.apply_game_changes(pid, restore, remove)
                raise

    def install_game_component(self, pid: str, component: dict, effect_asset_ids: list[str]) -> tuple[dict, list[dict]]:
        """Install immutable component source files and atomically register the project reference."""
        with self._lock:
            project = self.get_project(pid)
            identity = component["id"]
            version = component["version"]
            previous = next((item for item in project.get("game_components", []) if item.get("id") == identity), None)
            installed, writes = self._component_files(component, effect_asset_ids, previous)
            same_version = previous and previous.get("version") == version
            if same_version and previous.get("package_sha256") != installed["package_sha256"]:
                raise FileConflictError("同一组件版本的清单内容已变化，请发布新版本后再安装")
            if same_version:
                missing_writes = []
                for relative, content, expected in writes:
                    try:
                        self.read_game_bytes_snapshot(pid, relative)
                    except FileNotFoundError:
                        missing_writes.append((relative, content, expected))
                self.apply_game_changes(pid, missing_writes, [], allow_identical=True)
            else:
                self.apply_game_changes(pid, writes, [], allow_identical=True)

            components = [item for item in project.get("game_components", []) if item.get("id") != identity]
            components.append(installed)
            project.update(game_components=components, updated_at=now())
            _write_json(self.project_dir(pid) / "project.json", project)
            return installed, components

    def remove_game_component(self, pid: str, identity: str) -> list[dict]:
        """Remove the project reference while preserving source files for review and recovery."""
        with self._lock:
            project = self.get_project(pid)
            components = project.get("game_components", [])
            remaining = [item for item in components if item.get("id") != identity]
            if len(remaining) == len(components):
                raise KeyError(identity)
            dependents = [item.get("name", item.get("id", "组件")) for item in remaining
                          if identity in item.get("dependencies", [])]
            if dependents:
                raise ValueError("仍有组件依赖此组件：" + "、".join(dependents))
            project.update(game_components=remaining, updated_at=now())
            _write_json(self.project_dir(pid) / "project.json", project)
            return remaining

    def delete_project(self, pid: str) -> None:
        directory = self.project_dir(pid)
        if not (directory / "project.json").is_file():
            raise KeyError(pid)
        if directory.is_symlink() or getattr(directory, "is_junction", lambda: False)() or directory.resolve().parent != self.root.resolve():
            raise PathError("项目数据目录无效，已停止删除")
        # External source is never underneath this metadata directory and is retained.
        shutil.rmtree(directory)
        self.run_index.ready = False

    def discard_project_copy(self, project, parent_directory):
        """Remove a failed copy, including its newly allocated external workspace."""
        self.delete_project(project["id"])
        if project.get("workspace_path") and project.get("source") == "created" and parent_directory:
            directory = Path(project["workspace_path"])
            if (directory.resolve().parent == Path(parent_directory).resolve()
                    and not directory.is_symlink() and not getattr(directory, "is_junction", lambda: False)()):
                shutil.rmtree(filesystem_path(directory))

    # ---- assets ---------------------------------------------------------------------------------
    def url(self, pid: str, path: Path | None) -> str | None:
        if path is None:
            return None
        resolved = path.resolve()
        game = self.game_dir(pid).resolve()
        relative = "game/" + resolved.relative_to(game).as_posix() if resolved.is_relative_to(game) else resolved.relative_to(self.project_dir(pid).resolve()).as_posix()
        return f"/files/{pid}/" + relative

    def list_assets(self, pid: str) -> list[dict]:
        path = self.project_dir(pid) / "assets.json"
        return json.loads(path.read_text("utf-8")) if path.is_file() else []

    def get_asset(self, pid: str, asset_id: str) -> dict:
        for asset in self.list_assets(pid):
            if asset["id"] == asset_id:
                return asset
        raise KeyError(asset_id)

    def asset_path(self, pid: str, asset: dict) -> Path:
        return safe_join(self.project_dir(pid), asset["path"])

    def add_asset(self, pid: str, kind: str, path: Path, *, name: str, source: str, prompt: str = "",
                  preview: Path | None = None, meta: dict | None = None,
                  identity: str | None = None, created_at: str | None = None) -> dict:
        directory = self.project_dir(pid)
        asset = dict(id=identity or new_id("ast"), kind=kind, name=name,
                     path=path.resolve().relative_to(directory.resolve()).as_posix(),
                     url=self.url(pid, path), preview_url=self.url(pid, preview), source=source, prompt=prompt,
                     meta=meta or {}, created_at=created_at or now())
        with self._lock:
            assets = self.list_assets(pid)
            existing = next((item for item in assets if item["id"] == asset["id"]), None)
            if existing is not None:
                if existing != asset:
                    raise FileConflictError("资产标识已用于不同内容，已停止登记")
                return existing
            assets.insert(0, asset)
            _write_json(directory / "assets.json", assets)
        self.update_project(pid)
        return asset

    def update_asset_meta(self, pid: str, asset_id: str, meta: dict) -> dict:
        """Merge provenance without overwriting concurrent asset registrations."""
        with self._lock:
            assets = self.list_assets(pid)
            asset = next((item for item in assets if item["id"] == asset_id), None)
            if asset is None:
                raise KeyError(asset_id)
            asset["meta"] = {**asset.get("meta", {}), **meta}
            _write_json(self.project_dir(pid) / "assets.json", assets)
            return asset

    def new_asset_path(self, pid: str, kind: str, suffix: str, stem: str = "") -> Path:
        folder = {"image": "images", "model": "models", "video": "videos"}.get(kind, "files")
        directory = self.project_dir(pid) / "assets" / folder
        directory.mkdir(parents=True, exist_ok=True)
        slug = "".join(c for c in stem.lower().replace(" ", "_") if c.isalnum() or c == "_")[:32]
        return directory / f"{slug + '_' if slug else ''}{uuid.uuid4().hex[:8]}{suffix}"

    # ---- game files -----------------------------------------------------------------------------
    def file_tree(self, pid: str) -> list[dict]:
        root = filesystem_path(self.game_dir(pid))
        dsl = self.get_project(pid).get("engine") == "dsl"

        def walk(directory: Path) -> list[dict]:
            nodes = []
            for entry in sorted(directory.iterdir(), key=lambda p: (p.is_file(), p.name.lower())):
                if entry.name in VCS_DIRS:
                    continue
                if entry.is_symlink() or getattr(entry, "is_junction", lambda: False)():
                    continue
                rel = entry.relative_to(root).as_posix()
                if entry.is_dir():
                    if entry.name not in IGNORED_DIRS or dsl and rel.startswith(("assets/", "export/web/")):
                        nodes.append(dict(path=rel, name=entry.name, type="dir", children=walk(entry)))
                else:
                    nodes.append(dict(path=rel, name=entry.name, type="file", size=entry.stat().st_size))
            return nodes

        return walk(root)

    def list_game_files(self, pid: str) -> list[str]:
        def flatten(nodes):
            for node in nodes:
                if node["type"] == "dir":
                    yield from flatten(node["children"])
                else:
                    yield node["path"]
        return sorted(flatten(self.file_tree(pid)))

    def export_game(self, pid: str, destination: Path) -> None:
        """Export portable source files without engine caches or linked external content."""
        with self._lock:
            write_archive(self.game_dir(pid), destination)

    def read_game_file(self, pid: str, relative: str, limit: int = 200_000) -> str:
        return self.read_game_file_snapshot(pid, relative, limit)[0]

    def project_instructions(self, pid: str, name: str = "AGENTS.md") -> dict | None:
        """Snapshot an unlinked UTF-8 rules file inside the selected game tree."""
        try:
            with self._lock:
                root = self.game_dir(pid).resolve()
                relative = Path(name)
                if (relative.is_absolute() or relative.drive or relative.name != "AGENTS.md"
                        or ".." in relative.parts or any(part in IGNORED_DIRS for part in relative.parts)):
                    return None
                target = root
                for part in relative.parts:
                    target /= part
                    entry = filesystem_path(target)
                    if entry.is_symlink() or getattr(entry, "is_junction", lambda: False)():
                        return None
                path = filesystem_path(safe_join(root, name))
                if not path.is_file():
                    return None
                # Validate and hash the whole file, retaining only the catalogued prefix.
                decoder = codecs.getincrementaldecoder("utf-8-sig")()
                content = ""
                digest = hashlib.sha256()
                with path.open("rb") as stream:
                    for block in iter(lambda: stream.read(65536), b""):
                        digest.update(block)
                        chunk = decoder.decode(block)
                        if "\x00" in chunk:
                            return None
                        content += chunk[:PROJECT_RULES_LIMIT + 1 - len(content)]
                    decoder.decode(b"", final=True)
                revision = digest.hexdigest()
        except (OSError, PathError, UnicodeDecodeError):
            return None
        if not content.strip():
            return None
        source = f"{name} · SHA-256 {revision}"
        if len(content) > PROJECT_RULES_LIMIT:
            source += f"（已收录前 {PROJECT_RULES_LIMIT} 字）"
        # Equal bodies in sibling directories still have distinct applicability and provenance.
        identity = revision if name == "AGENTS.md" else hashlib.sha256(f"{name}\0{revision}".encode()).hexdigest()
        return dict(id=f"agents_{identity}", version=1, title=name, source=source, content=content[:PROJECT_RULES_LIMIT],
                    source_revision=revision, roles=[], engines=[], tags=["工程规则"], project_id=pid, status="published")

    def game_file_key(self, pid: str, relative: str) -> str:
        """Use one revision entry for res://, slash, relative and Windows case aliases."""
        return os.path.normcase(str(safe_join(self.game_dir(pid), relative)))

    def read_game_bytes_snapshot(self, pid: str, relative: str) -> tuple[bytes, str]:
        with self._lock:
            target = safe_join(self.game_dir(pid), relative)
            path = filesystem_path(target)
            if not path.is_file():
                raise FileNotFoundError(relative)
            stat = path.stat()
            data = path.read_bytes()
            digest = content_revision(data)
            self._stat_hash_cache[os.path.normcase(str(target))] = (stat.st_mtime_ns, stat.st_size, digest)
            return data, digest

    def game_file_digest(self, pid: str, relative: str, *, verify_content=False) -> tuple[str, int]:
        """Use the stat cache for browsing, but rehash bytes at evidence boundaries."""
        with self._lock:
            target = safe_join(self.game_dir(pid), relative)
            path = filesystem_path(target)
            if not path.is_file():
                raise FileNotFoundError(relative)
            stat = path.stat()
            cache_key = os.path.normcase(str(target))
            cached = self._stat_hash_cache.get(cache_key)
            if not verify_content and cached and cached[0] == stat.st_mtime_ns and cached[1] == stat.st_size:
                return cached[2], stat.st_size
            with path.open("rb") as stream:
                stat = os.fstat(stream.fileno())
                digest = hashlib.file_digest(stream, "sha256").hexdigest()
                current = path.stat()
                if (not os.path.samestat(stat, current) or stat.st_mtime_ns != current.st_mtime_ns
                        or stat.st_size != current.st_size):
                    raise FileConflictError(f"文件 {relative} 在核对内容期间改变，请重新读取")
            self._stat_hash_cache[cache_key] = (stat.st_mtime_ns, stat.st_size, digest)
            return digest, stat.st_size

    def read_game_file_page(self, pid: str, relative: str, offset: int, limit: int) -> tuple[list[str] | None, int, str]:
        """Return the requested lines, total line count and fresh digest; for binaries return None and byte size."""
        with self._lock:
            target = safe_join(self.game_dir(pid), relative)
            path = filesystem_path(target)
            if not path.is_file():
                raise FileNotFoundError(relative)
            with path.open("rb") as stream:
                stat = os.fstat(stream.fileno())
                if target.suffix.lower() in TEXT_SUFFIXES:
                    page = []
                    digest = hashlib.sha256()
                    count = scan_text_lines(stream, stat.st_size, lambda _, line: page.append(line),
                                            offset=offset, limit=limit, digest=digest)
                    revision = digest.hexdigest()
                else:
                    page, count = None, stat.st_size
                    revision = hashlib.file_digest(stream, "sha256").hexdigest()
                current = path.stat()
                if (not os.path.samestat(stat, current) or stat.st_mtime_ns != current.st_mtime_ns
                        or stat.st_size != current.st_size):
                    raise FileConflictError(f"文件 {relative} 在读取期间改变，请重新读取")
            self._stat_hash_cache[os.path.normcase(str(target))] = (stat.st_mtime_ns, stat.st_size, revision)
            return page, count, revision

    def read_game_file_snapshot(self, pid: str, relative: str, limit: int = 200_000) -> tuple[str, str]:
        path = safe_join(self.game_dir(pid), relative)
        if path.suffix.lower() not in TEXT_SUFFIXES:
            raise PathError(f"不是文本文件：{relative}")
        data, revision = self.read_game_bytes_snapshot(pid, relative)
        text = data.decode("utf-8", errors="replace").replace("\r\n", "\n").replace("\r", "\n")
        return text[:limit], revision

    def write_game_file(self, pid: str, relative: str, content: str, *,
                        expected_revision: str | None | object = _ANY_REVISION) -> Path:
        return self.write_game_bytes(pid, relative, content.encode("utf-8"), expected_revision=expected_revision)

    def write_game_bytes(self, pid: str, relative: str, content: bytes, *,
                         expected_revision: str | None | object = _ANY_REVISION,
                         allow_identical: bool = False) -> Path:
        """None means create-only; a digest means compare-and-swap. Omission keeps API compatibility."""
        with self._lock:
            path = self._writable_game_path(pid, relative)
            io_path = filesystem_path(path)
            current = io_path.read_bytes() if io_path.is_file() else None
            if allow_identical and current == content:
                return path
            self._check_revision(relative, current, expected_revision)
            _atomic_write(path, content)
            stat = io_path.stat()
            self._stat_hash_cache[os.path.normcase(str(path))] = (stat.st_mtime_ns, len(content), content_revision(content))
            rel_posix = path.relative_to(self.game_dir(pid).resolve()).as_posix()
            notify_game_change(pid, rel_posix, current, content)
            self._notify_symbol_index(pid, rel_posix, deleted=False)
            return path

    def write_game_files(self, pid: str, files: list[tuple[str, bytes, str | None]], *,
                         allow_identical: bool = False) -> None:
        """一组文件（如精灵图与帧信息）全部通过版本检查后才写入，避免只写了一半。"""
        self.apply_game_changes(pid, files, [], allow_identical=allow_identical)

    def apply_game_changes(self, pid: str, writes: list[tuple[str, bytes, str | None]],
                           deletes: list[tuple[str, str]], *, allow_identical: bool = False,
                           allow_dsl_export: bool = False) -> None:
        """先对全部写入/删除做版本检查，再逐个执行；中途出错（如 Windows 上文件被占用）时把已改动的文件
        恢复为原内容、删掉新建的文件，再抛出原错误。回滚本身也失败时抛出 OSError 并列出未能恢复的文件。"""
        with self._lock:
            pending: list[tuple[str, Path, Path, bytes | None, bytes | None]] = []
            for relative, content, expected in writes:
                path = self._writable_game_path(pid, relative, allow_dsl_export=allow_dsl_export)
                io_path = filesystem_path(path)
                current = io_path.read_bytes() if io_path.is_file() else None
                if allow_identical and current == content:
                    continue
                self._check_revision(relative, current, expected)
                pending.append((relative, path, io_path, current, content))
            for relative, expected in deletes:
                path = self._writable_game_path(pid, relative, allow_dsl_export=allow_dsl_export)
                io_path = filesystem_path(path)
                current = io_path.read_bytes() if io_path.is_file() else None
                self._check_revision(relative, current, expected)
                if current is None:
                    raise FileNotFoundError(relative)
                pending.append((relative, path, io_path, current, None))
            done = []
            try:
                for item in pending:
                    _, path, io_path, _, content = item
                    if content is None:
                        io_path.unlink()
                        self._stat_hash_cache.pop(os.path.normcase(str(path)), None)
                    else:
                        _atomic_write(path, content)
                        stat = io_path.stat()
                        self._stat_hash_cache[os.path.normcase(str(path))] = (stat.st_mtime_ns, len(content),
                                                                              content_revision(content))
                    done.append(item)
            except BaseException as error:
                failed = []
                for relative, path, io_path, original, _ in reversed(done):
                    self._stat_hash_cache.pop(os.path.normcase(str(path)), None)
                    try:
                        if original is None:
                            io_path.unlink(missing_ok=True)
                        else:
                            _atomic_write(path, original)
                    except OSError:
                        failed.append(relative)
                if failed:
                    for relative, path, io_path, original, _ in done:
                        if relative in failed:
                            try:
                                notify_game_change(pid, path.relative_to(self.game_dir(pid).resolve()).as_posix(),
                                                   original, io_path.read_bytes() if io_path.is_file() else None)
                            except OSError:
                                pass  # Preserve the original rollback failure when the file is unreadable.
                    raise OSError(f"批量修改中途失败，且以下文件未能恢复原内容：{'、'.join(reversed(failed))}") from error
                raise
            for _, path, _, original, content in done:
                rel_posix = path.relative_to(self.game_dir(pid).resolve()).as_posix()
                notify_game_change(pid, rel_posix, original, content)
                self._notify_symbol_index(pid, rel_posix, deleted=content is None)

    @staticmethod
    def _check_revision(relative: str, current: bytes | None, expected: str | None | object) -> None:
        if expected is _ANY_REVISION:
            return
        actual = content_revision(current) if current is not None else None
        if actual != expected:
            if expected is None:
                raise FileConflictError(f"文件已存在：{relative}。请先 read_file 读取当前版本再修改；资产可改用新的目标路径。")
            raise FileConflictError(f"文件版本冲突：{relative} 在上次读取后已改变或删除。请重新 read_file 并合并最新内容后重试。")

    def _writable_game_path(self, pid: str, relative: str, *, allow_dsl_export: bool = False) -> Path:
        """版本库元数据不可由创作流程改写：写入 .git/hooks 等于下次 git 操作时执行任意代码。
        DSL 工程的 export/ 是 rjc 生成物——工具必须改 .rj 源而不是编译产物。"""
        root = self.game_dir(pid)
        path = safe_join(root, relative)
        parts = path.relative_to(root.resolve()).parts
        reserved = self._reserved_writes.get()
        if reserved and reserved[0] == pid and (owner := reserved[1].get(os.path.normcase(str(path)))):
            raise FileConflictError(f"文件 {relative} 由并行任务 {owner} 负责，请通过团队笔记交接改动。")
        if any(part.lower() in VCS_DIRS for part in parts):
            raise PathError(f"不能修改版本库元数据：{relative}")
        if not allow_dsl_export and parts and parts[0].lower() == "export" and self.get_project(pid).get("engine") == "dsl":
            raise PathError(f"export/ 是 DSL 编译产物，不能手改：{relative}。请修改 .rj 源后重新编译（engine_run/engine_validate）。")
        return path

    def delete_game_file(self, pid: str, relative: str, *, expected_revision: str | None) -> None:
        with self._lock:
            target = self._writable_game_path(pid, relative)
            path = filesystem_path(target)
            current = path.read_bytes() if path.is_file() else None
            self._check_revision(relative, current, expected_revision)
            if current is None:
                raise FileNotFoundError(relative)
            path.unlink()
            self._stat_hash_cache.pop(os.path.normcase(str(target)), None)
            rel_posix = target.relative_to(self.game_dir(pid).resolve()).as_posix()
            notify_game_change(pid, rel_posix, current, None)
            self._notify_symbol_index(pid, rel_posix, deleted=True)

    def _notify_symbol_index(self, pid: str, relative: str, *, deleted: bool) -> None:
        try:
            from .code_view import notify_file_event
            notify_file_event(self.game_dir(pid), relative, kind="deleted" if deleted else "modified")
        except Exception:
            pass

    def revision_files(self, pid: str, *, authoring_only: bool) -> list[str]:
        files = self.list_game_files(pid)
        if self.get_project(pid).get("engine") != "dsl":
            return files
        return [name for name in files if not name.lower().startswith("export/") or
                (not authoring_only and name.lower().startswith("export/web/"))]

    def _source_digest(self, pid: str, *, authoring_only: bool = False, replacements=None, verify_content=False):
        """Hash the portable file manifest; callers hold the storage lock."""
        digest = hashlib.sha256()
        files = self.revision_files(pid, authoring_only=authoring_only)
        for relative in files:
            digest.update(relative.encode("utf-8") + b"\0")
            if replacements and relative in replacements:
                file_hash = content_revision(replacements[relative])
            else:
                try:
                    file_hash, _ = self.game_file_digest(pid, relative, verify_content=verify_content)
                except FileNotFoundError:
                    if verify_content:
                        raise FileConflictError(f"核对版本时文件 {relative} 已移除，请刷新。") from None
                    raise
            digest.update(bytes.fromhex(file_hash))
        if verify_content and files != self.revision_files(pid, authoring_only=authoring_only):
            raise FileConflictError("核对版本期间工程文件列表已变化，请刷新。")
        return digest

    def source_revision(self, pid: str, *, replacements=None) -> str:
        """Identity of saved source bytes, independent of live asset provenance."""
        with self._lock:
            return self._source_digest(pid, authoring_only=True, replacements=replacements).hexdigest()

    def game_revision(self, pid: str, *, verify_content=False) -> str:
        """QA evidence identity: source bytes plus observed model-import provenance.

        Keep this algorithm stable: existing evidence and optimistic-lock tokens use it.
        Projects without active import receipts retain their source revision.
        """
        from .asset_lineage import revision_bytes
        with self._lock:
            digest = self._source_digest(pid, verify_content=verify_content)
            lineage = revision_bytes(self, pid)
            if lineage:
                digest.update(b"\0ruojing-model-imports-v1\0" + lineage)
            return digest.hexdigest()

    # ---- runs -----------------------------------------------------------------------------------
    def _events_log_path(self, pid: str, rid: str) -> Path:
        return filesystem_path(self.project_dir(pid) / "runs" / f"{rid}.events.jsonl")

    @staticmethod
    def _reverse_lines(stream):
        remaining = stream.seek(0, os.SEEK_END)
        pending = b""
        while remaining:
            size = min(65536, remaining)
            remaining -= size
            stream.seek(remaining)
            lines = (stream.read(size) + pending).split(b"\n")
            pending = lines[0]
            yield from reversed(lines[1:])
        if pending:
            yield pending

    def iter_run_events(self, pid: str, rid: str, *, reverse: bool = False):
        log_path = self._events_log_path(pid, rid)
        if not log_path.is_file():
            return
        try:
            with log_path.open("rb") as stream:
                lines = (self._reverse_lines(stream) if reverse else
                         (raw for _, raw in event_log_lines(stream, os.fstat(stream.fileno()).st_size)))
                for raw in lines:
                    # 逐行容错：崩溃时写了一半的行只丢弃这一行，不影响之后追加的事件。
                    try:
                        event = json.loads(raw.decode("utf-8"))
                    except (UnicodeDecodeError, json.JSONDecodeError):
                        continue
                    if isinstance(event, dict):
                        yield event
        except OSError:
            pass

    def _read_events_log(self, pid: str, rid: str, *, limit: int | None = None) -> list[dict]:
        if limit is None:
            return list(self.iter_run_events(pid, rid))
        return list(reversed(list(islice(self.iter_run_events(pid, rid, reverse=True), limit))))

    def run_event_page(self, run: dict, live, *, before_seq=None, limit=500):
        pid, rid = run["project_id"], run["id"]

        def eligible(events):
            seen = set()
            for event in events:
                if not isinstance(event, dict):
                    continue
                seq = event.get("seq")
                if (type(seq) is not int or seq < 0 or seq in seen or (before_seq is not None and seq >= before_seq)
                        or event.get("project_id", pid) != pid or event.get("run_id", rid) != rid):
                    continue
                seen.add(seq)
                yield event

        # New logs are appended in sequence order. Only imported, unordered logs need a full scan.
        try:
            rows = self.run_index.query("SELECT log_ordered FROM runs WHERE pid=? AND rid=?", (pid, rid))
        except (sqlite3.Error, OSError):
            rows = []
        disk = eligible(self.iter_run_events(pid, rid, reverse=True))
        recent = (islice(disk, limit + 1) if rows and rows[0][0]
                  else heapq.nlargest(limit + 1, disk, key=lambda e: e["seq"]))
        indexed = {event["seq"]: event for event in recent}
        for source in (run.get("events") or [], live):
            indexed.update((event["seq"], event) for event in eligible(source))
        keys = sorted(indexed)[-limit:]
        return dict(items=[indexed[key] for key in keys],
                    next_before_seq=keys[0] if len(indexed) > limit else None)

    @staticmethod
    def _ends_with_newline(path: Path) -> bool:
        with path.open("rb") as stream:
            if stream.seek(0, os.SEEK_END) == 0:
                return True
            stream.seek(-1, os.SEEK_END)
            return stream.read(1) == b"\n"

    def release_run_cache(self, rid: str) -> None:
        """The next write can recover its cursor from the persisted run index."""
        with self._lock:
            self._event_cursors.pop(rid, None)

    def save_run(self, run: dict) -> None:
        pid = run["project_id"]
        rid = run["id"]
        events = run.get("events")
        body = {k: v for k, v in run.items() if k != "events"}
        with self._lock:
            from .run_index import event_seq, log_high_water
            last_seq = self._event_cursors.get(rid)
            if last_seq is None:
                try:
                    last_seq = self.run_index.sequence(pid, rid)
                except (OSError, sqlite3.Error, ValueError):
                    self.run_index.ready = False
                    last_seq = log_high_water(self._events_log_path(pid, rid))
            if isinstance(events, list):
                log_path = self._events_log_path(pid, rid)
                log_path.parent.mkdir(parents=True, exist_ok=True)
                new_events = [e for e in events if e.get("seq", 0) > last_seq]
                if not log_path.exists() and events:
                    content = "".join(json.dumps(e, ensure_ascii=False) + "\n" for e in events)
                    _atomic_write(log_path, content.encode("utf-8"))
                    self._event_cursors[rid] = max((e.get("seq", 0) for e in events), default=0)
                elif new_events:
                    # 上次写入若中断在行中间，先补换行，避免新事件与残行拼成一行一起丢失。
                    lead = b"" if self._ends_with_newline(log_path) else b"\n"
                    content = "".join(json.dumps(e, ensure_ascii=False) + "\n" for e in new_events)
                    with log_path.open("ab") as stream:
                        stream.write(lead + content.encode("utf-8"))
                        stream.flush()
                        os.fsync(stream.fileno())
                    self._event_cursors[rid] = max((e.get("seq", 0) for e in new_events), default=last_seq)
            self._event_cursors[rid] = max(last_seq, event_seq(events or []))
            try:
                _write_json(self.project_dir(pid) / "runs" / f"{rid}.json", body)
            except OSError:
                self.run_index.ready = False
                raise
            try:
                self.run_index.saved(run, self._event_cursors[rid])
            except (OSError, sqlite3.Error, ValueError):
                # The run committed successfully; reconcile the cache on its next use.
                self.run_index.ready = False
                logging.getLogger(__name__).warning("Run index update failed; will reconcile from saved records", exc_info=True)

    def _load_run_file(self, path: Path, *, include_events: bool = True) -> dict:
        data = json.loads(path.read_text("utf-8"))
        if include_events and "events" not in data:
            pid = data.get("project_id") or path.parent.parent.name
            rid = data.get("id") or path.stem
            data["events"] = self._read_events_log(pid, rid, limit=500)
        return data

    def list_runs(self, pid: str, *, include_events: bool = True) -> list[dict]:
        """只看状态/元数据的调用方传 include_events=False，免得逐个读取事件日志。"""
        runs = []
        for path in (self.project_dir(pid) / "runs").glob("run_*.json"):
            try:
                runs.append(self._load_run_file(path, include_events=include_events))
            except (OSError, json.JSONDecodeError):
                continue
        return sorted(runs, key=lambda r: (r["created_at"], r["id"]), reverse=True)

    def recent_terminal_runs(self, pid: str, limit: int) -> tuple[list[dict], int]:
        """Full evidence for the most recent finished runs, plus the exact number omitted."""
        if limit < 1:
            raise ValueError("运行记录读取上限须为正数")
        directory = self.project_dir(pid) / "runs"
        statuses = ("completed", "failed", "incomplete")
        where = "pid=? AND status IN (?, ?, ?)"
        filters = (pid, *statuses)
        with self._lock:
            try:
                rows = self.run_index.query(
                    f"SELECT rid, created, status, (SELECT COUNT(*) FROM runs WHERE {where}) AS total FROM runs WHERE {where} "
                    "ORDER BY created DESC, rid DESC LIMIT ?", (*filters, *filters, limit))
                runs = []
                for row in rows:
                    if not re.fullmatch(r"run_[A-Za-z0-9_]+", row["rid"]):
                        raise ValueError("运行索引包含无效编号")
                    path = filesystem_path(directory / (row["rid"] + ".json"))
                    run = self._load_run_file(path, include_events=False)
                    if (run.get("id") != row["rid"] or run.get("project_id") != pid
                            or run.get("status") != row["status"] or run.get("created_at") != row["created"]):
                        raise ValueError("运行索引与文件不一致")
                    runs.append(run)
                return runs, rows[0]["total"] - len(runs) if rows else 0
            except (OSError, sqlite3.Error, ValueError):
                # The files remain authoritative when an old cache is stale or unavailable.
                self.run_index.ready = False
                runs = [run for run in self.list_runs(pid, include_events=False)
                        if run.get("project_id") == pid and run.get("status") in statuses]
                return runs[:limit], max(0, len(runs) - limit)

    def runs_page(self, pid: str, *, limit=30, cursor=None, conversation_id=None) -> dict:
        self.project_dir(pid)
        if conversation_id is not None:
            return self.conversations.page(pid, conversation_id, limit=limit, cursor=cursor)
        return self.run_index.page(pid, limit=limit, cursor=cursor)

    def active_runs(self, pid=None, *, statuses=None) -> list[dict]:
        if pid is not None:
            self.project_dir(pid)
        return self.run_index.active(pid, **({"statuses": statuses} if statuses is not None else {}))

    def has_active_runs(self, pid: str, *, statuses=None) -> bool:
        self.project_dir(pid)
        values = list(ACTIVE if statuses is None else statuses)
        placeholders = ",".join("?" for _ in values)
        return bool(self.run_index.query(f"SELECT 1 FROM runs WHERE pid=? AND status IN ({placeholders}) LIMIT 1",
                                         [pid, *values]))

    def rebuild_run_index(self) -> int:
        with self._lock:
            self._event_cursors.clear()
            return self.run_index.rebuild()

    def find_run(self, rid: str, *, include_events: bool = True) -> dict:
        if not rid.startswith("run_") or any(c not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_" for c in rid):
            raise KeyError(rid)
        try:
            rows = self.run_index.query("SELECT pid FROM runs WHERE rid=?", (rid,))
        except (OSError, sqlite3.Error):
            rows = []
        for row in rows:
            path = filesystem_path(self.project_dir(row["pid"]) / "runs" / f"{rid}.json")
            if path.is_file():
                return self._load_run_file(path, include_events=include_events)
        for path in self.root.glob(f"prj_*/runs/{rid}.json"):
            return self._load_run_file(path, include_events=include_events)
        raise KeyError(rid)

    def recover_interrupted_runs(self) -> None:
        """Legacy runs have no checkpoints. Versioned runs are recovered under Team's OS lease."""
        highest = self.run_index.high_water()
        for project in self.list_projects():
            for record in self.active_runs(project["id"], statuses=EXECUTING):
                if record.get("runtime_version") is not None:
                    continue
                run = self.find_run(record["id"])
                if run.get("runtime_version") is not None:
                    continue
                if run.get("status") not in EXECUTING:
                    continue
                stamp = now()
                reason = "核心服务已重启，本次运行中断。已生成的文件和资产已保留，请重新提交需求继续制作。"
                run.update(status="incomplete", error=reason, finished_at=stamp)
                for task in run.get("tasks", []):
                    if task.get("status") in {"pending", "running"}:
                        task.update(status="incomplete" if task["status"] == "running" else "skipped",
                                    error=reason, termination_reason="service_restarted", finished_at=stamp)
                events = run.get("events", [])
                highest += 1
                events.append(dict(seq=highest, ts=stamp,
                                   project_id=project["id"], run_id=run["id"], task_id=None, agent=None,
                                   type="run.status", data={"status": "incomplete", "error": reason}))
                run["events"] = events[-500:]
                self.save_run(run)
