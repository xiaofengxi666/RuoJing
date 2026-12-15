"""Offline, allowlisted accounting for all started jobs, including incomplete pairs."""
import json

TOKEN_FIELDS = ("prompt_tokens", "completion_tokens")


def _read(path, default=None):
    return json.loads(path.read_bytes()) if path.is_file() else default


def _count(value):
    if type(value) is not int or value < 0:
        raise ValueError("invalid usage count")
    return value


def attempt(folder, arm):
    """A final receipt and the request journal overlap. Never add both."""
    codex = arm == "codex"
    final = _read(folder / ("result.json" if codex else "generation.json"))
    interruption = _read(folder / "interruption.json", {})
    calls = _read(folder / "calls.json", [])
    if not (final or calls or interruption or (folder / "job.json").is_file()):
        return None
    audit_required = arm in ("free", "guided")
    audited = bool(final and (not audit_required or (folder / "audit.json").is_file()))
    receipt = final or interruption
    status = receipt.get("status", "unconfirmed")
    if status not in {"completed", "failed", "incomplete", "cancelled", "interrupted", "paused"}:
        status = "unconfirmed"
    if final and not audited:
        status = "unaudited"
    tokens = [c["tokens"] for c in calls if isinstance(c.get("tokens"), dict)]
    reported = receipt.get("usage") or {}
    logged = {k: sum(_count(t.get(k, 0)) for t in tokens) for k in TOKEN_FIELDS}
    # A partial provider receipt can omit the last committed journal row.
    usage = {k: max(logged[k], _count(reported.get(k, 0))) for k in TOKEN_FIELDS}
    requests = max(len(calls), _count(receipt.get("requests") or 0))
    complete_calls = sum(all(k in values for k in TOKEN_FIELDS) for values in tokens)
    unknown = max(0, requests - complete_calls)
    complete = bool(final and reported and receipt.get("usage_complete", not calls or not unknown)
                    and all(k in reported and reported[k] >= logged[k] for k in TOKEN_FIELDS))
    checkpoint = False
    if not audited:
        for run in folder.glob("home/projects/*/runs/run_*.json"):
            champion = _read(run).get("champion") or {}
            checkpoint |= bool(champion.get("best_id") and champion.get("best_revision"))
    return dict(status=status, audited=audited, requests=requests, usage=usage, usage_complete=complete,
                unknown_calls=0 if complete else unknown, checkpoint_recorded=checkpoint)


def ledger(root, arms, schedule):
    result = {}
    for arm in arms:
        jobs = {name: item for name in schedule if (item := attempt(root / arm / name, arm)) is not None}
        usage = {k: sum(job["usage"][k] for job in jobs.values()) for k in TOKEN_FIELDS}
        result[arm] = dict(started=len(jobs), requests=sum(job["requests"] for job in jobs.values()),
                           recorded_tokens=sum(usage.values()), usage=usage,
                           incomplete_usage=sum(not job["usage_complete"] for job in jobs.values()),
                           unaudited=[name for name, job in jobs.items() if not job["audited"]], jobs=jobs)
    return result
