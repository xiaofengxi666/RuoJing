"""Keep edit-time snapshots outside the agent's project for the WASD repair comparison."""
import json

from .events import EventBus
from .preview import ordinary_file


class WasdTrace(EventBus):
    def __init__(self, store, output):
        super().__init__()
        self.store = store
        self.output = output
        self.reads = set()
        self.read_calls = {}
        self.changed_tasks = set()
        self.snapshots = []
        self.incomplete = False

    def publish(self, type, project_id, data=None, **scope):
        event = super().publish(type, project_id, data, **scope)
        if not scope.get("run_id"):
            return event
        data = event["data"]
        task = (scope.get("task_id"), data.get("subagent_id"))
        call = (*task, data.get("call_id"))
        if type == "tool.started" and data.get("tool") == "read_file":
            try:
                self.read_calls[call] = json.loads(data["arguments"])["path"]
            except (KeyError, TypeError, ValueError):
                self.incomplete = True
        elif type == "file.changed":
            self.changed_tasks.add(task)
        elif type == "tool.completed":
            path = self.read_calls.pop(call, None)
            if path and data.get("ok"):
                self.reads.add(path.replace("\\", "/").removeprefix("./"))
            if task in self.changed_tasks:
                self.changed_tasks.remove(task)
                self.capture(project_id)
        return event

    def capture(self, pid):
        # Keep measurement failures out of the production tool outcome.
        if self.incomplete or len(self.snapshots) >= 24:
            self.incomplete = True
            return
        folder = self.output / f"edit-{len(self.snapshots) + 1:02}"
        try:
            root = self.store.game_dir(pid)
            size = 0
            for name in self.store.revision_files(pid, authoring_only=True):
                src = ordinary_file(root, name)
                size += src.stat().st_size
                if size > 8 * 1024 * 1024:
                    self.incomplete = True
                    return
                dest = folder / name
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(src.read_bytes())
        except (OSError, ValueError):
            self.incomplete = True
            return
        self.snapshots.append((folder, sorted(self.reads)))

    async def score(self, browser, groups):
        from .benchmark import evaluate
        for index, (folder, reads) in enumerate(self.snapshots, 1):
            verdict = await evaluate(browser, folder, self.output / f"check-{index:02}", groups)
            if not verdict["evaluated"]:
                break
            if verdict["passed"]:
                return dict(first_correct_edit=index, distinct_files_read=len(reads), paths=reads)
        return dict(first_correct_edit=None, distinct_files_read=None, paths=None)
