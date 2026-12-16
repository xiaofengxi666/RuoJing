"""Cross-engine private candidate worktrees with two-phase atomic publication.

The caller holds the project run lease and validates the candidate before publish().
The intent written before the batch permits deterministic recovery after a process exit
between file replacements, while keeping live files, engine caches, and VCS metadata
untouched until publication succeeds. Multiple candidate IDs can coexist under one
namespace to support future multi-candidate / Best-of-N evaluation.
"""
import hashlib
import json
import os
import re
import shutil
import tempfile
from pathlib import Path

from .history import manifest_revision
from .paths import filesystem_path
from .storage import FileConflictError, IGNORED_DIRS, VCS_DIRS, _atomic_write, _rename_with_retry, _write_json, content_revision

DEFAULT_NAMESPACE = "run-staging"
DEFAULT_LABEL = "工程"
# 大型只读二进制素材在同卷暂存时优先硬链接，避免重复拷贝；若境写入统一走原子替换（os.replace），
# 不会原地改写正式目录。跨卷或文件系统不支持硬链接时自动退回 shutil.copy2。
HARDLINK_MIN_BYTES = 64 * 1024
HARDLINK_SUFFIXES = frozenset({
    ".png", ".jpg", ".jpeg", ".webp", ".gif", ".glb", ".gltf", ".fbx", ".obj",
    ".wav", ".mp3", ".ogg", ".m4a", ".mp4", ".webm", ".ttf", ".otf", ".woff", ".woff2", ".wasm", ".pck",
})


def _namespace_root(store, pid: str, namespace: str) -> Path:
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", namespace):
        raise ValueError("无效的暂存命名空间")
    return store.project_dir(pid) / "runtime" / namespace


def staged_dir(store, pid: str, candidate_id: str, *, namespace: str = DEFAULT_NAMESPACE,
               label: str = DEFAULT_LABEL) -> Path:
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", candidate_id):
        raise ValueError(f"无效的 {label} 暂存运行编号")
    return _namespace_root(store, pid, namespace) / candidate_id / "game"


def clear_candidate(store, pid: str, candidate_id: str, *, namespace: str = DEFAULT_NAMESPACE,
                    label: str = DEFAULT_LABEL) -> None:
    """Discard one candidate's private worktree after its terminal delivery was persisted."""
    with store._lock:
        owned = _check_path(_namespace_root(store, pid, namespace), label).resolve()
        path = _check_path(staged_dir(store, pid, candidate_id, namespace=namespace, label=label).parent, label).resolve()
        if path.parent != owned:
            raise FileConflictError(f"{label} 暂存目录不属于当前工程")
        if path.exists():
            shutil.rmtree(path)


def _linked(path: Path) -> bool:
    return path.is_symlink() or getattr(path, "is_junction", lambda: False)()


def _check_path(path: Path, label: str = DEFAULT_LABEL) -> Path:
    if any(_linked(part) for part in (path, *path.parents)):
        raise FileConflictError(f"{label} 工程路径含有链接：{path}")
    return filesystem_path(path)


def _digest(path: Path) -> dict[str, str]:
    with path.open("rb") as stream:
        return {"hash": hashlib.file_digest(stream, "sha256").hexdigest()}


def _can_hardlink(source: Path) -> bool:
    if source.suffix.lower() not in HARDLINK_SUFFIXES:
        return False
    try:
        return source.stat().st_size >= HARDLINK_MIN_BYTES
    except OSError:
        return False


def _stage_file(source: Path, destination: Path, *, allow_hardlinks: bool = True) -> bool:
    """Hardlink large immutable binary assets when on the same volume, else copy."""
    destination.parent.mkdir(exist_ok=True, parents=True)
    if allow_hardlinks and _can_hardlink(source):
        try:
            os.link(source, destination)
            return True
        except OSError:
            pass
    shutil.copy2(source, destination)
    return False


def _manifest(root: Path, *, copy_to: Path | None = None, reject_links: bool = False, allow_hardlinks: bool = True,
              label: str = DEFAULT_LABEL) -> dict[str, dict[str, str]]:
    directory = _check_path(root, label)
    if not directory.is_dir():
        raise FileNotFoundError(root)
    files: dict[str, dict[str, str]] = {}

    def onerror(error):
        raise error

    for folder, dirs, names in os.walk(directory, onerror=onerror):
        folder = Path(folder)
        dirs[:] = [name for name in dirs if name not in IGNORED_DIRS and name.lower() not in VCS_DIRS]
        names = [name for name in names if name.lower() not in VCS_DIRS]
        if reject_links and any(_linked(folder / name) for name in (*dirs, *names)):
            raise FileConflictError(f"{label} 候选工程中存在链接，无法确认待验证文件")
        dirs[:] = [name for name in dirs if not _linked(folder / name)]
        for name in names:
            source = folder / name
            if _linked(source) or not source.is_file():
                continue
            relative = source.relative_to(directory)
            if copy_to is not None:
                destination = filesystem_path(copy_to / relative)
                _stage_file(source, destination, allow_hardlinks=allow_hardlinks)
                source = destination
            files[relative.as_posix()] = _digest(source)
    return files


def begin(store, pid: str, candidate_id: str, *, namespace: str = DEFAULT_NAMESPACE, allow_hardlinks: bool = True,
          export_presets: dict | None = None, label: str = DEFAULT_LABEL) -> Path:
    """Create the initial private candidate before the first tool call, or reuse its saved edits."""
    path = staged_dir(store, pid, candidate_id, namespace=namespace, label=label)
    presets = export_presets or {}
    with store._lock:
        directory = _check_path(path.parent, label)
        if directory.exists():
            if not _check_path(path, label).is_dir() or not (directory / "baseline.json").is_file():
                raise FileConflictError(f"{label} 暂存工程记录不完整")
            return path
        live = store.published_game_dir(pid)
        directory.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".init-", dir=directory.parent) as temporary:
            stage = Path(temporary) / "stage"
            candidate = stage / "game"
            candidate.mkdir(parents=True)
            baseline = _manifest(live, copy_to=candidate, label=label, allow_hardlinks=allow_hardlinks)
            if baseline != _manifest(live, label=label):
                raise FileConflictError(f"创建 {label} 暂存副本时正式工程发生变化，请重试")
            _write_json(stage / "baseline.json", baseline)
            for platform in presets:
                output = live / "build" / platform
                if _linked(output.parent) or _linked(output):
                    continue
                if _check_path(output, label).is_dir():
                    _write_json(stage / f"baseline-{platform}.json", _manifest(output, label=label))
            _rename_with_retry(stage, directory)
        return path


def revision(store, pid: str, candidate_id: str, *, namespace: str = DEFAULT_NAMESPACE,
             label: str = DEFAULT_LABEL) -> str:
    return manifest_revision(
        _manifest(staged_dir(store, pid, candidate_id, namespace=namespace, label=label), reject_links=True, label=label)
    )


def published_revision(store, pid: str) -> str:
    return manifest_revision(_manifest(store.published_game_dir(pid), reject_links=True))


def _read_manifest(path: Path, label: str = DEFAULT_LABEL) -> dict[str, dict[str, str]]:
    data = json.loads(_check_path(path, label).read_text("utf-8"))
    if not isinstance(data, dict):
        raise FileConflictError(f"{label} 暂存清单损坏")
    for name, entry in data.items():
        parts = Path(name)
        if (not parts.parts or parts.as_posix() != name or parts.is_absolute() or parts.drive
                or ":" in name or "\\" in name or ".." in parts.parts or any(p.lower() in VCS_DIRS for p in parts.parts)
                or any(p in IGNORED_DIRS for p in parts.parts[:-1])
                or not isinstance(entry, dict) or not re.fullmatch(r"[a-f0-9]{64}", str(entry.get("hash", "")))):
            raise FileConflictError(f"{label} 暂存清单包含无效的文件记录")
    return data


def changed(store, pid: str, candidate_id: str, *, namespace: str = DEFAULT_NAMESPACE,
            export_presets: dict | None = None, label: str = DEFAULT_LABEL) -> bool:
    path = staged_dir(store, pid, candidate_id, namespace=namespace, label=label)
    presets = export_presets or {}
    return (any((path.parent / f"export-{platform}.json").is_file() for platform in presets)
            or _manifest(path, reject_links=True, label=label) != _read_manifest(path.parent / "baseline.json", label))


def diff_summary(store, pid: str, candidate_id: str, *, namespace: str = DEFAULT_NAMESPACE,
                 label: str = DEFAULT_LABEL) -> dict[str, list[str]]:
    """Classify candidate source changes relative to its baseline without mutating live files."""
    path = staged_dir(store, pid, candidate_id, namespace=namespace, label=label)
    baseline = _read_manifest(path.parent / "baseline.json", label)
    current = _manifest(path, reject_links=True, label=label)
    added = sorted(name for name in current if name not in baseline)
    deleted = sorted(name for name in baseline if name not in current)
    modified = sorted(name for name in current.keys() & baseline.keys() if current[name] != baseline[name])
    return {
        "added": added,
        "modified": modified,
        "deleted": deleted,
        "changed": sorted((*added, *modified, *deleted)),
    }


def list_candidates(store, pid: str, *, namespace: str = DEFAULT_NAMESPACE,
                    export_presets: dict | None = None, label: str = DEFAULT_LABEL) -> list[dict]:
    """List staged candidates for a project (foundation for multi-candidate / Best-of-N selection)."""
    root = _namespace_root(store, pid, namespace)
    if not root.is_dir():
        return []
    items = []
    for entry in sorted(root.iterdir(), key=lambda p: p.name):
        if entry.name.startswith(".") or _linked(entry) or not entry.is_dir():
            continue
        if not (entry / "game").is_dir() or not (entry / "baseline.json").is_file():
            continue
        cid = entry.name
        state_path = entry / "publish.json"
        status = "staged"
        if state_path.is_file():
            try:
                status = str(json.loads(state_path.read_text("utf-8")).get("status") or "staged")
            except (OSError, ValueError):
                status = "corrupt"
        items.append({
            "candidate_id": cid,
            "path": str(entry / "game"),
            "status": status,
            "changed": changed(store, pid, cid, namespace=namespace, export_presets=export_presets, label=label),
            "revision": revision(store, pid, cid, namespace=namespace, label=label),
        })
    return items


def record_export(store, pid: str, candidate_id: str, target: str | None = None, *,
                  export_presets: dict, namespace: str = DEFAULT_NAMESPACE,
                  label: str = DEFAULT_LABEL) -> None:
    """After a successful export, bind the entry and its sidecars to the current candidate source."""
    platform = target or "web"
    if platform not in export_presets:
        raise ValueError(f"未知的 {label} 导出目标：{platform}")
    candidate = staged_dir(store, pid, candidate_id, namespace=namespace, label=label)
    with store._lock:
        if (candidate.parent / "publish.json").is_file():
            raise FileConflictError(f"{label} 发布事务已开始，无法替换导出记录")
        output = candidate / export_presets[platform][2]
        files = _manifest(output.parent, reject_links=True, label=label)
        if output.name not in files:
            raise FileConflictError(f"{label} 导出缺少入口：{output.name}")
        _write_json(candidate.parent / f"export-{platform}.json", {
            "source": revision(store, pid, candidate_id, namespace=namespace, label=label),
            "artifacts": manifest_revision(files),
        })


def _export_files(candidate: Path, live: Path, expected_revision: str, *,
                  export_presets: dict, label: str = DEFAULT_LABEL):
    """Include only recorded platform outputs. Other files under build/ belong to the owner."""
    baseline, current, target = {}, {}, {}
    for platform in export_presets:
        receipt = _check_path(candidate.parent / f"export-{platform}.json", label)
        if not receipt.is_file():
            continue
        validated = json.loads(receipt.read_text("utf-8"))
        prefix = Path("build") / platform
        files = _manifest(candidate / prefix, reject_links=True, label=label)
        if validated.get("source") != expected_revision or validated.get("artifacts") != manifest_revision(files):
            raise FileConflictError(f"{label} {platform} 导出后工程或产物发生变化，请重新导出")
        original_path = _check_path(candidate.parent / f"baseline-{platform}.json", label)
        original = _read_manifest(original_path, label) if original_path.is_file() else {}
        for name, entry in files.items():
            relative = (prefix / name).as_posix()
            target[relative] = entry
            if name in original:
                baseline[relative] = original[name]
            path = _check_path(live / relative, label)
            if path.is_file():
                current[relative] = _digest(path)
    return baseline, current, target


def _sync_dsl_web_receipt(store, pid: str, candidate_parent: Path) -> None:
    """Promote a staged DSL web-build receipt to live runtime/ only after files commit."""
    staged_receipt = candidate_parent / "dsl-web-build.json"
    if not staged_receipt.is_file():
        return
    live_receipt = store.project_dir(pid) / "runtime" / "dsl-web-build.json"
    _atomic_write(live_receipt, staged_receipt.read_bytes())


def publish(store, pid: str, candidate_id: str, *, expected_revision: str,
            namespace: str = DEFAULT_NAMESPACE, export_presets: dict | None = None,
            label: str = DEFAULT_LABEL) -> list[str]:
    """Install exactly the validated source set. A retry only completes the recorded transaction."""
    candidate = staged_dir(store, pid, candidate_id, namespace=namespace, label=label)
    presets = export_presets or {}
    with store._lock:
        baseline = _read_manifest(candidate.parent / "baseline.json", label)
        target = _manifest(candidate, reject_links=True, label=label)
        if manifest_revision(target) != expected_revision:
            raise FileConflictError(f"{label} 候选工程在验收后发生变化，请重新验收")
        state_path = _check_path(candidate.parent / "publish.json", label)
        state = json.loads(state_path.read_text("utf-8")) if state_path.is_file() else None
        if state and state.get("revision") != expected_revision:
            raise FileConflictError(f"该运行已有另一份 {label} 发布记录")
        if state and state["status"] == "published":
            return state["files"]

        live = store.published_game_dir(pid)
        current = _manifest(live, label=label)
        export_baseline, export_current, export_target = _export_files(
            candidate, live, expected_revision, export_presets=presets, label=label
        )
        baseline.update(export_baseline)
        current.update(export_current)
        target.update(export_target)
        changed_names = sorted(n for n in baseline.keys() | target.keys() if baseline.get(n) != target.get(n))
        publication = {"revision": expected_revision, "exports": manifest_revision(export_target), "files": changed_names}
        if state and state.get("exports") != publication["exports"]:
            raise FileConflictError(f"该运行发布的 {label} 导出产物已变化")
        # Source files unchanged by this run still participated in its validation. External
        # changes to any of them require validating again rather than merging untested bytes.
        for name in sorted(current.keys() | baseline.keys() | target.keys()):
            value = current.get(name)
            if value != baseline.get(name) and not (state and value == target.get(name)):
                raise FileConflictError(f"正式 {label} 工程在制作期间发生变化：{name}。已保留暂存副本。")

        writes, deletes = [], []
        for name in changed_names:
            _check_path(live / name, label)
            if current.get(name) == target.get(name):
                continue
            original = baseline.get(name, {}).get("hash")
            if name in target:
                data = _check_path(candidate / name, label).read_bytes()
                if content_revision(data) != target[name]["hash"]:
                    raise FileConflictError(f"{label} 候选文件在同步时发生变化：{name}")
                writes.append((name, data, original))
            else:
                deletes.append((name, original))
        _write_json(state_path, {**publication, "status": "publishing"})
        with store.use_game_dir(pid, live):
            if store.get_project(pid).get("engine") == "dsl":
                store.apply_game_changes(pid, writes, deletes, allow_dsl_export=True)
            else:
                store.apply_game_changes(pid, writes, deletes)
        if manifest_revision(_manifest(live, label=label)) != expected_revision:
            raise FileConflictError(f"正式 {label} 工程在同步期间发生变化；请核对外部修改")
        for name, entry in export_target.items():
            if _digest(_check_path(live / name, label)) != entry:
                raise FileConflictError(f"正式 {label} 导出在同步期间发生变化：{name}")
        _sync_dsl_web_receipt(store, pid, candidate.parent)
        _write_json(state_path, {**publication, "status": "published"})
        return changed_names
