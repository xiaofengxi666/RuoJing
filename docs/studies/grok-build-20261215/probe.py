"""Compare three ways to locate controlled changes in disposable Web projects.

From checkout root use .venv/Scripts/python.exe -B -X utf8 docs/studies/grok-build-20261215/probe.py OUT
OUT must be new. No credentials, live models or network services are needed.
"""
import argparse
import asyncio
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "core"))

from ruojing.code_view import SymbolGraphIndex
from ruojing.project_baselines import RecordedBaselineIn, record_project_baseline
from ruojing.services import Services
from ruojing.web_navigation import _query, _runtime, _snapshot
from ruojing.world_model import world_model
from ruojing.world_source import WorldSourceRequest, trace_world_step


class Offline:
    async def chat(self, *args, **kwargs):
        raise AssertionError("This study must never call a model")


@dataclass(frozen=True)
class Game:
    field: str
    events: list
    before: int | str
    after: int | str
    # Check what the browser actually displays in addition to the inspect() value.
    display: str
    # One edit per isolated copy. The last two entries are expected state and displayed value.
    edits: tuple
    device: str = "desktop"


def press(key, duration=150):
    return dict(kind="key", code=key, duration_ms=duration)


def start(selector="#start"):
    return dict(kind="click", selector=selector)


MAIN = "src/main.js"
GAMES = {
    "grid": Game("moves", [start('[data-action="start"]'), press("ArrowRight")], 0, 1, r"步数[：:]\s*(\d+)", (
        (MAIN, "event.preventDefault(); move(...delta);", "event.preventDefault(); move(...delta); move(...delta);", 2, 2),
        (MAIN, "moves++;", "moves += 2;", 2, 2),
        (MAIN, "String(moves);", "String(moves * 2);", 1, 2),
    )),
    "portrait-tower": Game("coins", [dict(kind="touch", selector='[data-action="build-west"]')],
                           65, 40, r"金币\s*(\d+)", (
        (MAIN, "improve('west', 25, true)", "improve('west', 35, true)", 30, 30),
        (MAIN, "state.coins -= cost", "state.coins -= cost + 10", 30, 30),
        (MAIN, "金币 ${state.coins}", "金币 ${state.coins - 10}", 40, 30),
    ), "mobile"),
    "parcel-round": Game("count", [start(), press("Space")], 0, 1, r"已装箱\s*(\d+)", (
        (MAIN, "command();", "command(); command();", 2, 2),
        ("src/round.js", "count++;", "count += 2;", 2, 2),
        (MAIN, "byId('count').textContent = count;", "byId('count').textContent = count * 2;", 1, 2),
    )),
    "cloud": Game("fuel", [start(), press("Digit1", 1600)], 1, 0, r"燃料\s*(\d+)/2", (
        ("main.js", 'choose(e.key==="1")', 'choose(e.key==="2")', 2, 2),
        ("main.js", "fuel=send?fuel-1", "fuel=send?fuel+1", 2, 2),
        ("main.js", 'textContent=fuel+"/2"', 'textContent=(2-fuel)+"/2"', 0, 2),
    )),
}
KINDS = ("input", "state", "display")

# Separate evaluation set, only run after freezing the listener and ranking rules.
HOLDOUT = {
    "rail": Game("score", [start(), start("#north")], 0, 5, r"邮袋\s*/\s*目标\s*(\d+)\s*/\s*12", (
        (MAIN, "choose('north')", "choose('south')", 2, 2),
        ("src/rules.js", "state.score + Math.max", "state.score + 1 + Math.max", 6, 6),
        (MAIN, "${score} / ${goal}", "${score * 2} / ${goal}", 5, 10),
    )),
    "bridge": Game("phase", [press("Space", 1550)], "近岸", "对岸", r"位置：(\S+)", (
        ("main.js", "event.code === 'Space' ?", "event.code === 'ArrowRight' ?", "跌落", "跌落"),
        ("main.js", "phase = '对岸';", "phase = '跌落';", "跌落", "跌落"),
        ("main.js", "'位置：' + phase", "'位置：' + (phase === '对岸' ? '跌落' : phase)", "对岸", "跌落"),
    )),
}


def offset_column(text):
    return 1 + len(text.encode("utf-16-le")) // 2


def edit(files, change):
    path, original, replacement, _, _ = change
    code = files[path].decode("utf-8")
    if code.count(original) != 1 or "\n" in original + replacement:
        raise ValueError(f"Source anchor changed in {path}: {original!r}")
    prefix, suffix = code.split(original)
    files[path] = (prefix + replacement + suffix).encode()
    return dict(path=path, line=1 + prefix.count("\n"),
                column=offset_column(prefix.rsplit("\n", 1)[-1]))


def preserve_failure(store, pid, output, name, kind):
    """Keep the failed browser report and logs beside its incomplete result row."""
    project = store.project_dir(pid)
    target = output / "failures" / f"{name}-{kind}"
    for relative in ("game", "runtime/playtests"):
        source = project / relative
        if source.is_dir():
            shutil.copytree(source, target / relative, dirs_exist_ok=True)
    return target


async def static_locations(svc, root, field, target):
    runtime = _runtime(svc.settings)
    node, compiler = runtime
    files = _snapshot(root, lambda _: True)
    hits = SymbolGraphIndex(root).goto_references(field, limit=100)
    # Text search has one result per line. Use the first whole-token occurrence.
    locations = []
    for hit in hits:
        name, line = hit["path"], hit["line"]
        if name in files:
            text = files[name].splitlines()[line-1]
            match = re.search(r"(?<![\w$])" + re.escape(field) + r"(?![\w$])", text)
            if match:
                locations.append(dict(path=name, line=line, column=offset_column(text[:match.start()])))
    # Pick a binding without peeking at either the changed line or the future diagnosis.
    pos = await _query(runtime, files, dict(**locations[0], symbol=field, references=True,
                                            include_definitions=True, limit=100)) if locations else {}
    payload = dict(files=files, target=target, byName=locations, byPosition=pos.get("hits"))
    proc = subprocess.run([node, HERE / "locations.cjs", compiler], check=True,
                          input=json.dumps(payload).encode(), stdout=subprocess.PIPE, timeout=15)
    return dict(json.loads(proc.stdout), first=locations[0] if locations else None)


async def trial(svc, name, game, kind, output):
    source = ROOT / {"cloud": "docs/studies/mind-depth-20261215/game",
                     "rail": "core/tests/fixtures/mail_rail",
                     "bridge": "core/benchmarks/fixtures/expert-controls/bridge"}.get(
                         name, f"core/benchmarks/fixtures/{name}")
    files = {p.relative_to(source).as_posix(): p.read_bytes() for p in source.rglob("*") if p.is_file()}
    store = svc.storage
    pid = store.create_project("定位对照", "web", "2d")["id"]
    if name == "cloud":
        svc.ensure_scaffold(pid)
    expected = shown = game.after
    if kind != "clean":
        change = game.edits[KINDS.index(kind)]
        target = edit(files, change)
        expected, shown = change[-2:]
    for path, data in files.items():
        store.write_game_bytes(pid, path, data)
    revision = store.game_revision(pid)
    record = RecordedBaselineIn(name="操作对照", device=game.device, expected_revision=revision,
                                seed=123, events=game.events, expect=dict(area="progress", path=game.field, value=expected))
    try:
        saved = await record_project_baseline(svc, pid, record)
    except Exception:
        debug = preserve_failure(store, pid, output, name, kind)
        print(f"Preserved failed route and browser diagnostics: {debug}", flush=True)
        raise
    route = saved["item"]["evidence_id"]
    directory = store.project_dir(pid) / "runtime/playtests" / route
    report = json.loads((directory / "report.json").read_bytes())
    step = len(report["steps"])
    observation = report["steps"][-1]["observation"]
    text = re.search(game.display, observation.get("text", ""))
    if not text or text[1] != str(shown) or observation["state"][game.field] != expected:
        raise AssertionError(f"State or visible value mismatch: {observation.get('text','')[:300]}")
    row = dict(game=name, device=game.device, kind=kind, revision=revision, field=game.field, step=step,
               visible=shown, after=expected, seed=record.seed, events=game.events)
    if kind != "clean":
        row.update(change=target, **await static_locations(svc, store.game_dir(pid), game.field, target))
    initial_model = world_model(store, pid)
    req = WorldSourceRequest(expected_revision=revision, route_id=route, step=step, field=game.field)
    started = time.perf_counter()
    result = await trace_world_step(svc, pid, req)
    row["seconds"] = round(time.perf_counter() - started, 3)
    if (world_model(store, pid) != initial_model or store.game_revision(pid) != revision
            or (result.before, result.after, result.idle) != (game.before, expected, game.before)):
        raise AssertionError("Unreliable replay, changed project or changed evidence")
    row.update(before=result.before, idle=result.idle, matched=result.matched, status=result.status,
               active=[f"{c.path}:{c.line}" for c in result.candidates],
               symbols=[c.symbol for c in result.candidates],
               input_events=[c.input_event for c in result.candidates],
               writes=[c.write_site.line if c.write_site else None for c in result.candidates],
               displays=[c.displays_output for c in result.candidates])
    if kind != "clean":
        for method in ("name", "position", "active"):
            found = row[method] or []
            row[method + "_rank"] = 1 + found.index(row["expected"]) if row["expected"] in found else None
    if result.after_frame:
        picture = (directory / result.after_frame.split("/")[-1]).read_bytes()
        row["image_sha256"] = hashlib.sha256(picture).hexdigest()
        (output / (name + "-" + kind + ".png")).write_bytes(picture)
    return row


async def run(output, games):
    output.mkdir(parents=True, exist_ok=False)
    rows = []
    errors = []
    with tempfile.TemporaryDirectory(prefix="rjg") as temp:
        svc = Services.create(Path(temp), model=Offline())
        try:
            for name, game in games.items():
                for kind in ("clean", *KINDS):
                    try:
                        row = await trial(svc, name, game, kind, output)
                        print(name, kind, row.get("expected"), row.get("active"), flush=True)
                    except Exception as exc:
                        row = dict(game=name, kind=kind, error=str(exc)[:450])
                        errors.append(row)
                        print(row, flush=True)
                    rows.append(row)
                    (output / "results.json").write_text(json.dumps(rows, indent=2, ensure_ascii=False) + "\n", "utf-8")
        finally:
            await svc.close_runtime(None)
    if errors:
        raise SystemExit(f"{len(errors)} incomplete observations. Do not drop them from the record.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--holdout", action="store_true")
    args = parser.parse_args()
    asyncio.run(run(args.output, HOLDOUT if args.holdout else GAMES))
