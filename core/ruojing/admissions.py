"""Durable project-wide run order, independent of clocks and random identities."""
import json
from contextlib import closing

from .runtime.rollout import RecoveryRequired, RunLease
from .storage import _write_json


def reserve_sequence(store, pid):
    root = store.project_dir(pid) / "runtime" / "admission"
    with store._lock, closing(RunLease(root)):
        path = root / "sequence.json"
        previous = 0
        if path.exists():
            try:
                saved = json.loads(path.read_text("utf-8"))
                previous = saved["last"]
                if saved["version"] != 1 or type(previous) is not int or previous < 1:
                    raise ValueError("invalid sequence")
            except (ValueError, KeyError, TypeError) as error:
                raise RecoveryRequired("项目运行顺序记录损坏，请检查运行数据；未重置计数或启动新任务。") from error
        indexed = store.run_index.query("SELECT COALESCE(MAX(json_extract(summary, '$.admission_sequence')), 0) FROM runs WHERE pid=?", (pid,))[0][0]
        sequence = max(previous, indexed) + 1
        _write_json(path, dict(version=1, last=sequence))
        return sequence
