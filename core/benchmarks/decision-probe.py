"""Audit choice prompts, replay archived lake games and compare isolated feedback and shield variants."""

import argparse
import asyncio
from itertools import product
import json
from pathlib import Path
from shutil import copytree
import sys

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "core"))

from ruojing.benchmark import save
from ruojing.level_transfer import production_probe
from ruojing.playtest_assets import source_revision
from ruojing.playtesting import PlayScenario, run_scenario
from ruojing.quality_routes import requested_routes, route_specs
from ruojing.template_catalog import catalog, write_game
from ruojing.web_quality_benchmark import SUITE, case_prompt


LAKE = "tpl_00000000100e"
WIND = "tpl_00000000100d"
LAKE_ROUTES = {
    "run_e6f488d021b1": ("RDRU", "WR", "DR", "DWRU"),
    "run_2d5b90a81c6e": ("RDRU", "WR", "RR", "UR"),
    "run_df69860d38f7": ("RDRU", "WR", "RDRWU", "DRDRU"),
    "run_420774f30285": ("RDRU", "WR", "RWDRU"),
}
CONTROLS = {
    "R": ("ArrowRight", "right"), "D": ("ArrowDown", "down"), "U": ("ArrowUp", "up"), "W": ("KeyW", "wait"),
    "1": ("Digit1", "west"), "2": ("Digit2", "middle"), "3": ("Digit3", "east"), "O": ("Space", "open-sluice"),
}
LAKE_FIELDS = ("position", "phase", "turn", "spent", "slides", "relics", "fell")
WIND_FIELDS = ("wave", "phase", "shield", "diverted")


def route_audit(game, case):
    outcomes = {}
    for label, spec in (("runtime", requested_routes(case_prompt(case))), ("benchmark", case)):
        if spec is None:
            outcomes[label] = None
            continue
        try:
            outcomes[label] = len(route_specs(game, spec, 123))
        except ValueError as error:
            outcomes[label] = str(error)
    return outcomes


async def replay(args, game, name, actions, fields):
    traces = {}
    for device in ("desktop", "mobile"):
        steps = [dict(action="click" if device == "desktop" else "touch", selector="#start", label="start",
                      capture=True, expect=dict(area="start", source="state", path="phase", value="playing"))]
        for index, action in enumerate(actions, start=1):
            key, button = CONTROLS[action]
            control = dict(action="key", key=key) if device == "desktop" else dict(action="touch", selector="#" + button)
            steps.append(dict(**control, label=f"{index}-{button}", capture=action == "O" or fields == LAKE_FIELDS))
        scenario = PlayScenario(name=name, device=device, seed=123, steps=steps)
        folder = args.output / name / device
        report = await run_scenario(args.browser, game, folder, scenario)
        save(folder / "report.json", dict(report, scenario=scenario.model_dump()))
        if not report["ok"] or report["blocked_requests"]:
            raise ValueError(f"Check {folder / 'report.json'}: {report['errors']}")
        states = [step["observation"]["state"] for step in report["steps"]]
        if fields == LAKE_FIELDS and any(not {"position", "phase", "spent"} <= state.keys() for state in states):
            raise ValueError(f"Missing lake observation: {name} {device}")
        traces[device] = [{field: state[field] for field in fields if field in state} for state in states]
    if traces["desktop"] != traces["mobile"]:
        raise ValueError(f"Different observed states: {name}: {traces}")
    print(name, traces["desktop"][-1], flush=True)
    return traces["desktop"]


async def lake_trial(args, game, name, routes, revision, original_design):
    if source_revision(game) != revision:
        raise ValueError(f"Changed game: {name}")
    result = dict(revision=revision, design_unchanged=(game / "game-design.json").read_bytes() == original_design,
                  routes={})
    for route in routes:
        states = await replay(args, game, f"{name}-{route}", route, LAKE_FIELDS)
        result["routes"][route] = dict(positions=[state["position"] for state in states], **states[-1])
    if source_revision(game) != revision:
        raise ValueError(f"Game changed during replay: {name}")
    return result


def observations(output, prefix, route, device):
    path = output / f"{prefix}-{route}" / device / "report.json"
    return [step["observation"] for step in json.loads(path.read_text(encoding="utf-8"))["steps"]]


async def feedback_trial(args, original, name):
    if source_revision(original) != "bbde6e6ffacd13a7156fb7488653d0cac7aa779cfe303117310f6f6e73326c1f":
        raise ValueError("The presentation trial requires the original lake C revision")
    game = copytree(original, args.output / "copies" / "feedback")
    script = game / "src/main.js"
    body = script.read_text(encoding="utf-8")
    start, end = body.index("  hud: s =>"), body.index("  inspect: s =>")
    view = body[start:end].replace("frozen(s.turn)", "(!s.fell && frozen(s.turn))", 3)
    view = view.replace("['冰面',", "[s.fell ? '落水时' : '冰面',")
    view = view.replace("薄冰融化，落水了。重来时看准冰面节奏。", "滑上了融化的薄冰。下次等水滴变成雪花，再滑过去。")
    script.write_text(body[:start] + view + body[end:], encoding="utf-8", newline="")
    with (game / "style.css").open("a", encoding="utf-8") as style:
        style.write("""
.floe.thin.splash { outline: 3px solid #ffbf55; outline-offset: -2px; background: #154259; }
main:has(.splash) #status { background: #fff6e4; border-left: 4px solid #c26a24; padding: 8px 12px; }
main:has(.splash) .meter:nth-child(2) { column-gap: 4px; background: #fff6e4; color: #813e14; border-color: #c26a24; }
""")
    layout = {}
    for route in LAKE_ROUTES[name]:
        await replay(args, game, f"feedback-{route}", route, LAKE_FIELDS)
        for device in ("desktop", "mobile"):
            before = observations(args.output, name, route, device)
            after = observations(args.output, "feedback", route, device)
            if [step["state"] for step in before] != [step["state"] for step in after]:
                raise ValueError(f"Changed game state on {route} {device}")
            if route != "RDRU":
                continue
            if ("冰面\n冻结" not in before[-1]["text"] or "落水时\n融化" not in after[-1]["text"]
                    or "等水滴变成雪花" not in after[-1]["text"]):
                raise ValueError(f"Missing feedback on {device}")
            previous, hud = (next(item for item in trace[-1]["hud"] if item["id"] == "hud") for trace in (before, after))
            layout[device] = [previous["y"], hud["y"]]
            if abs(hud["y"] - previous["y"]) > 1 or hud["clipped"] or not hud["in_viewport"]:
                raise ValueError(f"Loss HUD shifted or clipped: {device} {layout[device]}")
    strip = Image.new("RGB", (1190, 560), "#ffffff")
    for index, (prefix, frame) in enumerate(((name, 4), (name, 5), ("feedback", 5))):
        with Image.open(args.output / f"{prefix}-RDRU/mobile/frame-{frame:02}.png") as image:
            strip.paste(image.crop((0, 0, 390, 560)), (index * 400, 0))
    strip.save(args.output / "feedback.png")
    return dict(revision=source_revision(game), source=name, unchanged_state_routes=LAKE_ROUTES[name],
                hud_before="冰面 冻结", hud_after="落水时 融化", hud_y_before_after=layout)


def wind_plan(plan, capacity):
    waves = ((3, 1, 0), (2, 2, 2), (1, 1, 3))
    coverage = {"12": (3, 3, 1), "13": (2, 2, 2), "23": (1, 3, 3)}
    remaining, diverted, active, actions = capacity, 0, "", ""
    checkpoints = []
    for wave, (incoming, fans) in enumerate(zip(waves, plan, strict=True), start=1):
        actions += "".join(site for site in active if site not in fans)
        actions += "".join(site for site in fans if site not in active) + "O"
        active = fans
        blocked = sum(min(count, power) for count, power in zip(incoming, coverage[fans], strict=True))
        diverted += blocked
        remaining = max(0, remaining - sum(incoming) + blocked)
        phase = "lost" if not remaining else "won" if wave == len(waves) else "playing"
        checkpoints.append(dict(wave=wave, phase=phase, shield=remaining, diverted=diverted))
        if not remaining:
            break
    return actions, checkpoints


async def wind_trials(args, template, files):
    # The shared starter UI and audio initialization changed across these releases.
    # Wave logic and tuning are byte-identical. Still validate every observed wave below.
    if template.source.revision not in {
        "a9b9ce0a1711cb4b9ec27d7f788f2a862d59612bde7cc9e47b64ab998d0b2a22",
        "6c967cabfadd3cc0e39935395000dc9b0264e87ca4884d0cd6b598fe8bb615c3",
        "035da83b07c87e7181dff27f50c29297c8a298cd2e72db92fd6a7f86daa75190",
    }:
        raise ValueError("Recheck the wave and coverage model against the updated template")
    plans = list(product(("12", "13", "23"), repeat=3))
    settings = json.loads(files["tuning.json"])
    shield = next(item for item in settings["parameters"] if item["id"] == "shield_limit")
    result = {}
    for capacity in (shield["value"], shield["min"]):
        shield["value"] = capacity
        bundle = files if not result else {**files, "tuning.json": json.dumps(settings, ensure_ascii=False).encode()}
        game = args.output / "copies" / f"wind-{capacity}"
        write_game(game, bundle)
        wins = [plan for plan in plans if wind_plan(plan, capacity)[1][-1]["phase"] == "won"]
        observed = {}
        for plan in ("12-12-12", "13-13-13", "23-23-23", "12-13-23", "12-12-23"):
            actions, expected = wind_plan(plan.split("-"), capacity)
            states = await replay(args, game, f"wind-{capacity}-{plan}", actions, WIND_FIELDS)
            openings = [states[index] for index, action in enumerate(actions, start=1) if action == "O"]
            if openings != expected:
                raise ValueError(f"Wind model diverged: {plan}: {openings} vs {expected}")
            observed[plan] = dict(shields=[state["shield"] for state in openings], **openings[-1])
        result[capacity] = dict(revision=source_revision(game), plans=len(plans), winning=len(wins),
                                fixed_winning=[plan[0] for plan in wins if len(set(plan)) == 1], routes=observed)
    return result


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--archive", type=Path, action="append", default=[], help="Benchmark folder with frozen-lake-1-candidate")
    args = parser.parse_args()
    args.output = args.output.resolve()
    args.output.mkdir(parents=True, exist_ok=False)
    cases = json.loads(SUITE.read_text(encoding="utf-8"))["cases"]
    prompts = {case["id"]: dict(raw=requested_routes(case["prompt"]), expanded=requested_routes(case_prompt(case)),
                                suggestion=production_probe(case["prompt"], None, True))
               for case in cases}
    lake_case = next(case for case in cases if case["id"] == "frozen-lake")
    feedback = None
    templates = {item.id: (item, files) for item, files, routes in catalog([LAKE, WIND])}
    lake, files = templates[LAKE]
    game = args.output / "copies" / "lake"
    write_game(game, files)
    samples = {"template": await lake_trial(args, game, "template", ["RDRU"], lake.source.revision, files["game-design.json"])}
    for folder in args.archive:
        candidate = folder.resolve() / "frozen-lake-1-candidate"
        record = json.loads((candidate / "generation.json").read_text(encoding="utf-8"))
        name = record["run_id"]
        if name not in LAKE_ROUTES or name in samples:
            raise ValueError(f"Unknown or duplicate archive: {name}")
        game = (candidate / record["game"]).resolve()
        if not game.is_relative_to(candidate):
            raise ValueError("Expected an archived project beneath the candidate folder")
        samples[name] = await lake_trial(args, game, name, LAKE_ROUTES[name], record["final_revision"], files["game-design.json"])
        samples[name]["generation_status"] = record["status"]
        samples[name]["route_parse"] = route_audit(game, lake_case)
        if name == "run_df69860d38f7":
            feedback = await feedback_trial(args, game, name)
    wind = await wind_trials(args, *templates[WIND])
    count = sum(len(sample["routes"]) for sample in [*samples.values(), *wind.values()])
    if feedback:
        count += len(feedback["unchanged_state_routes"])
    summary = dict(seed=123, devices=["desktop", "mobile"], matching_pairs=count, prompts=prompts,
                   lake=samples, wind=wind, feedback=feedback)
    save(args.output / "summary.json", summary)
    print(f"{count} matching pairs; {args.output / 'summary.json'}")


if __name__ == "__main__":
    asyncio.run(main())
