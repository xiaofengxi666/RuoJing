"""Private Godot sources for one run. Engine caches and existing exports stay at their owner.

The caller holds the project run lease and validates the candidate before publish(). The
intent written before the batch permits recovery after a process exit between file replacements.
"""
import hashlib
import json
import os
import re
import shutil
import tempfile
from pathlib import Path

from .engines.godot import PRESETS
from .history import manifest_revision
from .paths import filesystem_path
from .storage import FileConflictError, IGNORED_DIRS, VCS_DIRS, _write_json, content_revision


def staged_dir(store, pid, rid) -> Path:
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", rid):
        raise ValueError("无效的 Godot 暂存运行编号")
    return store.project_dir(pid) / "runtime" / "godot-staging" / rid / "game"


def clear_candidate(store, pid, rid) -> None:
    """Discard this run's private worktree after its terminal delivery was persisted."""
    with store._lock:
        owned = _check_path(store.project_dir(pid) / "runtime" / "godot-staging").resolve()
        path = _check_path(staged_dir(store, pid, rid).parent).resolve()
        if path.parent != owned:
            raise FileConflictError("Godot 暂存目录不属于当前工程")
        if path.exists():
            shutil.rmtree(path)


def _linked(path):
    return path.is_symlink() or getattr(path, "is_junction", lambda: False)()


def _check_path(path):
    if any(_linked(part) for part in (path, *path.parents)):
        raise FileConflictError(f"Godot 工程路径含有链接：{path}")
    return filesystem_path(path)


def _digest(path):
    with path.open("rb") as stream:
        return {"hash": hashlib.file_digest(stream, "sha256").hexdigest()}


def _manifest(root, *, copy_to=None, reject_links=False):
    directory = _check_path(root)
    if not directory.is_dir():
        raise FileNotFoundError(root)
    files = {}

    def onerror(error):
        raise error

    for folder, dirs, names in os.walk(directory, onerror=onerror):
        folder = Path(folder)
        dirs[:] = [name for name in dirs if name not in IGNORED_DIRS and name.lower() not in VCS_DIRS]
        names = [name for name in names if name.lower() not in VCS_DIRS]
        if reject_links and any(_linked(folder / name) for name in (*dirs, *names)):
            raise FileConflictError("Godot 候选工程中存在链接，无法确认待验证文件")
        dirs[:] = [name for name in dirs if not _linked(folder / name)]
        for name in names:
            source = folder / name
            if _linked(source) or not source.is_file():
                continue
            relative = source.relative_to(directory)
            if copy_to is not None:
                destination = filesystem_path(copy_to / relative)
                destination.parent.mkdir(exist_ok=True, parents=True)
                shutil.copy2(source, destination)
                source = destination
            files[relative.as_posix()] = _digest(source)
    return files


def begin(store, pid, rid) -> Path:
    """Create the initial candidate before the first tool call, or reuse its saved edits."""
    path = staged_dir(store, pid, rid)
    with store._lock:
        directory = _check_path(path.parent)
        if directory.exists():
            if not _check_path(path).is_dir() or not (directory / "baseline.json").is_file():
                raise FileConflictError("Godot 暂存工程记录不完整")
            return path
        live = store.published_game_dir(pid)
        directory.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".init-", dir=directory.parent) as temporary:
            stage = Path(temporary) / "stage"
            candidate = stage / "game"
            candidate.mkdir(parents=True)
            baseline = _manifest(live, copy_to=candidate)
            if baseline != _manifest(live):
                raise FileConflictError("创建 Godot 暂存副本时正式工程发生变化，请重试")
            _write_json(stage / "baseline.json", baseline)
            for platform in PRESETS:
                output = live / "build" / platform
                if _linked(output.parent) or _linked(output):
                    continue
                if _check_path(output).is_dir():
                    _write_json(stage / f"baseline-{platform}.json", _manifest(output))
            stage.rename(directory)
        return path


def revision(store, pid, rid) -> str:
    return manifest_revision(_manifest(staged_dir(store, pid, rid), reject_links=True))


def _read_manifest(path):
    data = json.loads(_check_path(path).read_text("utf-8"))
    if not isinstance(data, dict):
        raise FileConflictError("Godot 暂存清单损坏")
    for name, entry in data.items():
        parts = Path(name)
        if (not parts.parts or parts.as_posix() != name or parts.is_absolute() or parts.drive
                or ":" in name or "\\" in name or ".." in parts.parts or any(p.lower() in VCS_DIRS for p in parts.parts)
                or any(p in IGNORED_DIRS for p in parts.parts[:-1])
                or not isinstance(entry, dict) or not re.fullmatch(r"[a-f0-9]{64}", str(entry.get("hash", "")))):
            raise FileConflictError("Godot 暂存清单包含无效的文件记录")
    return data


def changed(store, pid, rid) -> bool:
    path = staged_dir(store, pid, rid)
    return (any((path.parent / f"export-{platform}.json").is_file() for platform in PRESETS)
            or _manifest(path, reject_links=True) != _read_manifest(path.parent / "baseline.json"))


def record_export(store, pid, rid, target=None):
    """After a successful Godot export, bind the entry and its sidecars to the current source."""
    platform = target or "web"
    if platform not in PRESETS:
        raise ValueError(f"未知的 Godot 导出目标：{platform}")
    candidate = staged_dir(store, pid, rid)
    with store._lock:
        if (candidate.parent / "publish.json").is_file():
            raise FileConflictError("Godot 发布事务已开始，无法替换导出记录")
        output = candidate / PRESETS[platform][2]
        files = _manifest(output.parent, reject_links=True)
        if output.name not in files:
            raise FileConflictError(f"Godot 导出缺少入口：{output.name}")
        _write_json(candidate.parent / f"export-{platform}.json", {
            "source": revision(store, pid, rid), "artifacts": manifest_revision(files),
        })


def _export_files(candidate, live, expected_revision):
    """Include only recorded platform outputs. Other files under build/ belong to the owner."""
    baseline, current, target = {}, {}, {}
    for platform in PRESETS:
        receipt = _check_path(candidate.parent / f"export-{platform}.json")
        if not receipt.is_file():
            continue
        validated = json.loads(receipt.read_text("utf-8"))
        prefix = Path("build") / platform
        files = _manifest(candidate / prefix, reject_links=True)
        if validated.get("source") != expected_revision or validated.get("artifacts") != manifest_revision(files):
            raise FileConflictError(f"Godot {platform} 导出后工程或产物发生变化，请重新导出")
        original_path = _check_path(candidate.parent / f"baseline-{platform}.json")
        original = _read_manifest(original_path) if original_path.is_file() else {}
        for name, entry in files.items():
            relative = (prefix / name).as_posix()
            target[relative] = entry
            if name in original:
                baseline[relative] = original[name]
            path = _check_path(live / relative)
            if path.is_file():
                current[relative] = _digest(path)
    return baseline, current, target


def publish(store, pid, rid, *, expected_revision: str) -> list[str]:
    """Install exactly the validated source set. A retry only completes the recorded transaction."""
    candidate = staged_dir(store, pid, rid)
    with store._lock:
        baseline = _read_manifest(candidate.parent / "baseline.json")
        target = _manifest(candidate, reject_links=True)
        if manifest_revision(target) != expected_revision:
            raise FileConflictError("Godot 候选工程在验收后发生变化，请重新验收")
        state_path = _check_path(candidate.parent / "publish.json")
        state = json.loads(state_path.read_text("utf-8")) if state_path.is_file() else None
        if state and state.get("revision") != expected_revision:
            raise FileConflictError("该运行已有另一份 Godot 发布记录")
        if state and state["status"] == "published":
            return state["files"]

        live = store.published_game_dir(pid)
        current = _manifest(live)
        export_baseline, export_current, export_target = _export_files(candidate, live, expected_revision)
        baseline.update(export_baseline)
        current.update(export_current)
        target.update(export_target)
        changed_names = sorted(n for n in baseline.keys() | target.keys() if baseline.get(n) != target.get(n))
        publication = {"revision": expected_revision, "exports": manifest_revision(export_target), "files": changed_names}
        if state and state.get("exports") != publication["exports"]:
            raise FileConflictError("该运行发布的 Godot 导出产物已变化")
        # Source files unchanged by this run still participated in its validation. External
        # changes to any of them require validating again rather than merging untested bytes.
        for name in current.keys() | baseline.keys() | target.keys():
            value = current.get(name)
            if value != baseline.get(name) and not (state and value == target.get(name)):
                raise FileConflictError(f"正式 Godot 工程在制作期间发生变化：{name}。已保留暂存副本。")

        writes, deletes = [], []
        for name in changed_names:
            _check_path(live / name)
            if current.get(name) == target.get(name):
                continue
            original = baseline.get(name, {}).get("hash")
            if name in target:
                data = _check_path(candidate / name).read_bytes()
                if content_revision(data) != target[name]["hash"]:
                    raise FileConflictError(f"Godot 候选文件在同步时发生变化：{name}")
                writes.append((name, data, original))
            else:
                deletes.append((name, original))
        _write_json(state_path, {**publication, "status": "publishing"})
        with store.use_game_dir(pid, live):
            store.apply_game_changes(pid, writes, deletes)
        if manifest_revision(_manifest(live)) != expected_revision:
            raise FileConflictError("正式 Godot 工程在同步期间发生变化；请核对外部修改")
        for name, entry in export_target.items():
            if _digest(_check_path(live / name)) != entry:
                raise FileConflictError(f"正式 Godot 导出在同步期间发生变化：{name}")
        _write_json(state_path, {**publication, "status": "published"})
        return changed_names
