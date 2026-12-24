"""Replay only archived Web authoring calls in disposable projects. The model is a local script."""
import argparse
import asyncio
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[3]
ARCHIVE = ROOT / ".validation/pw24"
PREVIOUS = Path(__file__).resolve().parent.parent / "paired-web-20261224"
sys.path[:0] = [str(ROOT / "core"), str(ROOT / "core/tests")]

from conftest import FakeModel, reply
from ruojing import tools
from ruojing.delivery import current_delivery
from ruojing.llm import ToolCall
from ruojing.playtest_assets import source_revision
from ruojing.playtest_evidence import playtest_status, timing_confirmed, verified_attempts
from ruojing.runtime import rule_evidence
from ruojing.runtime.team import Team
from ruojing.services import Services
from ruojing.tools.playtest import used_playtest_pages


def read(path):
    return json.loads(path.read_text("utf8"))


def archive(number):
    job = next(j for j in read(ARCHIVE / "frozen.json")["jobs"] if int(j["id"]) == number)
    row = next(r for r in read(PREVIOUS / "runs.json") if int(r["id"]) == number)
    folder = ARCHIVE / "runs" / job["id"]
    gen = read(folder / "generation.json")
    project = folder / "home/projects" / gen["project_id"]
    original = read(project / "runs" / (gen["run_id"] + ".json"))
    if (source_revision(project / "game") != gen["final"] or gen["final"] != row["revision"]
            or original["prompt"] != job["prompt"] or job["max_run_tokens"] != 200000):
        raise ValueError("Archive mismatch")
    ledger = read(project / "runtime/rollouts" / gen["run_id"] / "budget.json")["data"]
    # Stop after the last build or repair call. The old verification requests were
    # responses to different observations and must not supply new evidence.
    actions = [entry["reply"] for entry in ledger["entries"] if entry["phase"] in {"build", "repair"}]
    return job, row, actions


async def replay(number, work):
    job, row, actions = archive(number)
    turns = []

    def script(messages, tools):
        index = len(turns)
        shown = {t["function"]["name"] for t in tools}
        if index >= job["max_requests"]:
            raise AssertionError("Unexpected request")
        if index < len(actions):
            action = actions[index]
            calls = [ToolCall(**c) for c in action["tool_calls"]]
            allowed = {"read_file", "write_file", "edit_file", "engine_validate", "engine_run", "play_game"}
            if not {c.name for c in calls} <= allowed & shown:
                raise ValueError("Archived call no longer available")
            turns.append([c.name for c in calls])
            result = reply("", *calls)
            result.usage = {k: action["usage"][k] for k in ("prompt_tokens", "completion_tokens")}
            return result
        turns.append(["text" if tools else "short_text"])
        return reply("请按当前工程和实测记录核对交付，未核实的项目保留未验证。")

    model = FakeModel(script)
    service = Services.create(work, model=model)
    try:
        limits = [dict(pattern=job["model"], vision=True, context_window=1048576, max_output=job["max_tokens"])]
        service.settings.update(dict(engines=dict(browser_path=job["browser"]),
            llm=dict(model=job["model"], vision_model="", model_limits=limits, max_tokens=job["max_tokens"]),
            agent=dict(max_task_seconds=job["timeout"], max_run_tokens=job["max_run_tokens"],
                       budget_cost_weighted=False, native_image_input=True, web_free_creation=True,
                       web_game_mind=False, web_game_mind_draft=False)))
        store = service.storage
        pid = store.create_project(job["case"], "web", "2d")["id"]
        service.ensure_scaffold(pid)
        if store.game_revision(pid) != row["initial"]:
            raise ValueError("Scaffold changed")
        team = Team(service)
        run = team.start(pid, job["prompt"], mode="agent", quality="high", creation_stage="deliver",
                         game_wiki_enabled=False, knowledge_enabled=False,
                         generation_options=dict(image=False, model3d=False))
        await team.active[run["id"]]
        task, = run["tasks"]
        diag = task["diagnostics"]
        final = store.game_revision(pid, verify_content=True)
        plays = task.get("playtests", [])
        if final != row["revision"] or len(turns) < len(actions):
            raise ValueError((number, "Different final project", final, turns, task.get("error"),
                              diag.get("budget_phases"), diag.get("play_budget")))
        pages = used_playtest_pages(dict(playtests={r["id"]: r for r in plays}))
        _, reports, invalid = verified_attempts(store, pid, [p for p in plays if p["revision"] == final])
        if (invalid or pages > 12 or run["token_budget"]["used"] > job["max_run_tokens"]
                or len(model.requests) != len(turns)):
            raise ValueError("Evidence or budget mismatch")
        verdicts = rule_evidence.results(run, reports, final)
        handoff = diag.get("verification_finish")
        windows = []
        for report in reports:
            if report["scenario"]["name"].startswith("首窗"):
                windows.append(dict(device=report["device"], status=playtest_status(report),
                                    timing=timing_confirmed(report),
                                    input_lag_ms=[t["late_ms"] for t in report["input_timing"]],
                                    capture_lag_ms=[t["late_ms"] for t in
                                                    report.get("capture_trial", {}).get("input_timing", ())],
                                    hits=[c["actual"] for c in report["checks"]
                                          if c["path"] == run["game_production"]["play_rules"]["counter"]]))
        decisions = []
        for plan in [*diag.get("play_budget_history", []), diag.get("play_budget")]:
            if plan and (tokens := plan["tokens"]):
                decisions.append(dict(phase=plan["phase"], on_final=plan["revision"] == final,
                                      pages_left=plan["available"], pages_missing=plan["needed"],
                                      available=tokens["available"], estimated=tokens["estimated"]))
        accepted = (current_delivery(store, pid) or {}).get("accepted", False)
        if accepted and (not verdicts or any(r["status"] != "passed" for r in verdicts)):
            raise ValueError("Delivery without mandatory evidence")
        return dict(id=job["id"], revision=final, scripted_turns=len(turns), pages=pages,
                    before_final=sum(p.get("browser_runs", 1) for p in plays if p["revision"] != final),
                    final_checks={r["id"]: r["status"] for r in verdicts}, windows=windows,
                    replay=[r["status"] for r in (diag.get("play_repair") or {}).get("replays", ())],
                    short_text=bool(handoff and ["short_text"] in turns),
                    short_from=handoff and handoff.get("from_phase", "verify"), decisions=decisions,
                    short_available=handoff and handoff["available"],
                    phase_tokens=run["token_budget"]["phase_used"], accepted=accepted,
                    independent_prior=[row["passed_routes"], row["routes"]])
    finally:
        service.preview.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("numbers", type=int, nargs="*", default=[25, 29, 8, 32])
    parser.add_argument("--save", type=Path)
    opts = parser.parse_args()
    results = []
    for number in opts.numbers:
        if number not in {25, 29, 8, 32}:
            raise ValueError("Unknown case")
        with TemporaryDirectory(dir=ROOT / ".validation") as directory:
            results.append(asyncio.run(replay(number, Path(directory))))
        print(json.dumps(results[-1], ensure_ascii=False), flush=True)
    if opts.save:
        with opts.save.open("x", encoding="utf8") as out:
            json.dump(results, out, ensure_ascii=False, indent=2)
            out.write("\n")
