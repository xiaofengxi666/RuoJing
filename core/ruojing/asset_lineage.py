"""Durable model import receipts and observed freshness, shared by every entry point.

Receipts bind actual copied bytes, never an agent's description of success. Files
without receipts retain their existing behavior; they are not certified by this module.
"""
import hashlib
import json

from .operations import OperationError
from .paths import filesystem_path
from .storage import FileConflictError, _atomic_write, content_revision, safe_join


def _path(storage, pid):
    return storage.project_dir(pid) / "runtime" / "model_imports.json"


def _read(storage, pid):
    path = _path(storage, pid)
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text("utf-8"))
        if data["schema"] != 1 or not isinstance(data["imports"], dict):
            raise ValueError("不支持的导入记录版本")
        for row in data["imports"].values():
            if not isinstance(row, dict) or any(not isinstance(row.get(field), str) for field in
                    ("asset_id", "target", "source_path", "sha256")) or row.get("status") not in {"pending", "copied"}:
                raise ValueError("导入记录不完整")
        return data["imports"]
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise OperationError("无法读取模型导入记录，请检查项目运行数据。", error_code="IMPORT_STATE_UNKNOWN") from error


def _write(storage, pid, imports):
    _atomic_write(_path(storage, pid), json.dumps(dict(schema=1, imports=imports), ensure_ascii=False,
                                               sort_keys=True, indent=2).encode("utf-8"))


def import_model(storage, pid, asset, relative, data, files):
    """Keep an interrupted copy observable as pending; serialize concurrent imports."""
    key = storage.game_file_key(pid, relative)
    row = dict(asset_id=asset["id"], target=relative, source_path=asset["path"],
               sha256=content_revision(data), status="pending")
    with storage._lock:
        origin = asset.get("meta", {}).get("creation_source")
        if origin is not None:
            from .creation_sources import require_current
            require_current(storage, pid, origin)
            row["origin"] = dict(origin)
        previous = _read(storage, pid)
        pending = {**previous, key: row}
        _write(storage, pid, pending)
        try:
            storage.write_game_files(pid, files, allow_identical=True)
        except FileConflictError:
            # A rejected/conflicting import must not replace the previous binding.
            _write(storage, pid, previous)
            raise
        except Exception as error:
            # Storage may have failed during rollback. Preserve the pending marker
            # until actual files are inspected; an empty history is not success.
            raise OperationError("模型复制未完成，请检查目标文件后重新导入。",
                                 error_code="IMPORT_STATE_UNKNOWN", uncertain=True) from error
        row["status"] = "copied"
        try:
            _write(storage, pid, pending)
        except OSError as error:
            # The pending receipt survives a failed final save. Do not report success.
            raise OperationError("模型已复制，但导入记录未完成；检查后重新导入。",
                                 error_code="IMPORT_STATE_UNKNOWN", uncertain=True) from error


def replace_model_version(storage, pid, asset, target, data, expected_revision, *, label):
    """Publish a validated slot and its version together, retaining the previous binding on failure."""
    with storage._lock:
        previous_data, previous_hash = storage.read_game_bytes_snapshot(pid, target)
        if previous_hash != expected_revision:
            raise FileConflictError("换装前模型已改变，请重新复验")
        previous_imports = _read(storage, pid)
        import_model(storage, pid, asset, target, data, [(target, data, expected_revision)])
        try:
            return storage.history.capture(pid, kind="godot_slot", label=label)
        except Exception:
            storage.write_game_files(pid, [(target, previous_data, content_revision(data))], allow_identical=True)
            _write(storage, pid, previous_imports)
            raise


def _digest(path):
    with filesystem_path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def snapshot(storage, pid):
    """Read actual source and target bytes. Unknown and stale never become current."""
    with storage._lock:
        rows = []
        for key, receipt in sorted(_read(storage, pid).items()):
            row = {**receipt, "source_sha256": None, "target_sha256": None}
            try:
                target = safe_join(storage.game_dir(pid), receipt["target"])
                if not target.exists() and receipt["status"] == "copied":
                    row["status"] = "removed"
                else:
                    row["target_sha256"] = _digest(target)
                    row["source_sha256"] = _digest(safe_join(storage.project_dir(pid), receipt["source_path"]))
                    row["status"] = ("pending" if receipt["status"] == "pending" else
                                     "current" if row["source_sha256"] == row["target_sha256"] == receipt["sha256"] else "stale")
            except (OSError, ValueError):
                row["status"] = "unknown"
            if "origin" in receipt and row["status"] != "removed":
                from .creation_sources import binding_status
                state = binding_status(storage, pid, receipt["origin"])
                row["scene_source"] = state
                if state["status"] != "current":
                    row["status"] = state["status"]
            rows.append(row)
        return rows


def revision_bytes(storage, pid):
    active = [row for row in snapshot(storage, pid) if row["status"] != "removed"]
    # Empty/legacy projects keep exactly their previous content identity.
    return json.dumps(active, sort_keys=True, ensure_ascii=True).encode() if active else b""


def source_bindings(storage, pid):
    """Live origins of active imports, without hashing unrelated model bytes."""
    with storage._lock:
        result = []
        for row in _read(storage, pid).values():
            if "origin" not in row:
                continue
            target = safe_join(storage.game_dir(pid), row["target"])
            if row["status"] == "copied" and not target.exists():
                continue
            result.append(dict(row["origin"]))
        return result


def require_current_imports(storage, pid):
    stale = [row for row in snapshot(storage, pid) if row["status"] not in {"current", "removed"}]
    if stale:
        detail = "；".join(f"{row['target']}（{row['status']}，资产 {row['asset_id']}）" for row in stale[:8])
        recovery = ("先 blender_rt_see 观察，再 blender_rt_export 取得新 asset_id；读取目标文件后重新 import_asset"
                    if any(row.get("scene_source", {}).get("status") != "current" for row in stale if "origin" in row)
                    else "读取目标文件后重新 import_asset")
        raise OperationError("模型导入记录与当前来源不一致，请" + recovery + "，再重新运行和验收：" + detail,
                             error_code="ASSET_IMPORT_STALE")
