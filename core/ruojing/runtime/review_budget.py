"""Local, observational estimates for a pair of automatic GameMind reviews.

Only numeric measurements and opaque keys leave a run. A prediction does not
authorize an edit, sign a review, reserve tokens or enter the model transcript.
"""
from __future__ import annotations

import math
import sqlite3
from contextlib import closing

from .harness import digest


DEVICES = ("desktop", "mobile")
WINDOW = 40
MIN_PAIRS = 5
FIELDS = ("tokens", "output", "ms")
PER_REVIEW = dict(tokens=12000, output=1500, ms=20000)


def _profile(ctx, reports):
    cfg = ctx.services.settings.section("llm")
    model = cfg.get("vision_model") or cfg.get("model")
    # Match the planned input, which is available before either model call.
    # Only hash configuration relevant to the review. Never serialize the provider config.
    shape = []
    for item in reports:
        env = item.get("capture_environment") or {}
        shape.append((item["device"], env.get("width"), env.get("height"),
                      env.get("device_scale_factor"), len(item.get("screenshots") or ())))
    return model, digest([1, model, cfg.get("reasoning_effort", "auto"), cfg.get("protocol"),
                          digest(cfg.get("base_url", "")), cfg.get("managed_cloud", False),
                          cfg.get("temperature"), sorted(shape),
                          bool(ctx.state["game_production"].get("game_mind_draft"))])


def _history(ctx, profile, identity, measurement=None):
    # Bounded, non-authoritative cache shared by projects in this local data directory.
    # A busy or unavailable cache must never interrupt creation or a resumed review.
    root = getattr(ctx.services.storage, "root", None)
    if root is None:
        raise OSError("No local project storage")
    path = root.parent / "review-usage.sqlite3"
    if measurement is None and not path.is_file():
        return []
    with closing(sqlite3.connect(path, timeout=0.05)) as db, db:
        if measurement is not None:
            db.execute("CREATE TABLE IF NOT EXISTS pairs (sample TEXT UNIQUE, profile TEXT, "
                       "tokens INTEGER, output INTEGER, ms INTEGER)")
            db.execute("INSERT OR IGNORE INTO pairs VALUES (?, ?, ?, ?, ?)",
                       (identity, profile, *(measurement[k] for k in FIELDS)))
            db.execute("DELETE FROM pairs WHERE rowid IN "
                       "(SELECT rowid FROM pairs ORDER BY rowid DESC LIMIT -1 OFFSET 1024)")
            return
        rows = db.execute("SELECT tokens, output, ms FROM pairs WHERE profile=? AND sample<>? "
                          "ORDER BY rowid DESC LIMIT ?", (profile, identity, WINDOW))
        return [dict(zip(FIELDS, row)) for row in rows
                if all(type(n) is int and n > 0 for n in row) and row[0] > row[1]]


def forecast(history):
    base = {key: 2 * cost for key, cost in PER_REVIEW.items()}
    result = dict(samples=len(history), baseline=base, estimate=base.copy(), method="fallback")
    if len(history) < MIN_PAIRS:
        return result
    # Use the same paired observations for all three bounds. Raise the marginal
    # rank until at least 90% of *pairs* fit all bounds together.
    columns = {key: sorted(row[key] for row in history) for key in FIELDS}
    minimum = math.ceil(len(history) * .9)
    for rank in range(minimum, len(history) + 1):
        estimate = {k: max(base[k], columns[k][rank - 1]) for k in FIELDS}
        covered = sum(all(row[k] <= estimate[k] for k in FIELDS) for row in history)
        if covered >= minimum:
            result.update(method="history", estimate=estimate, covered=covered)
            break
    return result


def begin(agent, revision, contract, selected):
    """Freeze the estimate before the first request. Continue the same pair after a pause."""
    if not selected:
        return
    ctx = agent.ctx
    diagnostics = agent.result.diagnostics
    ids = {report["device"]: report["id"] for report in selected}
    if (not ctx.run_id or not contract or len(selected) != len(ids) or any(
            r.get("run_id") != ctx.run_id or r.get("revision") != revision
            or r.get("contract_hash") != contract or not r.get("ok") for r in selected)):
        return
    previous = diagnostics.get("review_forecasts", [])
    for item in reversed(previous):
        if (item["revision"] == revision and item["contract"] == contract
                and all(item["evidence"].get(k) == v for k, v in ids.items())):
            return item
    if set(ids) != set(DEVICES) or len(set(ids.values())) != 2:
        return
    model, profile = _profile(ctx, selected)
    identity = digest([ctx.run_id, revision, contract, ids])
    try:
        projection = forecast(_history(ctx, profile, identity))
    except (sqlite3.Error, OSError):
        projection = dict(forecast([]), cache_unavailable=True)
    item = dict(revision=revision, contract=contract, evidence=ids, sample=identity, profile=profile,
                model=model, **projection)
    diagnostics.setdefault("review_forecasts", []).append(item)
    return item


def observe(agent, item, report, ok):
    if not item or item.get("actual") or item.get("ineligible"):
        return
    ctx = agent.ctx
    device = report["device"]
    evidence = ctx.state.get("playtests", {}).get(report["id"]) or {}
    calls = [c for c in agent.result.model_calls if c.get("purpose") == "review_playtest"
             and c.get("review_evidence_id") == report["id"]]
    if (not ok or not evidence.get("visual_review") or not evidence.get("report_sha")
            or evidence.get("device") != device or evidence.get("id") != report["id"]
            or evidence.get("run_id") != ctx.run_id
            or evidence.get("revision") != item["revision"] or evidence.get("contract_hash") != item["contract"]
            or item["evidence"].get(device) != report["id"] or len(calls) != 1):
        item["ineligible"] = "evidence"
        return
    call = calls[0]
    if call.get("model") != item["model"]:
        item["ineligible"] = "configuration"
        return
    # A durable budget replay returns the original usage, but its local wait
    # measures deserialization. It cannot calibrate provider latency.
    if (call.get("status") != "completed" or not call.get("request_id") or call.get("budget_replay")
            or not all(type(call.get(k)) is int and call[k] > 0
                       for k in ("prompt_tokens", "completion_tokens", "elapsed_ms"))):
        item["ineligible"] = "usage"
        return
    measured = item.setdefault("devices", {})
    measured[device] = dict(request_id=call["request_id"], effort=call.get("reasoning_effort"),
                            report_sha=evidence["report_sha"],
                            tokens=call["prompt_tokens"] + call["completion_tokens"],
                            output=call["completion_tokens"], ms=call["elapsed_ms"])
    if len(measured) != 2:
        return
    current = []
    for name, key in item["evidence"].items():
        row = ctx.state["playtests"].get(key)
        if (not row or row.get("id") != key or row.get("device") != name or not row.get("ok")
                or not row.get("visual_review") or row.get("report_sha") != measured[name]["report_sha"]
                or row.get("run_id") != ctx.run_id or row.get("revision") != item["revision"]
                or row.get("contract_hash") != item["contract"]):
            item["ineligible"] = "evidence"
            return
        current.append(row)
    if (len({d["request_id"] for d in measured.values()}) != 2
            or len({d["effort"] for d in measured.values()}) != 1
            or _profile(ctx, current)[1] != item["profile"]):
        item["ineligible"] = "configuration"
        return
    actual = {k: sum(d[k] for d in measured.values()) for k in FIELDS}
    item["actual"] = actual
    item["over"] = [k for k in FIELDS if actual[k] > item["estimate"][k]]
    try:
        _history(ctx, item["profile"], item["sample"], actual)
    except (sqlite3.Error, OSError):
        item["cache_unavailable"] = True
