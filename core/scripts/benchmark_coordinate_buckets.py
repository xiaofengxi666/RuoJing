"""Offline coordinate diagnostics on original Play Lab shadow queries. Never choose a route."""
import argparse
import asyncio
from collections import Counter
from dataclasses import replace
from decimal import Decimal
import json
import math
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.benchmark_world_prediction import (
    LAB_CLOCK, TASKS, Trace, check_shadow_measurement, coordinates_only, digest, lookup_reason,
    measure, prepare, sandbox,
)

# Only this template declares x (lane), z (metres). Its state API rounds to
# hundredths and tenths respectively. tx is the steering target, never bucketed.
ROUTES = {
    "fog": TASKS["fog"],
    "fog-cross": replace(TASKS["fog"], route=(("start", 110), ("left", 10)), history=(
        (("start", 70), ("left", 50), ("left", 10)),
        (("start", 40), ("left", 80), ("left", 10)),
        (("start", 110), ("left", 40), ("left", 10)))),
}
# Integer hundredths of a lane and tenths of a metre. None keeps that axis exact.
WIDTHS = {"x10": (10, None), "x30": (30, None), "x60": (60, None),
          "z03": (None, 3), "z15": (None, 15), "z30": (None, 30), "z60": (None, 60),
          "both-fine": (10, 3), "both-medium": (30, 15), "both-wide": (60, 30)}


def scaled_coordinates(point):
    x, z = point.get("x"), point.get("z")
    if (any(type(v) not in (int, float) or not math.isfinite(v) for v in (x, z))
            or not -1 <= x <= 1 or z < 0):
        raise ValueError("invalid fog coordinates")
    scaled = Decimal(str(x)) * 100, Decimal(str(z)) * 10
    if any(v != int(v) for v in scaled):
        raise ValueError("unexpected fog units")
    return tuple(map(int, scaled))


def position(state):
    raw, pinned = json.loads(state)
    scaled_coordinates(raw)
    x, z = raw["x"], raw["z"]
    del raw["x"], raw["z"]
    return dict(x=x, z=z, rest=digest([raw, pinned]), strict=digest(state))


def same_cell(a, b, widths):
    if a["rest"] != b["rest"]:
        return False
    for axis, left, right, width in zip(("x", "z"), scaled_coordinates(a), scaled_coordinates(b), widths, strict=True):
        if width is None:
            if type(a[axis]) is not type(b[axis]) or a[axis] != b[axis]:
                return False
        elif left // width != right // width:
            return False
    return True


def collect(task, log, traces, reports, row):
    """Only inspect observations already available on each decision page, after the search."""
    if task.template != "cb01" or task.coordinates != ("x", "z") or row["mode"] != "shadow":
        raise ValueError("coordinate audit requires a fog shadow run")
    queries = []
    history = [Trace.read(report) for _, report in reports]
    unique = {(p, starts, key): rows for p, starts, key, rows in log}
    for (page, starts, action), observations in unique.items():
        reason = lookup_reason(task, starts, action, observations)
        if reason not in {"coordinates_one", "coordinates_multiple"}:
            continue
        start, = starts
        past = history + traces[:page - 1]
        sources = {t.report["id"]: (i, t) for i, t in enumerate(past)}
        matches = []
        for (other, key), values in observations.items():
            if key != action or not coordinates_only(start, other, task.coordinates):
                continue
            for (rid, index), (end, _, _) in values.items():
                number, trace = sources[rid]
                if (trace.keys[index] != action or trace.state_keys[index:index + 2] != (other, end)
                        or trace.report["capture_environment"].get("virtual_clock") != LAB_CLOCK):
                    raise ValueError("unverified coordinate source")
                matches.append(dict(report=number, route=digest(trace.keys[:index + 1]),
                                    before=position(other), after=position(end)))
        # A later result cannot add historical support. It can only check a
        # query whose exact start and complete action were actually played now.
        played = traces[page - 1]
        actual = [position(played.state_key(i + 1)) for i, key in enumerate(played.keys)
                  if not played.problem and key == action and played.state_key(i) == start]
        queries.append(dict(page=page, action=json.loads(action),
                            start=position(start), matches=matches, actual=actual))
    row["queries"] = queries


def count_query(query, widths):
    matched = [m for m in query["matches"] if same_cell(query["start"], m["before"], widths)]
    if not matched:
        return Counter()
    counts = Counter(hits=1)
    if len({m["report"] for m in matched}) >= 2:
        counts["multiple_reports"] += 1
    distinct = len({m["route"] for m in matched}) >= 2 and len({m["report"] for m in matched}) >= 2
    if distinct:
        counts["multiple_routes"] += 1
    outcomes = {m["after"]["strict"] for m in matched}
    if len(outcomes) > 1:
        counts["conflict"] += 1
        if len({m["after"]["rest"] for m in matched}) > 1:
            counts["nonspatial_conflict"] += 1
        return counts
    if distinct:
        counts["supported"] += 1
    if query["actual"]:
        counts["checked"] += 1
        equal = {s["strict"] for s in query["actual"]} == outcomes
        counts["exact"] += int(equal)
        if distinct:
            counts["supported_checked"] += 1
            counts["supported_exact"] += int(equal)
    return counts


def summarize(rows):
    cases, totals = {}, {name: Counter() for name in WIDTHS}
    versions = set()
    for row in rows:
        name = row["case"]
        if name not in ROUTES or name in cases:
            raise ValueError("duplicate or unknown coordinate case")
        task, run = ROUTES[name], row["run"]
        seed, checks, queries = run["seed_check"], run["checks"], run["queries"]
        versions.add((row["revision"], seed["browser"]))
        if (len(versions) != 1 or not row["revision"] or not seed["browser"] or row["clock"] != LAB_CLOCK
                or row["seed"] != task.seed or row["device"] != task.device or row["budget"] != 6
                or run["mode"] != "shadow" or run["problems"] or run["drift"]
                or run["pages"] != 1 + len(checks) + int(run["replay"] is not None)):
            raise ValueError("inconsistent shadow measurement")
        check_shadow_measurement(task, row["clock"], row["budget"], run)
        support = Counter()
        by_width = {label: Counter() for label in WIDTHS}
        seen = set()
        for q in queries:
            key = q["page"], q["start"]["strict"], digest(q["action"])
            if key in seen or q["page"] not in {c["page"] for c in checks} or not q["matches"]:
                raise ValueError("duplicate or unverified query")
            seen.add(key)
            for point in [q["start"], *q["actual"], *(m[k] for m in q["matches"] for k in ("before", "after"))]:
                scaled_coordinates(point)
                if not point["strict"] or not point["rest"]:
                    raise ValueError("missing coordinate signature")
            for match in q["matches"]:
                if (match["before"]["rest"] != q["start"]["rest"]
                        or match["before"]["strict"] == q["start"]["strict"]
                        or all(match["before"][k] == q["start"][k] for k in ("x", "z"))
                        or not match["route"] or type(match["report"]) is not int
                        or not 0 <= match["report"] < len(task.history) + q["page"]):
                    raise ValueError("ineligible coordinate support")
            multiple = len({m["report"] for m in q["matches"]}) > 1
            support["coordinates_multiple" if multiple else "coordinates_one"] += 1
            for label, widths in WIDTHS.items():
                counts = count_query(q, widths)
                by_width[label].update(counts)
                totals[label].update(counts)
        lookups = Counter(run["lookups"])
        if any(support[k] != lookups[k] for k in ("coordinates_one", "coordinates_multiple")):
            raise ValueError("lookup count disagrees with coordinates")
        cases[name] = dict(lookups=lookups, queries=len(queries), decisions=len(checks), buckets=by_width)
    if not cases:
        raise ValueError("empty coordinate measurement")
    return dict(cases=cases, totals=totals)


async def run(output):
    for name, task in ROUTES.items():
        async with sandbox() as services:
            prepared = await prepare(services, task, virtual_clock=True)
            row = await measure(task, prepared, 6, "shadow", audit=collect)
            result = dict(case=name, device=task.device, seed=task.seed, revision=prepared[1],
                          budget=6, clock=LAB_CLOCK, run=row)
            summarize([result])
            print(json.dumps(result, ensure_ascii=False), file=output, flush=True)
            print(name, row["lookups"], flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    files = parser.add_mutually_exclusive_group(required=True)
    files.add_argument("--output", type=Path)
    files.add_argument("--summarize", type=Path)
    args = parser.parse_args()
    if args.output:
        with args.output.open("x", encoding="utf-8") as out:
            asyncio.run(run(out))
    with (args.output or args.summarize).open(encoding="utf-8") as saved:
        print(json.dumps(summarize(json.loads(line) for line in saved), indent=2))
