"""Rebuildable run summaries. JSON/JSONL remain authoritative; connections are short lived."""
import base64
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import tempfile

from .paths import filesystem_path
from .run_status import ACTIVE
from .runtime.inbox import steering_text
from .steering_memory import project_steering_text

VERSION = 8
COMPLETION_TIME = "COALESCE(NULLIF(json_extract(summary, '$.finished_at'), ''), created)"


def active_corrections(run: dict, *, project_only=False) -> list[str]:
    corrections = []
    for item in run.get("steering", []):
        if item.get("status") == "withdrawn" or not (item.get("text") or item.get("attachments")):
            continue
        if project_only:
            text = project_steering_text(item)
            if text is None:
                continue
            if text != item.get("text", ""):
                # Mixed-scope message: the attachments cannot be assigned to a specific clause.
                corrections.append(text)
                continue
        corrections.append(steering_text(item))
    return corrections


def search_fields(run, corrections):
    proposal = (run.get("proposal") or {}).get("plan") or run.get("plan_proposal") or {}
    tasks = [*run.get("tasks", []), *proposal.get("tasks", [])]
    plan = [run.get("plan_summary"), proposal.get("summary"),
            *(task.get(key) for task in tasks for key in ("title", "instructions"))]
    errors = [run.get("error"), run.get("recovery_error"), *(task.get("error") for task in tasks)]
    return dict(prompt=str(run.get("prompt") or ""), summary=str(run.get("summary") or ""),
                plan="\n".join(str(value) for value in plan if value),
                error="\n".join(str(value) for value in errors if value), steering=corrections)


def summary(run: dict) -> dict:
    fields = ("id", "project_id", "status", "created_at", "finished_at", "mode", "runtime", "role", "requested_mode",
              "production_route", "computer_use", "computer_use_app", "expert_roles", "generation_options", "creation_stage", "validation_brief", "feedback_id", "runtime_version", "pause_reason",
              "conversation_id", "conversation_sequence", "queue_after_run_id", "purpose", "verification", "delivery_revision", "version_id", "admission_sequence")
    result = {key: run[key] for key in fields if key in run}
    if run.get("tuning_review") and not run.get("tuning_publication"):
        result["private_candidate"] = True
    for key in ("prompt", "plan_summary", "summary", "error", "recovery_error"):
        result[key] = str(run.get(key) or "")[:1000]
    result["tasks"] = [{key: task[key] for key in ("id", "title", "status", "role", "superseded") if key in task}
                       for task in run.get("tasks", [])]
    result["acceptance"] = {"scope": run["acceptance"].get("scope")} if run.get("acceptance") else None
    result["plan_proposal"] = {"summary": str(run["plan_proposal"].get("summary", ""))[:1000]} if run.get("plan_proposal") else None
    result["pending_calls"] = [{"reason": item.get("reason")} for item in run.get("pending_calls", [])]
    result["token_budget"] = {"blocked": bool((run.get("token_budget") or {}).get("blocked"))}
    return result


def event_seq(events) -> int:
    return max((event.get("seq", 0) for event in events
                if isinstance(event, dict) and type(event.get("seq")) is int), default=0)


def log_sequence_info(path: Path) -> tuple[int, bool]:
    highest = 0
    ordered = True
    if not path.exists():
        return highest, ordered
    with path.open("rb") as stream:
        for raw in stream:
            try:
                event = json.loads(raw)
            except (UnicodeDecodeError, json.JSONDecodeError):
                continue
            if isinstance(event, dict) and type(seq := event.get("seq")) is int:
                ordered &= seq >= highest
                highest = max(highest, seq)
    return highest, ordered


def log_high_water(path: Path) -> int:
    return log_sequence_info(path)[0]


def fingerprint(path: Path) -> list[int] | None:
    try:
        stat = path.stat()
        return [stat.st_mtime_ns, stat.st_size, stat.st_ctime_ns]
    except FileNotFoundError:
        return None


def encode_cursor(pid: str, run: dict, conversation_id=None) -> str:
    value = ([2, pid, conversation_id, run.get("conversation_sequence", 0), run["created_at"], run["id"]]
             if conversation_id is not None else [1, pid, run["created_at"], run["id"]])
    return base64.urlsafe_b64encode(json.dumps(value).encode()).decode().rstrip("=")


def decode_cursor(pid: str, cursor: str, conversation_id=None) -> tuple:
    try:
        if len(cursor) > 2048:
            raise ValueError()
        value = json.loads(base64.b64decode(cursor + "=" * (-len(cursor) % 4), altchars=b"-_", validate=True))
        if conversation_id is not None:
            if (not isinstance(value, list) or len(value) != 6 or value[:3] != [2, pid, conversation_id]
                    or type(value[3]) is not int or value[3] < 0
                    or not all(isinstance(item, str) and item for item in value[4:])):
                raise ValueError()
            return tuple(value[3:])
        if (not isinstance(value, list) or len(value) != 4 or value[:2] != [1, pid]
                or not all(isinstance(item, str) and item for item in value[2:])):
            raise ValueError()
        return value[2], value[3]
    except (ValueError, UnicodeDecodeError) as error:
        raise ValueError("运行历史分页游标无效，请刷新列表") from error


class RunIndex:
    def __init__(self, storage):
        self.storage = storage
        self.path = filesystem_path(storage.root.parent / "run-index.sqlite3")
        self.ready = False

    @contextmanager
    def connect(self, path=None):
        db = sqlite3.connect(str(path or self.path), timeout=10)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    @staticmethod
    def schema(db):
        db.execute("CREATE TABLE IF NOT EXISTS runs (pid TEXT, rid TEXT, created TEXT NOT NULL, status TEXT, "
                   "version INTEGER, summary TEXT NOT NULL, fingerprint TEXT, log_fingerprint TEXT, seq INTEGER NOT NULL, "
                   "corrections TEXT NOT NULL, search_fields TEXT NOT NULL, log_ordered INTEGER NOT NULL, PRIMARY KEY(pid, rid))")
        db.execute("CREATE INDEX IF NOT EXISTS runs_page ON runs(pid, created DESC, rid DESC)")
        db.execute("CREATE INDEX IF NOT EXISTS runs_status ON runs(pid, status)")
        db.execute("CREATE INDEX IF NOT EXISTS runs_id ON runs(rid)")
        db.execute(f"CREATE INDEX IF NOT EXISTS runs_completed ON runs(pid, {COMPLETION_TIME} DESC, rid DESC) WHERE status='completed'")
        db.execute(f"PRAGMA user_version={VERSION}")

    @staticmethod
    def put(db, run, meta_stat, log_stat, seq, ordered):
        corrections = "\n".join(active_corrections(run))
        db.execute("INSERT OR REPLACE INTO runs VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                   (run["project_id"], run["id"], run.get("created_at", ""), run.get("status"),
                    run.get("runtime_version"), json.dumps(summary(run), ensure_ascii=False),
                    json.dumps(meta_stat), json.dumps(log_stat), seq, "\n".join(active_corrections(run, project_only=True)),
                    json.dumps(search_fields(run, corrections), ensure_ascii=False), ordered))

    def reconcile(self, db):
        known = {(row["pid"], row["rid"]): row for row in db.execute("SELECT pid, rid, fingerprint, log_fingerprint, seq, log_ordered FROM runs")}
        count = 0
        paths = (path for project in filesystem_path(self.storage.root).glob("prj_*")
                 if (project / "project.json").is_file() for path in (project / "runs").glob("run_*.json"))
        for path in paths:
            pid, rid = path.parent.parent.name, path.stem
            old = known.pop((pid, rid), None)
            meta_stat = fingerprint(path)
            log = path.with_suffix(".events.jsonl")
            log_stat = fingerprint(log)
            if old and old["fingerprint"] == json.dumps(meta_stat) and old["log_fingerprint"] == json.dumps(log_stat):
                count += 1
                continue
            try:
                run = json.loads(path.read_text("utf-8"))
            except (FileNotFoundError, UnicodeDecodeError, json.JSONDecodeError):
                db.execute("DELETE FROM runs WHERE pid=? AND rid=?", (pid, rid))
                continue
            if not isinstance(run, dict):
                db.execute("DELETE FROM runs WHERE pid=? AND rid=?", (pid, rid))
                continue
            run.update(project_id=pid, id=rid)
            seq, ordered = ((old["seq"], old["log_ordered"]) if old and old["log_fingerprint"] == json.dumps(log_stat)
                            else log_sequence_info(log))
            self.put(db, run, meta_stat, log_stat, max(seq, event_seq(run.get("events", []))), ordered)
            count += 1
        db.executemany("DELETE FROM runs WHERE pid=? AND rid=?", known)
        return count

    def rebuild(self) -> int:
        """Publish a fully rebuilt cache atomically; never modify a run or its replay log."""
        with self.storage._lock:
            self.ready = False
            fd, name = tempfile.mkstemp(prefix=".run-index-", suffix=".sqlite3", dir=self.path.parent)
            os.close(fd)
            try:
                with self.connect(name) as db:
                    self.schema(db)
                    count = self.reconcile(db)
                os.replace(name, self.path)
            finally:
                Path(name).unlink(missing_ok=True)
            self.ready = True
            return count

    def ensure(self):
        if self.ready:
            return
        try:
            with self.connect() as db:
                version = db.execute("PRAGMA user_version").fetchone()[0]
                if version not in (0, VERSION):
                    raise ValueError("index version changed")
                if db.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                    raise ValueError("damaged index")
                self.schema(db)
                self.reconcile(db)
        except (sqlite3.DatabaseError, ValueError) as error:
            # Do not replace a database merely because another writer holds its lock.
            if isinstance(error, sqlite3.OperationalError) and "locked" in str(error):
                raise
            self.rebuild()
        self.ready = True

    def query(self, sql, args=()):
        with self.storage._lock:
            self.ensure()
            try:
                with self.connect() as db:
                    return db.execute(sql, args).fetchall()
            except sqlite3.DatabaseError:
                self.ready = False
                self.ensure()
                with self.connect() as db:
                    return db.execute(sql, args).fetchall()

    def saved(self, run, seq):
        # A not-yet-opened (or failed) cache will reconcile from authoritative files.
        if not self.ready:
            return
        path = filesystem_path(self.storage.project_dir(run["project_id"]) / "runs" / (run["id"] + ".json"))
        sequences = [event["seq"] for event in run.get("events", []) if type(event.get("seq")) is int]
        with self.connect() as db:
            prev = db.execute("SELECT log_ordered FROM runs WHERE pid=? AND rid=?", (run["project_id"], run["id"])).fetchone()
            ordered = (not prev or prev[0]) and all(a <= b for a, b in zip(sequences, sequences[1:]))
            self.put(db, run, fingerprint(path), fingerprint(path.with_suffix(".events.jsonl")), seq, ordered)

    def page(self, pid, *, limit=30, cursor=None, conversation_id=None, default_id=None, search=None):
        if not 1 <= limit <= 100:
            raise ValueError("每页运行记录数应在 1 到 100 之间")
        args = [pid]
        where = "pid=?"
        order = "created DESC, rid DESC"
        scope = conversation_id
        fields = "summary"
        if conversation_id is not None:
            where += " AND COALESCE(json_extract(summary, '$.conversation_id'), ?) = ?"
            args.extend([default_id, conversation_id])
            sequence = "COALESCE(json_extract(summary, '$.conversation_sequence'), 0)"
            order = sequence + " DESC, " + order
        if search is not None:
            search = search.strip()
            if not conversation_id or not 1 <= len(search) <= 200:
                raise ValueError("请在聊天中输入 1 到 200 个字符进行搜索")
            scope = conversation_id + ":" + hashlib.sha256(search.encode()).hexdigest()
            fields += ", search_fields"
            where += " AND EXISTS (SELECT 1 FROM json_each(runs.search_fields) WHERE instr(lower(value), lower(?)) > 0)"
            args.append(search)
        if cursor:
            values = decode_cursor(pid, cursor, scope)
            where += (f" AND ({sequence}, created, rid) < (?, ?, ?)" if conversation_id is not None
                      else " AND (created, rid) < (?, ?)")
            args.extend(values)
        rows = self.query(f"SELECT {fields} FROM runs WHERE {where} ORDER BY {order} LIMIT ?", [*args, limit + 1])
        items = [json.loads(row["summary"]) for row in rows[:limit]]
        next_cursor = encode_cursor(pid, items[-1], scope) if len(rows) > limit else None
        if search is not None:
            pattern = re.compile(re.escape(search), re.IGNORECASE | re.ASCII)
            hits = []
            for item, row in zip(items, rows):
                for field, value in json.loads(row["search_fields"]).items():
                    if match := pattern.search(value):
                        start, end = max(0, match.start() - 45), min(len(value), match.end() + 80)
                        hits.append(dict(id=item["id"], prompt=item["prompt"][:160], created_at=item["created_at"],
                                         field=field, excerpt=("…" if start else "") + value[start:end] + ("…" if end < len(value) else "")))
                        break
            items = hits
        return dict(items=items, next_cursor=next_cursor)

    def recent_completed(self, pid, limit):
        return [json.loads(row["summary"]) for row in self.query(
            f"SELECT summary FROM runs WHERE pid=? AND status='completed' ORDER BY {COMPLETION_TIME} DESC, rid DESC LIMIT ?",
            (pid, limit))]

    def active(self, pid=None, statuses=ACTIVE):
        where = "status IN (" + ",".join("?" for _ in statuses) + ")"
        args = list(statuses)
        if pid is not None:
            where += " AND pid=?"
            args.append(pid)
        return [json.loads(row["summary"]) for row in self.query(
            f"SELECT summary FROM runs WHERE {where} ORDER BY created DESC, rid DESC", args)]

    def latest_delivery(self, pid):
        # A rejected private tuning attempt must not displace the live version's verdict.
        rows = self.query("SELECT summary FROM runs WHERE pid=? AND "
            "COALESCE(json_extract(summary, '$.private_candidate'), 0)=0 ORDER BY "
            "COALESCE(json_extract(summary, '$.admission_sequence'), 0) DESC, created DESC, rid DESC LIMIT 1", (pid,))
        return json.loads(rows[0][0]) if rows else None

    def high_water(self) -> int:
        return self.query("SELECT COALESCE(MAX(seq), 0) FROM runs")[0][0]

    def sequence(self, pid, rid) -> int:
        rows = self.query("SELECT seq FROM runs WHERE pid=? AND rid=?", (pid, rid))
        return rows[0][0] if rows else 0
