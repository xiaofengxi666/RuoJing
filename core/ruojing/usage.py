"""按工作空间汇总模型用量：运行 → 任务（会话）→ 模型，只读已有调用记录。

按请求时保存的单价估算费用；不同币种分开汇总，缺失用量或单价不按 0 估算。
cached_tokens 是服务商报告的缓存命中输入，cache_covered_prompt_tokens 是有缓存明细的输入。
cache_creation_tokens 是显式缓存新写入的输入 Token（同样含在 prompt_tokens 内），用于对比开启显式缓存前后的实际效果。
"""
import json
import sqlite3
from collections import deque
from contextlib import closing, contextmanager

from .events import now
from .paths import filesystem_path
from .storage import safe_join
from .pricing import cost_bucket, add_cost


def bucket():
    return dict(calls=0, failed=0, prompt_tokens=0, completion_tokens=0, cached_tokens=0, cache_creation_tokens=0, unknown_calls=0,
                cache_covered_prompt_tokens=0, cache_reported_calls=0, network_attempts=0, unknown_attempt_calls=0,
                elapsed_ms=0, costs=cost_bucket())


def add(target, call):
    add_cost(target["costs"], call)
    target["calls"] += 1
    target["failed"] += call.get("status") != "completed"
    target["elapsed_ms"] += call.get("elapsed_ms") or 0
    attempts = call.get("network_attempts")
    if type(attempts) is int and attempts >= 0:
        target["network_attempts"] += attempts
    else:
        target["unknown_attempt_calls"] += 1
    prompt, completion = call.get("prompt_tokens"), call.get("completion_tokens")
    prompt_known = type(prompt) is int and prompt >= 0
    completion_known = type(completion) is int and completion >= 0
    if prompt_known:
        target["prompt_tokens"] += prompt
        cached = call.get("cached_tokens")
        if type(cached) is int and 0 <= cached <= prompt:
            target["cached_tokens"] += cached
            target["cache_covered_prompt_tokens"] += prompt
            target["cache_reported_calls"] += 1
        written = call.get("cache_creation_tokens")
        if type(written) is int and 0 <= written <= prompt:
            target["cache_creation_tokens"] += written
    if completion_known:
        target["completion_tokens"] += completion
    if not (prompt_known and completion_known):
        target["unknown_calls"] += 1


def cache_rate(target) -> str:
    """按有缓存明细的输入计算命中率，分母未知或为零时显示 —。"""
    if not (covered := target.get("cache_covered_prompt_tokens")):
        return "—"
    return f"{target['cached_tokens'] / covered:.1%}".replace(".0%", "%")


def network_attempts_text(target):
    missing = target["unknown_attempt_calls"]
    if missing == target["calls"] and missing:
        return "—"
    suffix = f"（另有 {missing} 次调用未知）" if missing else ""
    return f"{target['network_attempts']}{suffix}"


def model_label(call):
    name = call.get("model") or "未知模型"
    return f"{name} · {call['connection']}" if call.get("connection") else name


def by_model(calls):
    models = {}
    for call in calls:
        add(models.setdefault(model_label(call), bucket()), call)
    return models


def session_label(session, titles):
    head, _, rest = session.partition(":")
    if head == "task":
        identity = rest.split(":")[0]
        return titles.get(identity, identity) + ("（复杂模型重试）" if rest.endswith(":complex") else "")
    return {"plan": "制作人规划", "summary": "交付总结", "steer": "运行中补充", "replan": "补救规划"}.get(head, session)


class UsageLedger:
    """运行之外的模型调用（如技能提炼）记入项目自己的用量账本。"""

    def __init__(self, storage):
        self.storage = storage

    def path(self, pid, filename="usage_extra.json"):
        self.storage.get_project(pid)
        return safe_join(self.storage.project_dir(pid), filename)

    @staticmethod
    @contextmanager
    def _connect(path):
        with closing(sqlite3.connect(filesystem_path(path), timeout=15)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS calls (id INTEGER PRIMARY KEY, entry TEXT NOT NULL)")
            yield db

    def _entries(self, pid):
        # Existing JSON records precede the transactional ledger. Keep the original
        # file in place so a restart cannot interrupt a migration or duplicate rows.
        path = self.path(pid)
        if path.exists():
            yield from json.loads(path.read_text("utf-8"))
        database = self.path(pid, "usage_extra.sqlite3")
        if database.exists():
            with self._connect(database) as db:
                for (entry,) in db.execute("SELECT entry FROM calls ORDER BY id"):
                    yield json.loads(entry)

    def list(self, pid):
        return list(self._entries(pid))

    def record(self, pid, purpose, call, **details):
        path = self.path(pid, "usage_extra.sqlite3")
        entry = dict(call, purpose=purpose, at=now(), **details)
        with self._connect(path) as db:
            db.execute("INSERT INTO calls (entry) VALUES (?)", (json.dumps(entry, ensure_ascii=False),))
        return entry

    def summary(self, pid, *, limit=50):
        runs, totals, models = [], bucket(), {}
        for run in self.storage.list_runs(pid, include_events=False):
            titles = {t["id"]: t.get("title") or t["id"] for t in run.get("tasks", [])}
            sessions = run.get("session_model_calls") or {}
            row = dict(run_id=run["id"], prompt=run["prompt"][:120], status=run["status"],
                       channel=(run.get("submission") or {}).get("channel", "web"), created_at=run.get("created_at"),
                       strategy=(run.get("routing") or {}).get("strategy"), **bucket(), tasks=[],
                       models=by_model(call for calls in sessions.values() for call in calls))
            for session, calls in sessions.items():
                item = dict(session=session, label=session_label(session, titles), **bucket())
                for call in calls:
                    add(item, call)
                    add(row, call)
                    add(totals, call)
                    add(models.setdefault(model_label(call), bucket()), call)
                row["tasks"].append(item)
            # 旧运行没有逐次调用记录，只能给出合计 Token。
            row["legacy_usage"] = None if sessions else run.get("usage")
            runs.append(row)
        recent = deque(maxlen=limit)
        for call in self._entries(pid):
            add(totals, call)
            add(models.setdefault(model_label(call), bucket()), call)
            recent.append(call)
        return dict(totals=totals, models=models, run_count=len(runs), runs=runs[:limit],
                    extra=list(reversed(recent)), legacy_runs=sum(1 for r in runs if r["legacy_usage"]))
