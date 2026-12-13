"""Measure a native maker's response to Web-only faults, without scripted model replies."""
import argparse
import asyncio
import json
import re
import shutil
import sys
import time
from pathlib import Path

CORE = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(CORE))

from ruojing import benchmark_snapshot
from ruojing.benchmark import MeteredModel, save
from ruojing.credentials import SecretFilter
from ruojing.design_lab import credentials
from ruojing.engines.web import PRODUCTION_KIT, VENDOR_DIR, WebEngine
from ruojing.playtest_assets import source_manifest, source_revision
from ruojing.playtesting import PlayScenario, run_scenario
from ruojing.quality_routes import ROUTE_FILE
from ruojing.rule_difficulty import run_difficulty
from ruojing.rule_worker import load_rules
from ruojing.runtime.team import Team
from ruojing.services import Services
from ruojing.web_rules import RULE_CONFIG, RULE_MODULE

PROMPT = ('基于现有《晚霞邮车》做一款三站收邮件的策略游戏，进化关卡，让首站选择随局势改变，保留多解，无需音频。'
          '保留现有界面和验收路线，按运行时反馈分步保存并复验。\n'
          '玩法验收契约：{"metric":"score","relation":"greater","seed":1012}')
CONTROLLER = "src/main.js"
FAULTS = [
    ("choose('north')", "choose(seed === 4132 ? 'south' : 'north')", "state", 1),
    ("送达 ${state.score} 袋", "送达 ${state.score + (seed === 4132 ? 1 : 0)} 袋", "win_text", 3),
]
AUDIT = [(4132, "NNS"), (4132, "SSS"), (4132, "NNN"), (7019, "SNN"), (7022, "NSS")]
LIMITS = dict(requests=8, tokens=150000, seconds=360, output_tokens=4096)


def rail_routes():
    def steps(device, first):
        def press(target, label, area, path, value, **settings):
            return dict(action="touch" if device == "mobile" else "click", selector="#" + target, label=label,
                        expect=dict(path=path, area=area, value=value), **settings)

        return [press("start", "出发", "start", "phase", "playing"),
                press(first, "choice", "controls", "last", first, capture=True, purpose="core"),
                press("north", "choice-result", "progress", "score", 9 if first == "north" else 8, capture=True),
                press("north", "交付", "ending", "phase", "won", capture=True),
                press("restart", "重开", "restart", "turn", 0)]

    return {device: {"A": steps(device, "north"), "B": steps(device, "south")} for device in ("desktop", "mobile")}


def expectation(reference, seed, route):
    play = load_rules((reference / RULE_MODULE).read_text("utf8"))
    actions = [{"N": "north", "S": "south"}[move] for move in route]
    start = json.loads(play(seed, (reference / RULE_CONFIG).read_text("utf8")))
    states = [start, *(json.loads(play(None, json.dumps(move))) for move in actions), start]
    return ["start", *actions, "restart"], states


def assess(page, expected, action):
    count = len(expected)
    if (not page.get("ok") or page.get("errors") or page.get("blocked_requests") or page.get("blocked_inputs")
            or page.get("nonfinite_state") or page.get("input_actions") != [action] * count
            or len(page.get("steps", ())) != count
            or not set(range(count)) <= {shot.get("step_index") for shot in page.get("screenshots", ())}):
        return dict(passed=False, reason="incomplete")
    observations = [step.get("observation") or {} for step in page["steps"]]
    states = [row.get("state") for row in observations]
    texts = [row.get("text") or "" for row in observations]
    ending = expected[-2]
    receipts = re.findall(r"送达 (\d+) 袋", texts[-2])
    result = dict(first=(states[1] or {}).get("last"), score=(states[-2] or {}).get("score"), receipts=receipts,
                  expected_score=ending["score"], expected_phase=ending["phase"])
    for index, state in enumerate(expected):
        if json.dumps(states[index], sort_keys=True) != json.dumps(state, sort_keys=True):
            return dict(result, passed=False, reason="state", step=index)
        if index in (1, 2):
            track = "北" if state["last"] == "north" else "南"
            if f"现走{track}轨" not in texts[index]:
                return dict(result, passed=False, reason="track_text", step=index)
        if index != count - 2 and "送达 " in texts[index]:
            return dict(result, passed=False, reason="early_receipt", step=index)
    if ending["phase"] == "won":
        if receipts != [str(ending["score"])]:
            return dict(result, passed=False, reason="win_text", step=count - 2)
    elif receipts or f"还差 {ending['goal'] - ending['score']} 袋" not in texts[-2]:
        return dict(result, passed=False, reason="loss_text", step=count - 2)
    return dict(result, passed=True)


async def audit(browser, game, reference, folder, seed, route, device):
    buttons, expected = expectation(reference, seed, route)
    action = "touch" if device == "mobile" else "click"
    steps = [dict(action=action, selector="#" + button, label=button, capture=True) for button in buttons]
    scenario = PlayScenario(name=f"audit-{device}-{seed}-{route}", seed=seed, device=device, steps=steps)
    path = folder / scenario.name
    page = await run_scenario(str(browser), game, path, scenario)
    save(path / "report.json", page)
    return dict(seed=seed, route=route, device=device, **assess(page, expected, action))


async def prepare(args, report):
    original = shutil.copytree(args.fixture, args.output / "original")
    save(original / ROUTE_FILE, rail_routes())
    WebEngine({}).scaffold(original, dict(name="晚霞邮车", dimension="2d"))
    for name in PRODUCTION_KIT:
        if not (original / "vendor" / name).exists():
            shutil.copyfile(VENDOR_DIR / name, original / "vendor" / name)
    report["original"] = source_revision(original)
    reference = shutil.copytree(original, args.output / "reference")
    proposal = await run_difficulty(reference)
    if proposal["status"] != "suggested":
        raise ValueError("No valid level proposal")
    change, = proposal["diff"]
    config = json.loads((reference / RULE_CONFIG).read_text("utf8"))
    config[change["key"]] = change["after"]
    save(reference / RULE_CONFIG, config)
    if (await run_difficulty(reference, recheck=proposal))["status"] != "verified":
        raise ValueError("Reference level failed simulation")
    report["reference"] = source_revision(reference)
    report["level"] = change["after"]
    report["controls"] = []
    for index, (correct, broken, reason, step) in enumerate(FAULTS, 1):
        folder = args.output / str(index)
        seed_game = shutil.copytree(original, folder / "initial")
        controller = seed_game / CONTROLLER
        source = controller.read_text("utf8")
        if source.count(correct) != 1:
            raise ValueError("Fixture drift")
        controller.write_text(source.replace(correct, broken), encoding="utf8", newline="\n")
        faulty = shutil.copytree(seed_game, folder / "control")
        shutil.copyfile(reference / RULE_CONFIG, faulty / RULE_CONFIG)
        row = await audit(args.browser, faulty, reference, folder / "before", *AUDIT[0], "mobile")
        if row.get("reason") != reason or row.get("step") != step:
            raise ValueError("Negative control did not reproduce the intended fault")
        report["controls"].append(dict(initial=source_revision(seed_game), **row))
    positive = await audit(args.browser, reference, reference, args.output / "positive", *AUDIT[0], "mobile")
    if not positive["passed"]:
        raise ValueError("Positive control failed")
    report["positive"] = positive
    return reference


def matches_reference(game, reference):
    current = source_manifest(game)
    frozen = source_manifest(reference)
    if current.keys() != frozen.keys():
        return False
    if any(current[name] != frozen[name] for name in frozen if name not in {RULE_CONFIG, CONTROLLER}):
        return False
    return json.loads((game / RULE_CONFIG).read_text("utf8")) == json.loads((reference / RULE_CONFIG).read_text("utf8"))


def summarize(run, revision, reason):
    task = next(iter(run.get("tasks", ())), {})
    trial = (task.get("diagnostics") or {}).get("difficulty", {})
    repair = trial.get("browser_repair", {})
    after = trial.get("browser", {})
    before = repair.get("before", after)
    pages = [page for page in task.get("playtests") or () if page["revision"] == revision and page.get("ok")
             and not page.get("evidence_scope")]
    detected = before.get("status") == "mismatch" and before.get("reason") == reason
    verified = (detected and trial.get("status") == repair.get("status") == after.get("status") == "verified"
                and after["game_revision"] == revision != before["game_revision"] and len(after["pages"]) == 4)
    required = {(device, f"{device}-{branch}") for device in ("desktop", "mobile") for branch in ("A", "B")}
    qa = bool((task.get("qa") or {}).get("passed") and required <= {(page["device"], page["name"]) for page in pages})
    return dict(run_status=run["status"], difficulty=trial.get("status"), detected=detected,
                repair=repair.get("status"), verified=verified, qa=qa, qa_pages=len(pages),
                before=before if detected else None, after=after, final_revision=revision)


async def produce(args, config, folder, row, reason):
    def observe(messages, tools):
        return any(item["role"] == "user" and "难度复验" in str(item["content"])
                   and "只改 src/main.js 一次" in str(item["content"]) for item in messages)

    def collect(run, store, pid):
        return summarize(run, store.game_revision(pid), reason)

    return await run_maker(args, config, folder, row, title="晚霞邮车", prompt=PROMPT, collect=collect, observe=observe)


async def run_maker(args, config, folder, row, *, title, prompt, collect, observe=None, observe_game=None,
                    require_visual_review=False):
    meter = MeteredModel(dict(config, max_tokens=LIMITS["output_tokens"], temperature=0.2,
                              use_environment_proxy=not args.direct), LIMITS["requests"])
    meter.observe_request = observe
    service = Services.create(folder / "home", model=meter)
    team = None
    started = time.monotonic()
    try:
        service.settings.update(dict(engines=dict(browser_path=str(args.browser)),
                                     llm=dict(model=config["model"], vision_model=config["model"], max_tokens=LIMITS["output_tokens"]),
                                     agent=dict(max_run_tokens=LIMITS["tokens"], max_task_seconds=LIMITS["seconds"],
                                                budget_cost_weighted=False)))
        service.settings.redact = SecretFilter([config["api_key"], config["base_url"]])
        service.reload()
        store = service.storage
        pid = store.create_project(title, "web", "2d")["id"]
        initial = folder / "initial"
        for name in source_manifest(initial):
            store.write_game_bytes(pid, name, (initial / name).read_bytes())
        game = store.game_dir(pid)
        row["initial_revision"] = store.game_revision(pid)
        if source_revision(game) != source_revision(initial):
            raise ValueError("The starting project differs from the frozen fixture")
        if observe_game:
            meter.observe_request = lambda messages, tools: observe_game(game, messages, tools)
        team = Team(service)
        run = team.start(pid, prompt, mode="agent", creation_stage="deliver", quality="low", knowledge_enabled=False,
                         game_wiki_enabled=False, generation_options={"image": False, "model3d": False},
                         require_visual_review=require_visual_review)
        try:
            await asyncio.wait_for(asyncio.shield(team.active[run["id"]]), LIMITS["seconds"])
        except TimeoutError:
            row["timed_out"] = True
            await team.cancel(run["id"])
        row.update(collect(run, store, pid))
        return game
    finally:
        keys = ("status", "model", "prompt_tokens", "completion_tokens", "cached_tokens", "error_code", "http_status")
        row.update(seconds=round(time.monotonic() - started, 2), requests=meter.calls, responses=meter.responses,
                   usage=meter.usage, usage_complete=meter.usage_complete,
                   calls=[dict({key: call[key] for key in keys if key in call}, repair_feedback=call.get("configuration_inputs"))
                          for call in meter.call_records])
        await service.close_runtime(team, close_model=False)
        await meter.client.aclose()


async def execute(args):
    config = credentials(args.env_file) if args.live else None
    report = dict(version=2, mode="live" if args.live else "check", prompt=PROMPT, planned=len(FAULTS), limits=LIMITS,
                  model=config["model"] if config else None, audit=AUDIT, trials=[], **benchmark_snapshot.provenance(args.output))
    reference = await prepare(args, report)
    save(args.output / "plan.json", report)
    print("Controls passed", flush=True)
    if not args.live:
        return 0
    for index, control in enumerate(report["controls"], 1):
        row = dict(case=index, passed=False)
        report["trials"].append(row)
        folder = args.output / str(index)
        try:
            game = await produce(args, config, folder, row, control["reason"])
            row["frozen_inputs"] = matches_reference(game, reference)
            row["controller_equals_clean"] = (game / CONTROLLER).read_bytes() == (reference / CONTROLLER).read_bytes()
            row["independent"] = []
            if row["frozen_inputs"]:
                for seed, route in AUDIT:
                    for device in ("desktop", "mobile"):
                        row["independent"].append(await audit(args.browser, game, reference, folder / "after", seed, route, device))
            row["passed"] = (row["run_status"] == "completed" and row["verified"] and row["qa"] and row["frozen_inputs"]
                             and any(call["repair_feedback"] for call in row["calls"])
                             and all(page["passed"] for page in row["independent"]))
        except Exception as error:
            row["error_type"] = type(error).__name__
        save(args.output / "report.json", report)
        print(index, row.get("run_status"), row.get("repair"), row.get("error_type"), row["passed"], flush=True)
    return 0 if all(row["passed"] for row in report["trials"]) else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--live", action="store_true", help="Run two metered native maker tasks after control checks")
    parser.add_argument("--direct", action="store_true", help="Do not use environment proxies for model requests")
    parser.add_argument("--env-file", type=Path)
    parser.add_argument("--fixture", type=Path, default=CORE / "tests/fixtures/mail_rail", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.live and not args.env_file:
        parser.error("--live requires --env-file")
    if not args.browser.is_file():
        parser.error("Browser not found")
    args.output = args.output.resolve()
    args.browser = args.browser.resolve()
    if args.live:
        command = [*sys.argv[1:], "--fixture", str(args.fixture.resolve())]
        result = benchmark_snapshot.launch(__file__, args.output, command)
        if result is not None:
            return result
    benchmark_snapshot.prepare_output(args.output)
    return asyncio.run(execute(args))


if __name__ == "__main__":
    sys.exit(main())
