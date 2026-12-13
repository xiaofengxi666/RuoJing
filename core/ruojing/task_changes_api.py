"""Creator-authenticated task diff reads; this endpoint never applies a patch."""
from fastapi import APIRouter, HTTPException, Request

from .task_changes import net_changes, read_changes, summarize_task_hunks

router = APIRouter()


@router.get("/api/runs/{rid}/tasks/{tid}/changes")
def task_changes(request: Request, rid: str, tid: str):
    storage = request.app.state.services.storage
    try:
        run = storage.find_run(rid, include_events=False)
        if not any(task["id"] == tid for task in run.get("tasks", [])):
            raise KeyError(tid)
        with storage._lock:
            result = read_changes(storage, run["project_id"], run["id"], tid)
            hunk_summary = summarize_task_hunks(result, storage=storage, pid=run["project_id"])
        return {
            **result,
            "net_changes": net_changes(result),
            "hunk_summary": hunk_summary,
            "run_id": run["id"],
            "task_id": tid,
        }
    except KeyError:
        raise HTTPException(404, "运行或任务不存在") from None
    except (OSError, ValueError):
        raise HTTPException(422, "任务差异无法读取，请检查项目记录") from None
