"""Read-only replay of a frozen byte boundary. The manifest addresses immutable ranges by hash."""
import hashlib
import io
import json
import os
from contextlib import contextmanager
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Query, Request, Response

from .paths import filesystem_path
from .storage import event_log_lines

router = APIRouter()
MAX_REPLAY_BYTES = 32 * 1024 * 1024  # V1 inline responses only
PAGE_BYTES = 512 * 1024
PAGE_EVENTS = 512
MAX_SEQ = 2**53 - 1
STATE_EVENTS = {"run.status", "run.budget", "plan.created", "plan.proposed", "task.status", "subagent.status", "task.execution_plan"}


def _invalid_constant(value):
    raise ValueError(value)


@contextmanager
def _source(request, rid):
    storage = request.app.state.services.storage
    try:
        run = storage.find_run(rid, include_events=False)
        path = filesystem_path(storage.project_dir(run["project_id"]) / "runs" / f"{rid}.events.jsonl")
        metadata = {key: run.get(key) for key in ("id", "project_id", "prompt", "created_at")}
        if path.is_file():
            with path.open("rb") as stream:
                yield metadata, "events.jsonl", stream, os.fstat(stream.fileno()).st_size
        else:
            raw = b"".join((json.dumps(event, ensure_ascii=False) + "\n").encode() for event in run.get("events", []))
            with io.BytesIO(raw) as stream:
                yield metadata, "legacy" if raw else "missing", stream, len(raw)
    except KeyError:
        raise HTTPException(404, "运行不存在") from None
    except OSError:
        raise HTTPException(409, "运行日志在读取期间改变，请重新读取本次运行。") from None
    except ValueError:
        raise HTTPException(422, "无法读取运行日志，请检查运行记录是否完整。") from None


def _event(raw, line):
    value = json.loads(raw.decode("utf-8-sig" if line == 1 else "utf-8"), parse_constant=_invalid_constant)
    if not isinstance(value, dict):
        raise ValueError
    seq = value.get("seq")
    if (type(seq) not in (int, float) or not 1 <= seq <= MAX_SEQ or int(seq) != seq
            or not all(isinstance(value.get(k), str) and value[k] for k in ("ts", "type", "run_id", "project_id"))
            or not isinstance(value.get("data"), dict)
            or any(value.get(k) is not None and not isinstance(value[k], str) for k in ("task_id", "agent"))):
        raise ValueError
    timestamp = datetime.fromisoformat(value["ts"])
    if timestamp.tzinfo is None:
        timestamp = timestamp.replace(tzinfo=timezone.utc)
    delta = timestamp - datetime(1970, 1, 1, tzinfo=timezone.utc)
    ms = (delta.days * 86400 + delta.seconds) * 1000 + delta.microseconds // 1000
    event = {key: value[key] for key in ("seq", "ts", "type", "run_id", "project_id", "data")}
    event.update(agent=value.get("agent") or None, task_id=value.get("task_id") or None)
    return event, ms


def _manifest(metadata, source, stream, boundary):
    # Retain positions and clocks only. Payloads, including tool results, stay in the log.
    entries = {}
    invalid = duplicates = previous = 0
    bad_lines = []
    reordered = False
    first_seq, starts_queued = MAX_SEQ + 1, False
    for line, (offset, raw) in enumerate(event_log_lines(stream, boundary), 1):
        if not raw.strip() or line == 1 and not raw.removeprefix(b"\xef\xbb\xbf").strip():
            continue
        try:
            event, ms = _event(raw, line)
        except (ValueError, OverflowError, OSError, RecursionError):
            invalid += 1
            if len(bad_lines) < 8:
                bad_lines.append(str(line))
            continue
        if (event["run_id"], event["project_id"]) != (metadata["id"], metadata["project_id"]):
            raise HTTPException(422, f"第 {line} 行属于另一运行；请提供单次运行的日志。")
        seq = int(event["seq"])
        if seq in entries:
            pos, length, _, original_line, *_ = entries[seq]
            stream.seek(pos)
            original, _ = _event(stream.read(length), original_line)
            stream.seek(offset + len(raw))
            if json.dumps(original, ensure_ascii=False, sort_keys=True) != json.dumps(event, ensure_ascii=False, sort_keys=True):
                raise HTTPException(422, f"事件序号 {seq} 存在冲突（第 {original_line}、{line} 行），无法确定回放顺序。")
            duplicates += 1
            continue
        kind = event["type"]
        entries[seq] = (offset, len(raw), ms, line, kind)
        reordered |= seq < previous
        previous = seq
        if seq < first_seq:
            first_seq, starts_queued = seq, event["type"] == "run.status" and event["data"].get("status") == "queued"

    warnings = []
    if invalid:
        location = "、".join(bad_lines) + (" 等" if invalid > len(bad_lines) else "")
        warnings.append(f"已跳过 {invalid} 行损坏或格式不符的记录（第 {location} 行），回放可能不完整。")
        if not entries:
            raise HTTPException(422, "未找到有效的运行事件。" + warnings[0])
    if duplicates:
        warnings.append(f"已合并 {duplicates} 条完全相同的重复事件。")
    if reordered:
        warnings.append("日志行存在乱序，已按事件序号排列。")
    start_ms = entries[first_seq][2] if entries else 0
    elapsed = 0
    reversed_clock = False
    pages, ranges = [], []
    count = size = model_calls = 0
    plain_feed = True
    has_state = False

    def finish_page():
        chunks = []
        for offset, length in ranges:
            stream.seek(offset)
            while length:
                n = min(PAGE_BYTES, length)
                data = stream.read(n)
                if len(data) != n:
                    raise OSError("运行日志在生成回放目录期间被截短")
                chunks.append([offset, n, hashlib.sha256(data).hexdigest()])
                offset += n
                length -= n
        pages.append(dict(count=count, end_time=elapsed, ranges=chunks, has_state=has_state,
                          model_calls=model_calls, plain_feed=plain_feed))

    for seq in sorted(entries):
        offset, length, ms, _, kind = entries[seq]
        if count and (count >= PAGE_EVENTS or size + length > PAGE_BYTES):
            finish_page()
            count = size = model_calls = 0
            plain_feed = True
            has_state = False
            ranges = []
        reversed_clock |= ms - start_ms < elapsed
        elapsed = max(elapsed, ms - start_ms)
        if ranges and sum(ranges[-1]) == offset:
            ranges[-1][1] += length
        else:
            ranges.append([offset, length])
        count += 1
        size += length
        has_state |= kind in STATE_EVENTS
        model_calls += kind == "agent.model_call"
        plain_feed &= kind in {"log", "agent.model_call", "file.changed"}
    if count:
        finish_page()
    if reversed_clock:
        warnings.append("记录时间曾回退，时间线按事件顺序对齐。")
    if entries and not starts_queued:
        warnings.append("日志可能缺少开头，仅展示已记录的状态。")
    return dict(version=2, run=metadata, source=source, boundary=boundary, start_ms=start_ms,
                total=len(entries), pages=pages, warnings=warnings)


@router.get("/api/runs/{rid}/replay")
def run_replay(request: Request, rid: str, paged: bool = False):
    with _source(request, rid) as (metadata, source, stream, boundary):
        if paged or boundary > MAX_REPLAY_BYTES:
            return _manifest(metadata, source, stream, boundary)
        try:
            log = stream.read(boundary).decode("utf-8-sig")
        except UnicodeDecodeError:
            raise HTTPException(422, "运行日志不是有效的 UTF-8 文件。") from None
        return {"version": 1, "run": metadata, "source": source, "jsonl": log}


@router.get("/api/runs/{rid}/replay/page")
def run_replay_page(request: Request, rid: str, offset: int = Query(ge=0), length: int = Query(gt=0, le=PAGE_BYTES),
                    boundary: int = Query(ge=0), digest: str = Query(pattern="^[0-9a-f]{64}$")):
    with _source(request, rid) as (_, _, stream, current_size):
        if offset + length <= boundary <= current_size:
            stream.seek(offset)
            data = stream.read(length)
            if len(data) == length and hashlib.sha256(data).hexdigest() == digest:
                return Response(data, media_type="application/octet-stream")
        raise HTTPException(409, "回放快照的日志内容已改变，请重新读取本次运行。")
