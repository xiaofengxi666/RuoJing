"""Deterministic, replayable workflow step journal with torn-tail recovery.

Clean-room Python implementation inspired by Grok Build's xai-workflow journal:
- Every host/stage step is keyed by a dense 0-based sequence number and a
  canonical SHA-256 request hash.
- Replaying a recorded step verifies (kind, req_hash) and returns the cached
  result without re-executing side effects; any mismatch raises
  JournalDivergenceError.
- Loading an interrupted JSONL journal safely truncates an incomplete trailing
  line while preserving all committed entries.
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Awaitable, Callable

from ..paths import filesystem_path

MAX_JOURNAL_BYTES = 16 * 1024 * 1024
MAX_JOURNAL_ENTRIES = 10_000


class WorkflowJournalError(RuntimeError):
    """Base error for workflow journal persistence and deterministic replay."""


class JournalParseError(WorkflowJournalError):
    def __init__(self, line: int, detail: str):
        self.line = line
        super().__init__(f"workflow journal parse error at line {line}: {detail}")


class JournalLimitError(WorkflowJournalError):
    pass


class JournalSequenceError(WorkflowJournalError):
    def __init__(self, expected: int, actual: int):
        self.expected = expected
        self.actual = actual
        super().__init__(f"workflow journal sequence gap: expected {expected}, found {actual}")


class JournalDivergenceError(WorkflowJournalError):
    def __init__(self, seq: int, kind: str, detail: str = ""):
        self.seq = seq
        self.kind = kind
        suffix = f": {detail}" if detail else ""
        super().__init__(f"workflow replay divergence at seq {seq} ({kind}){suffix}")


@dataclass(frozen=True)
class WorkflowJournalEntry:
    seq: int
    kind: str
    req_hash: str
    result: Any
    at_ms: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "seq": self.seq,
            "kind": self.kind,
            "req_hash": self.req_hash,
            "result": self.result,
            "at_ms": self.at_ms,
        }

    @classmethod
    def from_dict(cls, raw: Any) -> "WorkflowJournalEntry":
        if not isinstance(raw, dict):
            raise ValueError("entry must be a JSON object")
        seq = raw.get("seq")
        kind = raw.get("kind")
        req_hash = raw.get("req_hash")
        at_ms = raw.get("at_ms", 0)
        if type(seq) is not int or seq < 0:
            raise ValueError("invalid seq")
        if not isinstance(kind, str) or not kind:
            raise ValueError("invalid kind")
        if not isinstance(req_hash, str) or not req_hash:
            raise ValueError("invalid req_hash")
        if type(at_ms) is not int or at_ms < 0:
            raise ValueError("invalid at_ms")
        if "result" not in raw:
            raise ValueError("missing result")
        return cls(seq=seq, kind=kind, req_hash=req_hash, result=raw["result"], at_ms=at_ms)


def request_hash(kind: str, payload: Any) -> str:
    """Canonical SHA-256 digest of a workflow step kind and JSON-serializable payload."""
    encoded = json.dumps(
        {"kind": kind, "payload": payload},
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


class WorkflowJournal:
    def __init__(
        self,
        path: Path | None = None,
        *,
        entries: list[WorkflowJournalEntry] | None = None,
        size_bytes: int = 0,
        max_bytes: int = MAX_JOURNAL_BYTES,
        max_entries: int = MAX_JOURNAL_ENTRIES,
    ):
        self.path = filesystem_path(path) if path is not None else None
        self._entries: list[WorkflowJournalEntry] = list(entries or ())
        self._bytes = size_bytes
        self.max_bytes = max_bytes
        self.max_entries = max_entries

    @classmethod
    def load(
        cls,
        path: Path,
        *,
        max_bytes: int = MAX_JOURNAL_BYTES,
        max_entries: int = MAX_JOURNAL_ENTRIES,
    ) -> "WorkflowJournal":
        target = filesystem_path(path)
        if not target.exists():
            return cls(target, max_bytes=max_bytes, max_entries=max_entries)
        file_size = target.stat().st_size
        if file_size > max_bytes:
            raise JournalLimitError(f"workflow journal exceeds {max_bytes} bytes ({file_size})")
        raw = target.read_bytes()
        entries: list[WorkflowJournalEntry] = []
        offset = 0
        line_no = 0
        valid_bytes = len(raw)
        while offset < len(raw):
            line_no += 1
            newline = raw.find(b"\n", offset)
            if newline < 0:
                tail = raw[offset:]
                if not tail.strip():
                    cls._truncate(target, offset)
                    valid_bytes = offset
                    break
                try:
                    parsed = WorkflowJournalEntry.from_dict(json.loads(tail.decode("utf-8")))
                except (UnicodeDecodeError, ValueError):
                    # Crash mid-write: drop only the incomplete trailing line.
                    cls._truncate(target, offset)
                    valid_bytes = offset
                    break
                cls._validate_next(entries, parsed, max_entries)
                entries.append(parsed)
                with target.open("ab") as handle:
                    handle.write(b"\n")
                    handle.flush()
                    os.fsync(handle.fileno())
                valid_bytes += 1
                break
            line = raw[offset:newline]
            offset = newline + 1
            if not line.strip():
                continue
            try:
                parsed = WorkflowJournalEntry.from_dict(json.loads(line.decode("utf-8")))
            except (UnicodeDecodeError, ValueError) as exc:
                raise JournalParseError(line_no, str(exc)) from exc
            cls._validate_next(entries, parsed, max_entries)
            entries.append(parsed)
        return cls(
            target,
            entries=entries,
            size_bytes=valid_bytes,
            max_bytes=max_bytes,
            max_entries=max_entries,
        )

    @staticmethod
    def _truncate(path: Path, size: int) -> None:
        with path.open("r+b") as handle:
            handle.truncate(size)
            handle.flush()
            os.fsync(handle.fileno())

    @staticmethod
    def _validate_next(
        entries: list[WorkflowJournalEntry],
        entry: WorkflowJournalEntry,
        max_entries: int,
    ) -> None:
        if len(entries) >= max_entries:
            raise JournalLimitError(f"workflow journal exceeded {max_entries} entries")
        expected = len(entries)
        if entry.seq != expected:
            raise JournalSequenceError(expected, entry.seq)

    @property
    def entries(self) -> tuple[WorkflowJournalEntry, ...]:
        return tuple(self._entries)

    def __len__(self) -> int:
        return len(self._entries)

    def covers(self, seq: int) -> bool:
        return 0 <= seq < len(self._entries)

    def replay(self, seq: int, kind: str, payload: Any) -> Any:
        if not self.covers(seq):
            raise JournalSequenceError(len(self._entries), seq)
        entry = self._entries[seq]
        expected_hash = request_hash(kind, payload)
        if entry.kind != kind:
            raise JournalDivergenceError(seq, kind, f"recorded kind was {entry.kind!r}")
        if entry.req_hash != expected_hash:
            raise JournalDivergenceError(seq, kind, "request payload hash mismatch")
        return copy.deepcopy(entry.result)

    def append(self, seq: int, kind: str, payload: Any, result: Any) -> WorkflowJournalEntry:
        if seq != len(self._entries):
            raise JournalSequenceError(len(self._entries), seq)
        if len(self._entries) >= self.max_entries:
            raise JournalLimitError(f"workflow journal exceeded {self.max_entries} entries")
        entry = WorkflowJournalEntry(
            seq=seq,
            kind=kind,
            req_hash=request_hash(kind, payload),
            result=copy.deepcopy(result),
            at_ms=int(time.time() * 1000),
        )
        line = (json.dumps(entry.to_dict(), ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
        if self._bytes + len(line) > self.max_bytes:
            raise JournalLimitError(f"appending seq {seq} would exceed {self.max_bytes} bytes")
        if self.path is not None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("ab") as handle:
                handle.write(line)
                handle.flush()
                os.fsync(handle.fileno())
        self._entries.append(entry)
        self._bytes += len(line)
        return entry

    def step(self, seq: int, kind: str, payload: Any, fn: Callable[[], Any]) -> Any:
        if self.covers(seq):
            return self.replay(seq, kind, payload)
        result = fn()
        self.append(seq, kind, payload, result)
        return copy.deepcopy(result)

    async def async_step(self, seq: int, kind: str, payload: Any, fn: Callable[[], Awaitable[Any]]) -> Any:
        if self.covers(seq):
            return self.replay(seq, kind, payload)
        result = await fn()
        self.append(seq, kind, payload, result)
        return copy.deepcopy(result)
