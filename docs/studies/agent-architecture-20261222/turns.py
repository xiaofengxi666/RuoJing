"""Run the native Web maker on the archived wind game and a one-condition regression."""
import argparse
import asyncio
import base64
import hashlib
import json
import re
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "core/tests"))
from conftest import FakeModel, call, reply
from ruojing.delivery import current_delivery
from ruojing.playtest_assets import source_revision
from ruojing.runtime.team import Team
from ruojing.services import Services
from ruojing.tools import builtin  # noqa: F401

GAME = HERE.parent / "verification-play-live-20261222/wind.html"
SOURCE = "137706fd6d3d3f872d813a6fd14c8594d99d0181e7d34950c43793b4ae155772"
REVISION = "267adc6d4a15da8bc7b5a422e17669f7c03213e0d2f3be68a8e0ddc7775f1114"


def original():
    """Reverse report.py's inlining. The ordinary project template supplies the vendor modules."""
    page = GAME.read_bytes()
    if hashlib.sha256(page).hexdigest() != SOURCE:
        raise ValueError("Check the reference game before replay")
    html = page.decode()
    css, = re.findall(r"<style>(.*?)</style>", html, re.S)
    main, = re.findall(r'<script type="module">(.*?)</script>', html, re.S)
    html = html.replace("<style>" + css + "</style>", '<link rel="stylesheet" href="style.css">')
    html = html.replace('<script type="module">' + main + "</script>", '<script type="module" src="src/main.js"></script>')

    def embedded(text, mime):
        url, = re.findall(r"data:" + re.escape(mime) + ";base64,[A-Za-z0-9/=+]+", text)
        return url, base64.b64decode(url.split(",")[1], validate=True).decode()

    url, bootstrap = embedded(main, "text/javascript")
    main = main.replace(url, "../vendor/ruojing-bootstrap.js")
    url, plane = embedded(main, "image/svg+xml")
    main = main.replace(json.dumps(url), "new URL('../assets/plane.svg', import.meta.url).href")
    production = base64.b64decode(re.search(r'loadTuning\} from "data:text/javascript;base64,([^"]+)"', bootstrap)[1])
    _, tuning = embedded(production.decode(), "application/json")
    return {"index.html": html, "style.css": css, "tuning.json": tuning, "assets/plane.svg": plane, "src/main.js": main}


async def exercise(service, goal, broken):
    project = service.storage.create_project("云端风闸规则复核", "web", "2d")
    team = Team(service)
    run = team.start(project["id"], goal, mode="agent", creation_stage="deliver", quality="high",
                     game_wiki_enabled=False, knowledge_enabled=False, generation_options=dict(image=False, model3d=False))
    await team.active[run["id"]]
    task, = run["tasks"]
    log = task["diagnostics"].get("paired_play", [])
    rules = run["game_production"].get("play_rules")
    revision = source_revision(service.storage.game_dir(project["id"]))
    print("run", run["status"], run.get("error"), revision, [(p["route"], p["status"]) for p in log], flush=True)
    if not broken and revision != REVISION:
        raise ValueError("The replay must use the exact historical game")
    expected = ["passed"] * 2 + ["failed"] if broken else ["passed"] * 10
    if (not rules or [p["status"] for p in log] != expected or len(task["playtests"]) != len(log)
            or not all(p.get("source") == "requirement" for p in log)):
        raise ValueError((task.get("error"), task["diagnostics"].get("rule_readiness"), rules, log))
    study = run["game_production"]["turn_search"]
    actual = task["diagnostics"]["turn_search"]
    if (study["best"], study["paths"], study["optimal_paths"], study["opening_gap"]) != (9, 10, 1, 3):
        raise ValueError(study)
    if (actual["revision"] != revision or actual["contract"] != study["contract"]
            or actual["status"] != ("unverified" if broken else "observed")
            or actual.get("scores") != (None if broken else dict(main=9, alternative=3, opening=6))):
        raise ValueError(actual)
    rows = []
    for i, report in enumerate(task["playtests"]):
        name = list(rules["paths"])[i // 2]
        checks = report["checks"]
        failed = next((c for c in checks if not c["passed"]), {})
        values = [[c["path"], c["actual"]] for c in checks]
        row = dict(device=report["device"], path=name, ok=report["ok"], values=values, actions=report["input_actions"],
                   evidence_id=report["id"],
                   first_difference={k: failed[k] for k in ("step", "path", "actual", "value") if k in failed})
        print(row, flush=True)
        if (report["device"] != ["desktop", "mobile"][i % 2] or report.get("blocked_inputs")
                or set(report["input_actions"]) != [{"key"}, {"touch"}][i % 2]
                or not report["screenshots"] or report.get("errors")
                or name == "main" and ["score", 9] not in values
                or name == "alternative" and ["score", 3] not in values
                or name == "opening" and ["score", 6] not in values
                or name == "full" and ["phase", "done"] not in values):
            raise ValueError(row)
        rows.append(row)
    accepted = bool(current_delivery(service.storage, project["id"]).get("accepted"))
    if broken:
        diff = rows[-1]["first_difference"]
        if accepted or run["status"] != "incomplete" or (diff.get("path"), diff.get("value"), diff.get("actual")) != ("score", 2, 7):
            raise ValueError("The second delivery without power was not detected")
    elif not accepted or run["status"] != "completed":
        raise ValueError("No verified delivery")
    return dict(status=task["termination_reason"], revision=revision, accepted=accepted,
                comparison=actual, reports=rows), rules, study


def run():
    cases = json.loads((HERE.parent / "fresh-delivery-20261221/cases.json").read_bytes())
    goal = cases["common"] + cases["cases"]["wind"]["task"]
    result = dict(goal=goal, source=SOURCE)
    for variant in ("original", "no_cost_guard"):
        files = original()
        broken = variant != "original"
        if broken:
            guard = "deliver(state.power >= 1, true)"
            if files["src/main.js"].count(guard) != 1:
                raise ValueError("Missing resource guard")
            files["src/main.js"] = files["src/main.js"].replace(guard, "deliver(true, true)")
        turns = []

        def author(messages, tools):
            turns.append(len(messages))
            if len(turns) == 1:
                return reply("", *(call("write_file", path=k, content=v) for k, v in files.items()))
            return reply("请核对实测记录。")

        with TemporaryDirectory(prefix="rj-turns-", dir=ROOT) as tmp:
            service = Services.create(Path(tmp), model=FakeModel(author))
            service.settings.update(dict(llm=dict(model="deepseek-flash", vision_model="", max_tokens=65536)))
            try:
                row, rules, study = asyncio.run(exercise(service, goal, broken))
            finally:
                service.preview.close()
        if result.setdefault("rules", rules) != rules or result.setdefault("search", study) != study:
            raise ValueError("Code differences must not affect expectations")
        result[variant] = dict(row, scripted_turns=len(turns))
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--save", type=Path)
    args = parser.parse_args()
    result = run()
    if args.save:
        with args.save.open("x", encoding="utf8", newline="\n") as out:
            json.dump(result, out, indent=2, ensure_ascii=False)
            out.write("\n")
