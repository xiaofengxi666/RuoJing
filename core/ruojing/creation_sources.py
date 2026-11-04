"""Tool operation journal and observed Blender GUI dependency versions.

GUI observations are event counters, not a hash of all Blender data. Successful
polls certify a bounded observation window, never future scene contents.
"""
import hashlib
import json
import time
import uuid
from contextlib import contextmanager

from .operations import OperationError
from .storage import _atomic_write


KIND = "blender_live_tools"
LIVE_SCOPE = "blender_live_scene"
OBSERVATION_TTL = 10.0


def channel_id(base_url):
    return "blender_" + hashlib.sha256(base_url.rstrip("/").encode()).hexdigest()[:24]


def _path(storage, pid):
    storage.project_dir(pid)  # Validate the requesting project identity.
    # Projects share the same physical Blender channel. A write from project B
    # must also invalidate project A's exports from that channel.
    return storage.root.parent / "runtime" / "creation_sources.json"


def _active(storage):
    if not hasattr(storage, "_creation_source_operations"):
        storage._creation_source_operations = {}
    return storage._creation_source_operations


def _read(storage, pid):
    path = _path(storage, pid)
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text("utf-8"))
        if data["schema"] != 1 or not isinstance(data["sources"], dict):
            raise ValueError("source schema")
        for key, row in data["sources"].items():
            if (not isinstance(row, dict) or row.get("state") not in {"ready", "editing", "unknown"}
                    or not isinstance(row.get("revision"), str) or not row["revision"]
                    or not isinstance(row.get("project_id"), str)
                    or not isinstance(row.get("operation"), str)):
                raise ValueError("source record")
        return data["sources"]
    except (ValueError, OSError, KeyError, TypeError) as error:
        raise OperationError("无法读取场景来源记录，请检查项目运行数据。", error_code="SCENE_STATE_UNKNOWN") from error


def _write(storage, pid, rows):
    _atomic_write(_path(storage, pid), json.dumps(dict(schema=1, sources=rows), ensure_ascii=False,
                                               sort_keys=True, indent=2).encode())


def _observed(storage, pid, key, row):
    if row is None:
        return None
    value = dict(row)
    # A persisted in-flight edit without its local owner is interrupted, not ready.
    owner = _active(storage).get(key)
    if value["state"] == "editing" and owner != (value["project_id"], value["revision"], "edit"):
        value["state"] = "unknown"
    if "scene_observation" in value and not observation_fresh(storage, key):
        value["state"] = "unknown"
    return value


def _observations(storage):
    if not hasattr(storage, "_creation_source_observations"):
        storage._creation_source_observations = {}
    return storage._creation_source_observations


def observation_fresh(storage, key):
    at = _observations(storage).get(key)
    return at is not None and time.monotonic() - at <= OBSERVATION_TTL


def observation_unavailable(storage, key):
    with storage._lock:
        _observations(storage).pop(key, None)


def mark_unknown(storage, pid, key):
    """A write whose post-observation was interrupted still needs explicit recovery."""
    with storage._lock:
        rows = _read(storage, pid)
        if key in rows:
            rows[key]["state"] = "unknown"
            _write(storage, pid, rows)
        _observations(storage).pop(key, None)


def scene_token(value):
    return {key: value[key] for key in ("session", "scene", "revision", "file_generation", "mode")}


def observe_scene(storage, pid, key, observation):
    """Bind a real observation without clearing uncertain local writes."""
    with storage._lock:
        rows = _read(storage, pid)
        current = rows.get(key)
        if (owner := _active(storage).get(key)) and owner[2] == "edit":
            return False  # The edit owner settles its source after completion.
        changed = current is None or current.get("scene_observation") is None or (
            scene_token(current["scene_observation"]) != scene_token(observation))
        if changed:
            state = "ready" if current is None else current["state"]
            if state == "editing":
                state = "unknown"  # Abandoned edit is not recovered by a counter read.
            rows[key] = {**(current or {}), "revision": uuid.uuid4().hex, "state": state,
                         "project_id": (current or {}).get("project_id", pid),
                         "operation": "scene_observed:" + str(observation.get("reason", "changed")),
                         "scene_observation": dict(observation)}
            _write(storage, pid, rows)
        _observations(storage)[key] = time.monotonic()
        return changed


def active(storage, key):
    with storage._lock:
        return _active(storage).get(key)


def require_idle(storage, key):
    with storage._lock:
        _idle(storage, key)


def has_source(storage, pid, key):
    with storage._lock:
        return any(row["channel"] == key for row in snapshot(storage, pid))


def snapshot(storage, pid):
    with storage._lock:
        used = {binding.get("channel") for asset in storage.list_assets(pid)
                if isinstance(binding := asset.get("meta", {}).get("creation_source"), dict)}
        return [dict(channel=key, scope=LIVE_SCOPE if "scene_observation" in row else KIND,
                     **{k: v for k, v in _observed(storage, pid, key, row).items()
                                               if k != "project_id"})
                for key, row in sorted(_read(storage, pid).items()) if row["project_id"] == pid or key in used]


def _idle(storage, key):
    if key in _active(storage):
        raise OperationError("Blender 场景操作仍在进行，请等待完成后再观察或导出。", error_code="SCENE_BUSY")


@contextmanager
def editing(storage, pid, key, operation, *, new_scene=False):
    """Invalidate before dispatch, including partial failure, timeout and cancellation."""
    with storage._lock:
        _idle(storage, key)
        rows = _read(storage, pid)
        current = _observed(storage, pid, key, rows.get(key))
        if current is not None and current["state"] != "ready" and not new_scene:
            raise OperationError("上次场景操作的结果尚未确认，请先 blender_rt_see 观察，再继续修改。",
                                 error_code="SCENE_STATE_UNKNOWN")
        revision = uuid.uuid4().hex
        rows[key] = dict(current or {}, revision=revision, state="editing", operation=operation, project_id=pid)
        _write(storage, pid, rows)
        _active(storage)[key] = (pid, revision, "edit")
    state = "unknown"
    try:
        yield dict(kind=KIND, channel=key, revision=revision)
        state = "ready"
    finally:
        with storage._lock:
            try:
                rows = _read(storage, pid)
                if rows.get(key, {}).get("revision") == revision:
                    rows[key]["state"] = state
                    _write(storage, pid, rows)
            finally:
                _active(storage).pop(key, None)


@contextmanager
def capturing(storage, pid, key, *, observe=False):
    """Keep local edits out of a capture/export, without holding a thread lock across await."""
    with storage._lock:
        _idle(storage, key)
        rows = _read(storage, pid)
        current = _observed(storage, pid, key, rows.get(key))
        if current is None:
            current = dict(revision=uuid.uuid4().hex, state="ready", operation="initial_snapshot", project_id=pid)
            rows[key] = current
            _write(storage, pid, rows)
        if current["state"] != "ready" and not observe:
            raise OperationError("上次场景修改的结果尚未确认，请先 blender_rt_see 观察场景，再重新导出。",
                                 error_code="SCENE_STATE_UNKNOWN")
        revision = current["revision"]
        _active(storage)[key] = (pid, revision, "capture")
    try:
        binding = dict(kind=KIND, channel=key, revision=revision)
        if "scene_observation" in current:
            binding["scene_observation"] = dict(current["scene_observation"])
        yield binding
        with storage._lock:
            rows = _read(storage, pid)
            if rows.get(key, {}).get("revision") != revision:
                raise OperationError("捕获期间场景来源版本改变，请重新观察或导出。", error_code="SCENE_CHANGED")
            if observe:
                rows[key]["state"] = "ready"
                _write(storage, pid, rows)
    finally:
        with storage._lock:
            _active(storage).pop(key, None)


def binding_status(storage, pid, binding):
    if (not isinstance(binding, dict) or binding.get("kind") != KIND
            or not isinstance(binding.get("channel"), str) or not isinstance(binding.get("revision"), str)):
        raise OperationError("模型缺少有效的场景来源版本。", error_code="SCENE_STATE_UNKNOWN")
    with storage._lock:
        current = _observed(storage, pid, binding["channel"], _read(storage, pid).get(binding["channel"]))
        if current is None:
            return dict(status="unknown", revision=None, state="unknown")
        status = ("unknown" if current["state"] != "ready" else
                  "current" if current["revision"] == binding["revision"] else "source_changed")
        return dict(status=status, revision=current["revision"], state=current["state"])


def require_current(storage, pid, binding):
    status = binding_status(storage, pid, binding)
    if status["status"] != "current":
        raise OperationError("模型导出对应的场景版本已过期或尚未确认；请先 blender_rt_see 观察，"
                             "再 blender_rt_export，并将新 asset_id 导入工程。",
                             error_code="SCENE_EXPORT_STALE")
