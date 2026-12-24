"""Replay the build-phase write batches of rounds eight and nine through starter_main.check. No inference.

Each run's files are rebuilt from its run-start version plus the archived write_file contents,
batch by batch, in a disposable folder. After every batch the current check runs with that
batch's calls and the file changes recorded so far, exactly as the agent loop calls it.
"""
import hashlib
import json
import shutil
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "core"))

from ruojing.llm import ToolCall  # noqa: E402
from ruojing.runtime import starter_main  # noqa: E402

ROUNDS = {"round8": ROOT / ".validation/f22c", "round9": ROOT / ".validation/f22d"}
CASES = ("loom", "radio", "stamp", "wind")
WRITES = starter_main.WRITES


def rows(path):
    return [json.loads(line) for line in path.read_bytes().splitlines() if line]


class Storage:
    def __init__(self, game):
        self.game = game

    def game_file_digest(self, pid, relative, *, verify_content=False):
        data = (self.game / relative).read_bytes()
        return hashlib.sha256(data).hexdigest(), len(data)

    def read_game_file(self, pid, relative):
        return (self.game / relative).read_text("utf8")


class Agent:
    def __init__(self, game):
        self.notes, self.events = [], []
        self.ctx = SimpleNamespace(services=SimpleNamespace(storage=Storage(game)), project_id="p",
                                   budget_phase=None, verification_revision=None, state={"file_changes": []},
                                   emit=lambda kind, data: self.events.append(data["kind"]))
        self.execution = {"step": 0}
        self.result = SimpleNamespace(diagnostics={})
        self._history = self.notes

    def _has_steering(self, interrupt_only=False):
        return False


def replay(folder, game):
    project, = (folder / "home/projects").iterdir()
    first = json.loads(min((project / "history/versions").glob("*.json"),
                           key=lambda p: json.loads(p.read_bytes())["created_at"]).read_bytes())
    assert first["kind"] == "run_start"
    for path, item in first["files"].items():
        (game / path).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(project / "history/objects" / item["hash"], game / path)
    agent = Agent(game)
    starter_main.remember(agent)
    assert agent.execution["starter_main"] == first["files"]["src/main.js"]["hash"]
    log, = (project / "runtime/rollouts").glob("*/*.jsonl")
    batches, phase = {}, {}
    for row in rows(log):
        if row["type"] == "checkpoint":
            data = row["data"]["execution"]
            phase.setdefault(data["step"], data.get("budget_phase"))
        if row["type"] == "tool.completed" and row["data"]["call"]["name"] in WRITES and row["data"]["ok"]:
            step = int(row["data"]["key"].split(":")[0])
            batches.setdefault(step, []).append(row["data"]["call"])
    trace = []
    for step, calls in sorted(batches.items()):
        if phase.get(step) not in (None, "build"):
            break
        for call in calls:
            args = json.loads(call["arguments"])
            target = game / args["path"]
            target.parent.mkdir(parents=True, exist_ok=True)
            if call["name"] == "write_file":
                target.write_text(args["content"], "utf8", newline="")
            else:
                # Any accepted edit changes the bytes; the replay only needs the digest to move.
                target.write_bytes(target.read_bytes() + b"\n// edited\n")
            changes = agent.ctx.state["file_changes"]
            if all(item["path"] != args["path"] for item in changes):
                changes.append({"path": args["path"], "deleted": False})
        agent.execution["step"] = step
        fired = starter_main.check(agent, [ToolCall(c["id"], c["name"], c["arguments"]) for c in calls])
        trace.append(dict(step=step, paths=[json.loads(c["arguments"])["path"] for c in calls], reminder=fired))
    main_written = any("src/main.js" in t["paths"] for t in trace)
    return dict(trace=trace, reminders=len(agent.notes), events=agent.events, main_written=main_written,
                reminder_step=agent.result.diagnostics.get("starter_main", {}).get("step"),
                loads_main=bool(starter_main.LOADS_MAIN.search((game / "index.html").read_text("utf8"))))


def main():
    out = {}
    for name, work in ROUNDS.items():
        for case in CASES:
            with TemporaryDirectory(dir=ROOT / ".validation") as tmp:
                out[f"{name}/{case}"] = replay(work / "runs" / case / "after", Path(tmp))
    assert all(r["reminders"] <= 1 for r in out.values())
    wind = out["round9/wind"]
    assert wind["reminder_step"] == 4 and not wind["main_written"]
    text = json.dumps(out, ensure_ascii=False, indent=1)
    print(text)
    (HERE / "evidence.json").write_text(text + "\n", "utf8")


if __name__ == "__main__":
    main()
