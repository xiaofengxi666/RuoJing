"""Replay four archived Web projects with a scripted maker. No model or network calls."""
import argparse
import asyncio
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "core" / "tests"))
from conftest import FakeModel, call, reply
from ruojing.delivery import current_delivery
from ruojing.playtest_assets import source_revision
from ruojing.playtest_evidence import timing_confirmed, verified_attempts
from ruojing.runtime.team import Team
from ruojing.services import Services
from ruojing.tools import builtin  # noqa: F401


def read(path):
    return json.loads(path.read_bytes())


def source(folder):
    base = ROOT / ".validation" / folder
    saved = base / "runs/loom/after"
    generation = read(saved / "generation.json")
    project = saved / "home/projects" / generation["project_id"]
    run = read(project / "runs" / (generation["run_id"] + ".json"))
    revision = source_revision(project / "game")
    audit = read(base / "audit/loom/after/results.json")
    if run["id"] != generation["run_id"] or revision != generation["final"] or revision != audit["revision"]:
        raise ValueError(f"{folder} archive mismatch")
    files = {key: (project / "game" / key).read_bytes().decode("utf8")
             for key in ("index.html", "style.css", "src/main.js")}
    return run["prompt"], revision, files


def timing(page):
    return [t["actual_ms"] for t in page.get("input_timing", [])]


async def replay(folder):
    goal, revision, files = source(folder)
    turns = 0

    def maker(messages, tools):
        nonlocal turns
        turns += 1
        if turns == 1:
            return reply("", *(call("write_file", path=k, content=v) for k, v in files.items()))
        return reply("请按实测记录核对交付。")

    with TemporaryDirectory(prefix="rj-loom-") as tmp:
        service = Services.create(Path(tmp), model=FakeModel(maker))
        try:
            service.settings.update(dict(
                llm=dict(model="deepseek-flash", vision_model="", max_tokens=32768),
                agent=dict(web_free_creation=True, web_game_mind=False, max_task_seconds=900)))
            pid = service.storage.create_project("历史计分复核", "web", "2d")["id"]
            team = Team(service)
            start = monotonic()
            run = team.start(pid, goal, mode="agent", creation_stage="deliver", quality="high",
                             max_run_tokens=200000, game_wiki_enabled=False, knowledge_enabled=False,
                             generation_options=dict(image=False, model3d=False))
            await team.active[run["id"]]
            elapsed = round(monotonic() - start, 1)
            if source_revision(service.storage.game_dir(pid)) != revision:
                raise ValueError(f"{folder} replay changed the game")
            task, = run["tasks"]
            accepted = current_delivery(service.storage, pid)["accepted"]
            rows = {r["id"]: r["status"] for r in task.get("qa", {}).get("acceptance_results", [])
                    if r["id"].startswith("rule_")}
            _, verified, problems = verified_attempts(service.storage, pid, task["playtests"])
            kept = {r["id"] for r in verified}
            reports = []
            for row in task["playtests"]:
                trial = row.get("capture_trial") or {}
                reports.append(dict(name=row["name"], device=row["device"], ok=row["ok"],
                                    pages=row.get("browser_runs", 1), effective=row["id"] in kept,
                                    values=[c.get("actual") for c in row["checks"]],
                                    targets=[s["at_ms"] for s in row["scenario"]["steps"] if s.get("at_ms") is not None],
                                    input_ms=timing(row), capture_ms=timing(trial),
                                    aligned=trial.get("aligned"), timing_confirmed=timing_confirmed(row)))
            if accepted:
                expected = {f"rule_{name}_{device}": "passed" for name in ("main", "window")
                            for device in ("desktop", "mobile")}
                if (problems or rows != expected or run["status"] != "completed" or not verified
                        or not all(r["ok"] and timing_confirmed(r) and r["revision"] == revision
                                   and r["run_id"] == run["id"] for r in verified)):
                    raise ValueError(f"{folder} accepted without complete evidence")
            print(folder, revision[:12], run["status"], rows, elapsed, flush=True)
            return dict(archive=folder, revision=revision, status=run["status"], accepted=accepted,
                        termination=task["termination_reason"], scripted_turns=turns, seconds=elapsed,
                        rules=rows, reports=reports)
        finally:
            service.preview.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--save", type=Path)
    parser.add_argument("--baseline", action="store_true", help="Wait for all control animations between beats")
    args = parser.parse_args()
    if args.baseline:
        from ruojing.playtesting import _InputTimeline
        _InputTimeline.sample_deadline = lambda self, steps, index: None
    results = [asyncio.run(replay(name)) for name in ("f22", "f22b", "f22c", "f22d")]
    if args.save:
        with args.save.open("x", encoding="utf8", newline="\n") as out:
            json.dump(dict(baseline=args.baseline, runs=results), out, ensure_ascii=False, indent=2)
            out.write("\n")
