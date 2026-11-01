"""Durable report work, independent of schedule dispatch and model execution."""
import json
import logging
from copy import deepcopy
from datetime import datetime, timedelta

from .history import HistoryError
from .storage import _write_json

logger = logging.getLogger(__name__)
RUN_FIELDS = ("id", "status", "prompt", "created_at", "finished_at", "summary", "error", "version_id",
              "routing", "usage", "session_model_calls")
TASK_FIELDS = ("title", "role", "status", "qa", "experience")
JOB_FIELDS = ("id", "name", "run_count", "max_runs", "enabled", "last_error", "next_run_at")


class ReportOutbox:
    def __init__(self, storage, reports):
        self.storage, self.reports = storage, reports

    def path(self, pid):
        return self.reports.root(pid) / "pending.json"

    def list(self, pid):
        path = self.path(pid)
        return json.loads(path.read_text("utf-8")) if path.exists() else []

    def enqueue(self, pid, job, run, stamp):
        """Persist the observed result before the schedule acknowledges its completion."""
        identity = f"{job['id']}:{job['run_count']}:{run['id']}:{run['status']}"
        with self.storage._lock:
            pending = self.list(pid)
            if any(item["id"] == identity for item in pending):
                return
            snapshot = {key: run[key] for key in RUN_FIELDS if key in run}
            snapshot["tasks"] = [{key: task[key] for key in TASK_FIELDS if key in task}
                                 for task in run.get("tasks", [])]
            pending.append(dict(id=identity, job={key: job[key] for key in JOB_FIELDS}, run=deepcopy(snapshot),
                                at=stamp.isoformat(), due=stamp.isoformat(), attempts=0, error=""))
            _write_json(self.path(pid), pending)

    def deliver(self, pid, stamp, settled):
        """Write reports, acknowledge their schedule links, then remove queued work.

        A retry after a write or acknowledgement failure reuses the report receipt.
        At most five reports are attempted per project and tick; failures back off to five minutes.
        """
        with self.storage._lock:
            pending = self.list(pid)
            due = [item for item in pending if datetime.fromisoformat(item["due"]) <= stamp][:5]
            for item in due:
                try:
                    entry = self.reports.write(pid, item["job"], item["run"],
                                               occurrence=item["job"]["run_count"], stamp=item["at"])
                    settled(entry)
                except (OSError, ValueError, KeyError, HistoryError) as error:
                    item["attempts"] += 1
                    item["error"] = str(error)[:500]
                    delay = min(300, 5 * 2 ** min(item["attempts"] - 1, 6))
                    item["due"] = (stamp + timedelta(seconds=delay)).isoformat()
                    logger.exception("Workspace report will retry: %s", item["id"])
                else:
                    pending.remove(item)
                _write_json(self.path(pid), pending)

    def summary(self, pid):
        items = self.list(pid)
        return [dict(run_id=item["run"]["id"], schedule_name=item["job"]["name"],
                     attempts=item["attempts"], error=item["error"], next_retry_at=item["due"])
                for item in items]
