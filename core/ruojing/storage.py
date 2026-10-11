"""Projects are plain folders so users (and engines) can open them directly:

    projects/<pid>/project.json   metadata
    projects/<pid>/assets.json    asset index
    projects/<pid>/assets/...     generated images, models, renders
    projects/<pid>/game/...       the engine project the experts write
    projects/<pid>/runs/<rid>.json
"""
import hashlib
import json
import os
import shutil
import tempfile
import threading
import uuid
import zipfile
from pathlib import Path

from .events import now

TEXT_SUFFIXES = {".gd", ".tscn", ".tres", ".godot", ".cfg", ".js", ".mjs", ".ts", ".html", ".css", ".json", ".md",
                 ".txt", ".cs", ".cpp", ".h", ".uproject", ".ini", ".yaml", ".yml", ".py", ".shader", ".gdshader",
                 ".glsl", ".csv", ".xml", ".svg", ".meta", ".scene", ".prefab", ".asmdef", ".unity", ".asset"}
IGNORED_DIRS = {".godot", ".import", "node_modules", "Library", "Temp", "Intermediate", "Saved", "build", "temp"}
_ANY_REVISION = object()


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


class PathError(ValueError):
    pass


class FileConflictError(ValueError):
    """An agent attempted to change a file without observing its current contents."""


def content_revision(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def safe_join(root: Path, relative: str) -> Path:
    """Resolve a model-supplied relative path, refusing anything that escapes root."""
    relative = (relative or "").replace("\\", "/").lstrip("/")
    if relative.startswith("res://"):
        relative = relative[len("res://"):]
    target = (root / relative).resolve()
    if target != root.resolve() and root.resolve() not in target.parents:
        raise PathError(f"路径越界：{relative}")
    return target


def _atomic_write(path: Path, content: bytes) -> None:
    """Publish a complete file; unique temporary paths also protect concurrent JSON saves."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    tmp = Path(name)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def _write_json(path: Path, data) -> None:
    _atomic_write(path, json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8"))


def write_archive(root: Path, destination: Path) -> int:
    """Package ordinary files only, excluding engine caches and the archive itself."""
    count = 0
    with zipfile.ZipFile(destination, "w", zipfile.ZIP_DEFLATED) as archive:
        for directory, dirs, files in os.walk(root, followlinks=False):
            folder = Path(directory)
            dirs[:] = sorted(name for name in dirs if name not in IGNORED_DIRS
                             and not (folder / name).is_symlink()
                             and not getattr(folder / name, "is_junction", lambda: False)())
            for name in sorted(files):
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
        from .history import ProjectHistory
        self.history = ProjectHistory(self)
        from .project_memory import ProjectMemory
        self.memory = ProjectMemory(self)

    # ---- projects -------------------------------------------------------------------------------
    def project_dir(self, pid: str) -> Path:
        if not pid.startswith("prj_") or "/" in pid or "\\" in pid:
            raise KeyError(pid)
        return self.root / pid

    def game_dir(self, pid: str) -> Path:
        path = safe_join(self.project_dir(pid), "game")
        path.mkdir(parents=True, exist_ok=True)
        return path

    def create_project(self, name: str, engine: str, dimension: str, description: str = "", quality: str = "high") -> dict:
        if quality not in {"high", "medium", "low"}:
            raise ValueError("制作质量须为 high、medium 或 low")
        pid = new_id("prj")
        project = dict(id=pid, name=name, engine=engine, dimension=dimension, description=description, quality=quality,
                       created_at=now(), updated_at=now(), preview_url=None)
        directory = self.project_dir(pid)
        for sub in ("assets/images", "assets/models", "game", "runs"):
            (directory / sub).mkdir(parents=True, exist_ok=True)
        _write_json(directory / "project.json", project)
        _write_json(directory / "assets.json", [])
        return project

    def list_projects(self) -> list[dict]:
        projects = []
        for path in self.root.glob("prj_*/project.json"):
            try:
                projects.append(json.loads(path.read_text("utf-8")))
            except (OSError, json.JSONDecodeError):
                continue
        return sorted(projects, key=lambda p: p["updated_at"], reverse=True)

    def get_project(self, pid: str) -> dict:
        path = self.project_dir(pid) / "project.json"
        if not path.is_file():
            raise KeyError(pid)
        return json.loads(path.read_text("utf-8"))

    def update_project(self, pid: str, **fields) -> dict:
        with self._lock:
            project = self.get_project(pid)
            project.update(fields, updated_at=now())
            _write_json(self.project_dir(pid) / "project.json", project)
            return project

    def delete_project(self, pid: str) -> None:
        directory = self.project_dir(pid)
        if not (directory / "project.json").is_file():
            raise KeyError(pid)
        shutil.rmtree(directory)

    # ---- assets ---------------------------------------------------------------------------------
    def url(self, pid: str, path: Path | None) -> str | None:
        if path is None:
            return None
        return f"/files/{pid}/" + path.resolve().relative_to(self.project_dir(pid).resolve()).as_posix()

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
                  preview: Path | None = None, meta: dict | None = None) -> dict:
        directory = self.project_dir(pid)
        asset = dict(id=new_id("ast"), kind=kind, name=name,
                     path=path.resolve().relative_to(directory.resolve()).as_posix(),
                     url=self.url(pid, path), preview_url=self.url(pid, preview), source=source, prompt=prompt,
                     meta=meta or {}, created_at=now())
        with self._lock:
            assets = self.list_assets(pid)
            assets.insert(0, asset)
            _write_json(directory / "assets.json", assets)
        self.update_project(pid)
        return asset

    def new_asset_path(self, pid: str, kind: str, suffix: str, stem: str = "") -> Path:
        folder = {"image": "images", "model": "models"}.get(kind, "files")
        directory = self.project_dir(pid) / "assets" / folder
        directory.mkdir(parents=True, exist_ok=True)
        slug = "".join(c for c in stem.lower().replace(" ", "_") if c.isalnum() or c == "_")[:32]
        return directory / f"{slug + '_' if slug else ''}{uuid.uuid4().hex[:8]}{suffix}"

    # ---- game files -----------------------------------------------------------------------------
    def file_tree(self, pid: str) -> list[dict]:
        root = self.game_dir(pid)

        def walk(directory: Path) -> list[dict]:
            nodes = []
            for entry in sorted(directory.iterdir(), key=lambda p: (p.is_file(), p.name.lower())):
                if entry.is_symlink() or getattr(entry, "is_junction", lambda: False)():
                    continue
                rel = entry.relative_to(root).as_posix()
                if entry.is_dir():
                    if entry.name not in IGNORED_DIRS:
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

    def game_file_key(self, pid: str, relative: str) -> str:
        """Use one revision entry for res://, slash, relative and Windows case aliases."""
        return os.path.normcase(str(safe_join(self.game_dir(pid), relative)))

    def read_game_bytes_snapshot(self, pid: str, relative: str) -> tuple[bytes, str]:
        with self._lock:
            path = safe_join(self.game_dir(pid), relative)
            if not path.is_file():
                raise FileNotFoundError(relative)
            data = path.read_bytes()
            return data, content_revision(data)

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
            path = safe_join(self.game_dir(pid), relative)
            current = path.read_bytes() if path.is_file() else None
            if allow_identical and current == content:
                return path
            self._check_revision(relative, current, expected_revision)
            _atomic_write(path, content)
            return path

    @staticmethod
    def _check_revision(relative: str, current: bytes | None, expected: str | None | object) -> None:
        if expected is _ANY_REVISION:
            return
        actual = content_revision(current) if current is not None else None
        if actual != expected:
            if expected is None:
                raise FileConflictError(f"文件已存在：{relative}。请先 read_file 读取当前版本再修改；资产可改用新的目标路径。")
            raise FileConflictError(f"文件版本冲突：{relative} 在上次读取后已改变或删除。请重新 read_file 并合并最新内容后重试。")

    def delete_game_file(self, pid: str, relative: str, *, expected_revision: str | None) -> None:
        with self._lock:
            path = safe_join(self.game_dir(pid), relative)
            current = path.read_bytes() if path.is_file() else None
            self._check_revision(relative, current, expected_revision)
            if current is None:
                raise FileNotFoundError(relative)
            path.unlink()

    def game_revision(self, pid: str) -> str:
        """Content identity for QA evidence; generated engine caches/build outputs are excluded."""
        with self._lock:
            root = self.game_dir(pid)
            digest = hashlib.sha256()
            for relative in self.list_game_files(pid):
                digest.update(relative.encode("utf-8") + b"\0")
                digest.update(hashlib.sha256(safe_join(root, relative).read_bytes()).digest())
            return digest.hexdigest()

    # ---- runs -----------------------------------------------------------------------------------
    def save_run(self, run: dict) -> None:
        _write_json(self.project_dir(run["project_id"]) / "runs" / f"{run['id']}.json", run)

    def list_runs(self, pid: str) -> list[dict]:
        runs = []
        for path in (self.project_dir(pid) / "runs").glob("run_*.json"):
            try:
                runs.append(json.loads(path.read_text("utf-8")))
            except (OSError, json.JSONDecodeError):
                continue
        return sorted(runs, key=lambda r: r["created_at"], reverse=True)

    def find_run(self, rid: str) -> dict:
        if not rid.startswith("run_") or any(c not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_" for c in rid):
            raise KeyError(rid)
        for path in self.root.glob(f"prj_*/runs/{rid}.json"):
            return json.loads(path.read_text("utf-8"))
        raise KeyError(rid)

    def recover_interrupted_runs(self) -> None:
        """Legacy runs have no checkpoints. Versioned runs are recovered under Team's OS lease."""
        for project in self.list_projects():
            for run in self.list_runs(project["id"]):
                if run.get("runtime_version") is not None:
                    continue
                if run.get("status") not in {"queued", "planning", "running"}:
                    continue
                stamp = now()
                reason = "核心服务已重启，本次运行中断。已生成的文件和资产已保留，请重新提交需求继续制作。"
                run.update(status="incomplete", error=reason, finished_at=stamp)
                for task in run.get("tasks", []):
                    if task.get("status") in {"pending", "running"}:
                        task.update(status="incomplete" if task["status"] == "running" else "skipped",
                                    error=reason, termination_reason="service_restarted", finished_at=stamp)
                events = run.get("events", [])
                events.append(dict(seq=max((e["seq"] for e in events), default=0) + 1, ts=stamp,
                                   project_id=project["id"], run_id=run["id"], task_id=None, agent=None,
                                   type="run.status", data={"status": "incomplete", "error": reason}))
                run["events"] = events[-500:]
                self.save_run(run)
