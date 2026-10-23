"""Read an immutable slice of a run's event log without resuming any work."""
import json

from fastapi import APIRouter, HTTPException, Request

from .paths import filesystem_path

router = APIRouter()
MAX_REPLAY_BYTES = 32 * 1024 * 1024


@router.get("/api/runs/{rid}/replay")
def run_replay(request: Request, rid: str):
    storage = request.app.state.services.storage
    # Resolve through run identity validation, never accept a caller-supplied path.
    try:
        run = storage.find_run(rid, include_events=False)
        path = filesystem_path(storage.project_dir(run["project_id"]) / "runs" / f"{rid}.events.jsonl")
        if path.is_file():
            with path.open("rb") as stream:
                # Freeze the byte boundary: a live run can keep appending after this read.
                size = stream.seek(0, 2)
                if size > MAX_REPLAY_BYTES:
                    raise HTTPException(413, "运行日志超过 32 MB，暂不支持在浏览器中回放。")
                stream.seek(0)
                raw = stream.read(size)
            try:
                log = raw.decode("utf-8-sig")
            except UnicodeDecodeError:
                raise HTTPException(422, "运行日志不是有效的 UTF-8 文件。") from None
            source = "events.jsonl"
        else:
            # Older versions embedded at most a bounded history in the run JSON.
            log = "".join(json.dumps(event, ensure_ascii=False) + "\n" for event in run.get("events", []))
            if len(log.encode("utf-8")) > MAX_REPLAY_BYTES:
                raise HTTPException(413, "运行日志超过 32 MB，暂不支持在浏览器中回放。")
            source = "legacy" if log else "missing"
    except KeyError:
        raise HTTPException(404, "运行不存在") from None
    except (OSError, ValueError):
        raise HTTPException(422, "无法读取运行日志，请检查运行记录是否完整。") from None
    # Final tasks/results/usage must never seed the historical projection.
    metadata = {key: run.get(key) for key in ("id", "project_id", "prompt", "created_at")}
    return {"version": 1, "run": metadata, "source": source, "jsonl": log}
