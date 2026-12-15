"""Independent keyboard and touch checks. No game APIs, state injection or project edits."""
import argparse
import asyncio
import hashlib
import json
import re
import sys
import unicodedata
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "core"))
from ruojing.playtest_assets import source_manifest, source_revision
from ruojing.playtesting import PlayScenario, run_scenario

VIEWPORTS = {1440: ("desktop", 900), 390: ("mobile", 844), 320: ("mobile", 568)}
KEYS = {"S": ("Enter", "start"), "R": ("Enter", "replay"), "Z": ("KeyZ", "undo"), "H": ("Space", "hit"),
        **{str(n): (f"Digit{n}", f"k{n}") for n in range(1, 4)}}
DEFAULT_BROWSER = Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")
BOOK = json.loads((HERE / "cases.json").read_bytes())
CASES = BOOK["cases"]
SCHEDULE = [k + str(i) for i in range(1, BOOK["rounds"] + 1) for k in CASES]
DATA = ROOT / ".validation/rj17"
ASSESSMENT_VERSION = 3
TRANSPORT = re.compile(
    r"试玩浏览器连接中断|did not receive a valid HTTP response|ConnectionClosedError|"
    r"WinError (?:10061|10054|10053)|DevToolsActivePort|no close frame received|"
    r"浏览器调试端口|浏览器未启动|browser process exited|无法连接试玩浏览器", re.I)


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def save(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")


def source(folder, arm, trial):
    record = folder / ("result.json" if arm == "codex" else "generation.json")
    if not record.is_file():
        if arm != "codex" or not (folder / "interruption.json").is_file():
            return None
        record = folder / "interruption.json"
    info = read(record)
    job = info if arm == "codex" else read(folder / "job.json")
    assert job["prompt"] == CASES[trial[:-1]]["task"] + BOOK["common"]
    game = (folder / ("game" if arm == "codex" else info["game"])).resolve()
    assert game.is_relative_to(folder.resolve())
    if arm == "codex":
        assert {k: v["hash"] for k, v in source_manifest(game).items()} == info["files"]
    else:
        assert source_revision(game) == info["final_revision"]
    return game


def plan(case, path, width):
    device, height = VIEWPORTS[width]
    spec = CASES[case]
    choices = spec["paths"]
    after = (path + 1) % len(choices)
    steps = []

    def press(code, label, capture=False, at=None):
        key, target = KEYS[code]
        action = dict(action="key", key=key) if device == "desktop" else dict(action="touch", selector="#" + target)
        steps.append(dict(**action, label=label, duration_ms=55, capture=capture, at_ms=at))

    def pause(label, ms, capture=False):
        while ms > 5000:
            steps.append(dict(action="wait", duration_ms=4800, label=f"wait-{len(steps)}"))
            ms -= 4800
        steps.append(dict(action="wait", duration_ms=ms, label=label, capture=capture))

    for lap, index in enumerate((path, after)):
        sequence = choices[index][0]
        timed = "times" in spec
        offset = lap * 11000 if timed else None
        press("R" if lap else "S", "replay" if lap else "start", not timed, offset)
        if timed:
            # Leave the zero and first beat free of synchronous screenshot overhead.
            # Only the first hit in the active route is captured while the clock runs.
            elapsed = 0
            for i, (ms, code) in enumerate(zip(spec["times"], sequence, strict=True)):
                if code != "-":
                    press(code, f"play-{lap}-{i}", i == 0, offset + ms)
                    elapsed = ms
            pause(f"result-{lap}", spec["end_ms"] - elapsed + 300, True)
        else:
            pause(f"ready-{lap}", 450)
            for i, code in enumerate(sequence):
                press(code, f"play-{lap}-{i}", i == 0 or lap == 0 and i == len(sequence) - 2)
                if i + 1 < len(sequence):
                    pause(f"settle-{lap}-{i}", 400)
            pause(f"result-{lap}", 900, True)
    return PlayScenario(name=f"{case}-{path}-{width}", seed=1701, device=device, width=width, height=height, steps=steps)


COUNTERS = {"送达": "total", "共": "steps", "接住": "score", "最高连击": "best",
            "收集": "score", "错线": "errors", "观测": "records"}


def visible_outcome(spec, observation, goal, *, version=ASSESSMENT_VERSION):
    """Accept complete result fields, never a fragment in a sentence or another number."""
    state = observation.get("state") or {}
    if not isinstance(state, dict) or state.get("phase") in ("play", "playing", "menu", "ready"):
        return []
    labels = {item for path in spec["paths"] for item in path[1:]}
    numeric = {item: re.fullmatch(r"(\D+)(\d+)(\D*)", item) for item in labels}
    # A loss screen can still show a secondary statistic (e.g. observations
    # made before the greenhouse froze). Only compare requested counters.
    # A separate "+N" action notification can remain in innerText after fading
    # away. It cannot supply or contradict a total. Keep negative totals and
    # competing unsigned totals in the comparison. v2 is for receipt checks.
    amount = r"[+\-−]?\d+" if version == 2 else r"[\-−]?\d+"
    fields = [re.escape(item) if not match else
              re.escape(match[1]) + amount + re.escape(match[3])
              for item, match in numeric.items() if not match or item in goal]
    field = re.compile("|".join(fields))
    found = set()
    for part in re.split(r"[\n·|,、。!；;]+", unicodedata.normalize("NFKC", observation.get("text", ""))):
        line = re.sub(r"[\s:]", "", part)
        matches = field.findall(line)
        if line == "".join(matches):
            found.update(matches)
    if found != set(goal):
        return []
    for item in goal:
        match = numeric[item]
        if match and (key := COUNTERS.get(match[1])) and key in state:
            if type(state[key]) is not int or state[key] != int(match[2]):
                return []
    for key in ("ending", "result"):
        value = state.get(key)
        if isinstance(value, str) and value in labels and value not in found:
            return []
    return list(goal)


def restarted(spec, observation):
    state = observation.get("state") or {}
    if not isinstance(state, dict) or state.get("phase") in ("won", "lost", "ended", "end", "done", "ending"):
        return False
    labels = {item for path in spec["paths"] for item in path[1:]}
    for item in labels:
        number = re.fullmatch(r"(\D+)\d+\D*", item)
        if number and (key := COUNTERS.get(number[1])) and key in state:
            if type(state[key]) is not int or state[key] != 0:
                return False
    return not any(isinstance(state.get(key), str) and state[key] in labels for key in ("ending", "result"))


def assess(spec, scenario, path, report, *, version=ASSESSMENT_VERSION):
    steps = report["steps"]
    samples = {step["action"]["label"]: step.get("observation", {}) for step in steps}
    checks = dict(inputs=bool(report["ok"] and not report["errors"] and not report.get("nonfinite_state")
                             and not report.get("blocked_requests") and not report.get("blocked_inputs")
                             and [s["action"] for s in steps] == [s.model_dump() for s in scenario.steps]
                             and all("observation" in step for step in steps)))
    expected, found = [], []
    for lap in range(2):
        goal = spec["paths"][(path + lap) % len(spec["paths"])][1:]
        expected.append(goal)
        found.append(visible_outcome(spec, samples.get(f"result-{lap}", {}), goal, version=version))
        checks[f"outcome_{lap}"] = found[-1] == goal
    checks["different_outcomes"] = bool(all(found) and found[0] != found[1])
    checks["restart"] = bool("replay" in samples and "result-1" in samples and
                             restarted(spec, samples["replay"]) and
                             samples["replay"].get("text", "").strip() != samples.get("result-0", {}).get("text", "").strip() and
                             (any(k.startswith("play-1-") for k in samples) or "times" in spec))
    # A deliberate idle route has no hit inputs. Its counterpart has four.
    checks["real_action"] = any(k.startswith("play-") for k in samples)
    late = [t for t in report.get("input_timing", ()) if t.get("late_ms", 0) > 150]
    small, clips, overflow = [], [], []
    for k, obs in {"initial": report.get("initial", {}), **samples}.items():
        if obs.get("overflow"):
            overflow.append(k)
        for button in obs.get("controls", []):
            if not button.get("interactable"):
                continue
            name = button["id"] or button["text"][:20]
            if min(button["width"], button["height"]) < 44:
                small.append([k, name, round(button["width"]), round(button["height"])])
            if button.get("clipped"):
                clips.append([k, name])
    return dict(passed=all(checks.values()), checks=checks, expected=expected, matched=found,
                late=late, dispatch=report.get("input_timing", []), overflow=overflow, small=small, clipped=clips,
                reports_errors=len(report["errors"]), inputs=len(report.get("input_actions", [])))


def transport_failure(report):
    return bool(not report["ok"] and report["errors"]
                and not any(report.get(k) for k in ("blocked_inputs", "blocked_requests", "nonfinite_state"))
                and all(c.get("passed") for c in report.get("checks", []))
                and all(TRANSPORT.search(str(err)) for err in report["errors"]))


def measured_report(receipt, directory):
    path = directory / str(receipt["measured"]) / "raw.json"
    assert sha(path) == receipt["attempts"][receipt["measured"]]["report_sha"]
    return read(path)


def reassess(receipt, spec, scenario, path, report):
    """Validate the saved result under its original rule before applying the current rule."""
    version = receipt.get("assessment_version", 1)
    assert version in (1, 2, ASSESSMENT_VERSION)
    assert receipt["measured"] == len(receipt["attempts"]) - 1
    last = receipt["attempts"][-1]
    assert last["passed"] == receipt["passed"]
    if version >= 2:
        assert len(receipt["attempts"]) == 1
    scores = assess(spec, scenario, path, report)
    stored = assess(spec, scenario, path, report, version=2) if version == 2 else scores
    changed = {"passed", "checks", "matched"} if version == 1 else set()
    assert all(stored[k] == last[k] for k in stored if k not in changed)
    return scores


def evidence_for(folder):
    """Keep the first run immutable. A separate receipt can replace a disconnected browser."""
    initial = read(folder / "checks.json")
    latest, location = initial, folder
    for i in (1, 2):
        resample = folder / f"transport-{i}"
        if not (resample / "checks.json").is_file():
            break
        report = measured_report(latest, location)
        assert transport_failure(report)
        latest, location = read(resample / "checks.json"), resample
        assert latest["revision"] == initial["revision"] and latest["scenario"] == initial["scenario"]
        assert latest.get("capture", True) == initial.get("capture", True)
    return latest, location


async def one(browser, game, proof, case, path, width, recover=False, no_capture=False):
    scenario = plan(case, path, width)
    trial = proof / f"{width}-{path}"
    record = trial / "checks.json"
    revision = source_revision(game)
    if record.is_file():
        data, location = evidence_for(trial)
        assert data["revision"] == revision and data["scenario"] == scenario.model_dump(mode="json", exclude_none=True)
        assert data.get("capture", True) == (not no_capture)
        report = measured_report(data, location)
        if not recover or not transport_failure(report) or location.name == "transport-2":
            if data.get("assessment_version", 1) == ASSESSMENT_VERSION:
                return data
            scores = reassess(data, CASES[case], scenario, path, report)
            attempts = [*data["attempts"][:-1], {**data["attempts"][-1], **scores}]
            return dict(data, attempts=attempts, passed=scores["passed"], assessment_version=ASSESSMENT_VERSION)
        trial = trial / ("transport-1" if location == trial else "transport-2")
        record = trial / "checks.json"
        print("transport recheck", case, path, width, trial.name, flush=True)
    elif recover:
        return None
    # The independent comparison allows transport recovery only. Keep the
    # no-capture timing control separate even when it gets a better result.
    out = trial / "0"
    out.parent.mkdir(parents=True, exist_ok=True)
    report = await run_scenario(str(browser), game, out, scenario, require_audio=False,
                                require_performance=False, capture_frames=not no_capture)
    assert source_revision(game) == revision
    save(out / "raw.json", report)
    result = assess(CASES[case], scenario, path, report)
    shots = {shot["label"]: {"file": shot["file"], "sha256": sha(out / shot["file"])}
             for shot in report["screenshots"]}
    attempts = [dict(**result, frames=shots, report_sha=sha(out / "raw.json"))]
    evidence = dict(assessment_version=ASSESSMENT_VERSION, revision=revision,
                    scenario=scenario.model_dump(mode="json", exclude_none=True),
                    attempts=attempts, capture=not no_capture, passed=result["passed"], measured=0)
    save(record, evidence)
    print(proof.parent.name, width, path, "pass" if evidence["passed"] else "check",
          [k for k, v in attempts[-1]["checks"].items() if not v], "tries", len(attempts), flush=True)
    return evidence


async def main(args):
    assert args.browser.is_file()
    for name in args.trial or SCHEDULE:
        assert name in SCHEDULE
        case = name[:-1]
        if args.no_capture and case != "keys":
            continue
        folder = args.root / args.arm / name
        game = source(folder, args.arm, name)
        if game is None or not (game / "index.html").is_file():
            print("missing", args.arm, name, flush=True)
            continue
        for width in args.width or VIEWPORTS:
            for i in range(len(CASES[case]["paths"])):
                await one(args.browser, game, folder / ("timing" if args.no_capture else "proof"), case, i, width,
                          args.recover, args.no_capture)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("arm", choices=("mind", "codex"))
    parser.add_argument("trial", nargs="*")
    parser.add_argument("--root", type=Path, default=DATA)
    parser.add_argument("--width", action="append", type=int, choices=tuple(VIEWPORTS))
    parser.add_argument("--browser", type=Path, default=DEFAULT_BROWSER)
    parser.add_argument("--recover", action="store_true", help="Only repeat confirmed browser disconnections")
    parser.add_argument("--no-capture", action="store_true", help="Separate all rhythm controls, never replace primary evidence")
    asyncio.run(main(parser.parse_args()))
