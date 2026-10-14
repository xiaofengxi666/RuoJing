"""Durable per-agent execution journals. Completed tools are replayed as data."""
import hashlib
import json
import os
import re
import uuid
from pathlib import Path

from ..events import now
from ..storage import _atomic_write, safe_join


class JournalError(RuntimeError):
    pass


class RecoveryRequired(RuntimeError):
    def __init__(self, message, pending=()):
        super().__init__(message)
        self.pending = list(pending)


def rollout_dir(storage, project_id, run_id):
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", run_id):
        raise JournalError("运行标识无效，无法保存执行日志")
    return safe_join(storage.project_dir(project_id), f"runtime/rollouts/{run_id}")


class RunLease:
    """OS-held lock; process death releases it without a stale-lock timeout."""
    def __init__(self, root: Path):
        root.mkdir(parents=True, exist_ok=True)
        self.stream = (root / ".lock").open("a+b")
        try:
            if self.stream.seek(0, os.SEEK_END) == 0:
                self.stream.write(b"\0")
                self.stream.flush()
            self.stream.seek(0)
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(self.stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self.stream.close()
            raise RecoveryRequired("该运行正由另一个核心进程执行，请等待其结束。") from None

    def close(self):
        if not self.stream.closed:
            self.stream.close()


def saved_state(ctx):
    # These are runtime facts, never provider settings/secrets or executable objects.
    keys = ("file_revisions", "output_references", "engine_checks", "plan", "qa", "team_notes", "skill_loads",
            "knowledge_reads", "playtests", "experience")
    return {key: ctx.state[key] for key in keys if key in ctx.state}


def restore_state(ctx, state):
    for key, value in state.items():
        if key in {"team_notes", "skill_loads", "knowledge_reads"}:
            if key in ctx.state:
                merge_notes(ctx.state[key], value)
        elif key in {"file_revisions", "output_references", "engine_checks", "plan", "qa", "playtests", "experience"}:
            ctx.state[key] = json.loads(json.dumps(value))


def merge_notes(notes, additions):
    known = {json.dumps(note, sort_keys=True, ensure_ascii=False) for note in notes}
    for note in additions:
        identity = json.dumps(note, sort_keys=True, ensure_ascii=False)
        if identity not in known:
            notes.append(note)
            known.add(identity)


class SessionJournal:
    VERSION = 1

    def __init__(self, root: Path, identity: dict):
        self.identity = identity
        self.path = root / (hashlib.sha256(identity["session_id"].encode()).hexdigest() + ".jsonl")
        self.events = []
        self._tail = b""
        self._valid = b""
        if self.path.exists():
            self._read()
        if self.events and self.events[0]["data"] != {"version": self.VERSION, **identity}:
            raise JournalError("执行日志版本或所属任务不匹配，已停止恢复")

    @classmethod
    def existing(cls, path):
        try:
            with path.open("rb") as stream:
                first = json.loads(stream.readline())
            identity = {key: first["data"][key] for key in ("project_id", "run_id", "session_id", "role")}
        except (OSError, ValueError, KeyError, TypeError) as error:
            raise JournalError("执行日志头损坏，无法安全恢复") from error
        journal = cls(path.parent, identity)
        if journal.path != path:
            raise JournalError("执行日志路径与任务标识不匹配")
        return journal

    def _read(self):
        try:
            raw = self.path.read_bytes()
        except OSError as error:
            raise JournalError("无法读取执行日志，已停止恢复") from error
        lines = raw.splitlines(keepends=True)
        valid = []
        for index, line in enumerate(lines):
            if index == len(lines) - 1 and not line.endswith(b"\n"):
                self._tail = line  # Only an unterminated final record may be discarded.
                break
            try:
                event = json.loads(line)
                if event["seq"] != len(self.events) + 1 or not isinstance(event["data"], dict):
                    raise ValueError("invalid sequence")
                checksum = event.pop("checksum")
                if checksum != self._checksum(event):
                    raise ValueError("checksum mismatch")
                if event["type"] not in {"header", "checkpoint", "tool.started", "tool.completed", "tool.resolved", "finished"}:
                    raise ValueError("unknown event")
                if not self.events and event["type"] != "header":
                    raise ValueError("missing header")
                if self.events and event["type"] == "header":
                    raise ValueError("duplicate header")
                event["checksum"] = checksum
            except (ValueError, TypeError, KeyError) as error:
                raise JournalError(f"执行日志第 {index + 1} 行损坏，不能跳过执行记录") from error
            self.events.append(event)
            valid.append(line)
        self._valid = b"".join(valid)

    @staticmethod
    def _checksum(event):
        return hashlib.sha256(json.dumps(event, ensure_ascii=False, sort_keys=True).encode()).hexdigest()

    def append(self, kind, data):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            if self._tail:
                # Keep forensic bytes; normal journal writes never overwrite records.
                _atomic_write(self.path.with_suffix(f".torn-{uuid.uuid4().hex}.bin"), self._tail)
                _atomic_write(self.path, self._valid)
                self._tail = b""
        except OSError as error:
            raise JournalError("无法准备执行日志，已停止执行") from error
        if not self.events and kind != "header":
            self.append("header", {"version": self.VERSION, **self.identity})
        event = {"seq": len(self.events) + 1, "ts": now(), "type": kind, "data": data}
        event["checksum"] = self._checksum(event)
        encoded = (json.dumps(event, ensure_ascii=False) + "\n").encode()
        try:
            with self.path.open("ab") as stream:
                stream.write(encoded)
                stream.flush()
                os.fsync(stream.fileno())
        except OSError as error:
            # Do not retry in this instance: the last append may have partially landed.
            raise JournalError("执行日志未能持久保存，已停止执行，重启后需核对最后一次调用") from error
        self.events.append(json.loads(encoded))

    def latest(self, kind):
        return next((event["data"] for event in reversed(self.events) if event["type"] == kind), None)

    def tool_record(self, key):
        return next((event for event in reversed(self.events)
                     if event["type"].startswith("tool.") and event["data"]["key"] == key), None)

    def pending(self, registry):
        latest = {}
        for event in self.events:
            if event["type"].startswith("tool."):
                latest[event["data"]["key"]] = event
        return [
            {"session_id": self.identity["session_id"], "key": key,
             "tool": event["data"]["call"]["name"],
             "arguments": event["data"]["call"]["arguments"][:2000]}
            for key, event in latest.items()
            if event["type"] == "tool.started" and not registry.replay_safe(event["data"]["call"]["name"])
        ]

    def resolve(self, key, decision):
        event = self.tool_record(key)
        if not event or event["type"] != "tool.started" or decision not in {"retry", "skip"}:
            raise RecoveryRequired("待核对调用已改变，请刷新运行详情后重试")
        self.append("tool.resolved", {"key": key, "decision": decision})
