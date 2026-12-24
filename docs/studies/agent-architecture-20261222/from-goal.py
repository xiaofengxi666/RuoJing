"""Replay the archived plain-language brief. The scripted author supplies only a Web entry."""
import argparse
import asyncio
import hashlib
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "core" / "tests"))
from conftest import FakeModel, call, reply
from ruojing.delivery import current_delivery
from ruojing.runtime.team import Team
from ruojing.services import Services
from ruojing.tools import builtin  # noqa: F401


async def exercise(service, goal):
    project = service.storage.create_project("自动规则复核", "web", "2d")
    team = Team(service)
    run = team.start(project["id"], goal, mode="agent", creation_stage="deliver", quality="high",
                     game_wiki_enabled=False, knowledge_enabled=False, generation_options=dict(image=False, model3d=False))
    await team.active[run["id"]]
    task, = run["tasks"]
    log = task["diagnostics"].get("paired_play", [])
    rules = run["game_production"].get("play_rules")
    print("run", run["status"], run.get("error"), rules, flush=True)
    print("schedule", [(p["status"], p.get("device"), p.get("source")) for p in log], flush=True)
    reports = []
    for row in task["playtests"]:
        view = dict(device=row["device"], name=row["name"], pages=row.get("browser_runs", 1),
                    values=[c.get("actual") for c in row["checks"]], actions=row.get("input_actions"),
                    input_ms=[t["actual_ms"] for t in row.get("input_timing", ())],
                    aligned=(row.get("capture_trial") or {}).get("aligned"), ok=row["ok"])
        print(view, flush=True)
        reports.append(view)
    expected = [["playing", 1, 2, 3, "done", "playing", "done", 0]] * 2 + [["playing", 0, 1, 1]] * 2
    if (not rules or run["status"] != "completed" or len(log) != 4
            or not current_delivery(service.storage, run["project_id"])["accepted"]
            or not all(p.get("source") == "requirement" and p["status"] == "passed" for p in log)
            or [r["device"] for r in reports] != ["desktop", "mobile"] * 2
            or [r["values"] for r in reports] != expected
            or not all(r["ok"] and r["aligned"] for r in reports)):
        raise ValueError("Missing or unexpected browser evidence")
    return dict(status=task["termination_reason"], rules=rules, reports=reports)


def run():
    cases = json.loads((HERE.parent / "fresh-delivery-20261221/cases.json").read_bytes())
    goal = cases["common"] + cases["cases"]["loom"]["task"]
    source = (HERE.parent / "verification-play-live-20261222/loom.html").read_text(encoding="utf8")
    turns = []

    def author(messages, tools):
        turns.append(len(messages))
        if len(turns) == 1:
            return reply("", call("write_file", path="index.html", content=source))
        return reply("请按实测记录核对交付。")

    with TemporaryDirectory(prefix="rj-rules-", dir=ROOT) as temp:
        service = Services.create(Path(temp), model=FakeModel(author))
        service.settings.update(dict(llm=dict(model="deepseek-flash", vision_model="", max_tokens=65536)))
        try:
            result = asyncio.run(exercise(service, goal))
        finally:
            service.preview.close()
    return dict(source=hashlib.sha256(source.encode()).hexdigest(), goal=goal, scripted_turns=len(turns), **result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--save", type=Path)
    args = parser.parse_args()
    result = run()
    if args.save:
        with args.save.open("x", encoding="utf8", newline="\n") as out:
            json.dump(result, out, indent=2, ensure_ascii=False)
            out.write("\n")
