"""Offline replay on archived GameMind requests. Pass a separate core directory to measure another revision."""
import json
import sys
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[3]
ARCHIVES = ROOT / ".validation"
CORE = Path(sys.argv[1]).resolve() if __name__ == "__main__" and len(sys.argv) > 1 else ROOT / "core"
if not (CORE / "ruojing/runtime/draft_context.py").is_file():
    raise SystemExit(f"Missing GameMind backend in {CORE}")
sys.path.insert(0, str(CORE))

from ruojing import visual_context
from ruojing.model_policy import estimate_text_tokens, estimate_tokens
from ruojing.runtime import draft_context
from ruojing.runtime.context import model_messages
from ruojing.runtime.mind_draft import fold_scaffold
from ruojing.runtime.native_images import REFS_KEY, attach_native_images
from ruojing.runtime.request_guards import fold_blocked_write_payloads, repair_tool_call_messages, sanitize_request_messages
from ruojing.runtime.web_creation import fold_duplicate_reads


def read(path):
    return json.loads(path.read_bytes())


def samples(path):
    history, pending = [], None
    for line in path.read_bytes().splitlines():
        event = json.loads(line)
        if event["type"] != "checkpoint":
            continue
        data = event["data"]
        history = history[:data["base"]] + data["tail"]
        state = data["execution"]
        if state["phase"] == "sample":
            pending = history, data
        elif state["phase"] == "tools" and pending and pending[1]["execution"]["step"] == state["step"]:
            if state["calls"]:
                yield pending
            pending = None


def mark_archived_pair(messages, state, diagnostics):
    # Older archives have no per-frame marker. Require the original runtime message,
    # a successful attempt on that revision and references to both actual route IDs.
    revision = state.get("mind_attempted")
    if not revision or not any(d["revision"] == revision and d["status"] == "played"
                               for d in diagnostics.get("mind_delivery", [])):
        return
    for i, msg in enumerate(messages):
        refs = msg.get(REFS_KEY)
        if (not refs or msg["role"] != "user" or msg.get("_provenance") != "runtime"
                or not msg["content"].startswith("GameMind 自动试玩结果")):
            continue
        report = json.loads(msg["content"].splitlines()[-1])
        if report["revision"] != revision or report["status"] != "played":
            continue
        devices = {r["device"] for r in report["routes"] if r["ok"] and "idle_ms" not in r
                   and any(f'/{r["id"]}/' in ref["path"] for ref in refs)}
        if devices == {"mobile", "desktop"}:
            messages[i] = {**msg, REFS_KEY: [dict(ref, mind_played=revision) for ref in refs]}


def maker(history, data, run_id, storage, counts, seen):
    state, diag = data["execution"], data["result"]["diagnostics"]
    if state.get("mind_draft_done") or state.get("mind_drafting"):
        history = fold_scaffold(history)
    out, _ = fold_blocked_write_payloads(history, elide_superseded_writes=True)
    out, _ = fold_duplicate_reads(out)
    if not state.get("steering_seen"):
        if state.get("mind_draft_done"):
            out, _ = draft_context.compact_delivery(out, diag.get("mind_draft"), step=state["step"])
        elif state.get("mind_preview"):
            ctx = SimpleNamespace(run_id=run_id, state=data["state"])
            out, _ = draft_context.compact_opening(out, ctx, diag, state["step"])
    out, _ = sanitize_request_messages(out)
    out, _ = repair_tool_call_messages(out)
    counts["history"] += estimate_tokens(model_messages(out))
    batch = None
    if hasattr(draft_context, "delivery_images"):
        mark_archived_pair(out, state, diag)
        out, batch, _ = draft_context.delivery_images(out, dict(state, mind_seen_frames=seen), "maker")
    paths = set()
    sent = attach_native_images(out, storage, "archive", enabled=True, sent_paths=paths)
    images = sum(p.get("type") == "image_url" for m in sent if isinstance(m.get("content"), list) for p in m["content"])
    assert images == sum(len(msg.get(REFS_KEY, [])) for msg in out)
    counts.update(requests=1, maker=estimate_tokens(model_messages(sent)), images=images)
    return batch[0] if batch and batch[1] <= paths else seen


def review(report, counts):
    checks, context = report["checks"], report["visual_review"]["review_context"]
    assert context["focus"] == report["visual_review"]["focus"]
    if hasattr(visual_context, "review_checks_text"):
        text = visual_context.review_checks_text(checks)
        prompt = visual_context.playtest_context_prompt(context)
    else:
        text = json.dumps(checks, ensure_ascii=False)[:6000]
        prompt = visual_context.visual_context_prompt(context)
    rows = json.loads(text)
    if isinstance(rows, dict):
        rows = [dict(zip(rows["columns"], row, strict=True)) for row in rows["rows"]]
    assert rows == checks
    counts.update(reports=1, assertions=len(rows), checks=estimate_text_tokens(text),
                  context=estimate_text_tokens(prompt.splitlines()[-1]))


def measure(folder):
    info = read(folder / "generation.json")
    home = (folder / info["game"]).resolve().parent
    assert home.is_relative_to(folder.resolve())
    storage = SimpleNamespace(project_dir=lambda _: home)
    path, = (home / "runtime/rollouts").glob("*/*.jsonl")
    counts, seen, played = Counter(), None, False
    run = read(folder / info["run_file"])
    if not run["game_production"].get("game_mind"):
        return counts
    for history, data in samples(path):
        played = played or any((m.get("_tool_receipt") or {}).get("tool_name") == "play_game" for m in history)
        if played and data["execution"].get("mind_opening"):
            seen = maker(history, data, run["id"], storage, counts, seen)
    if counts:
        for path in (home / "runtime/playtests").glob("*/report.json"):
            record = read(path)
            if record.get("visual_review"):
                review(record, counts)
    return counts


if __name__ == "__main__":
    folders = [p.parent for group in ("rq02", "rj17") for p in sorted((ARCHIVES / group / "mind").glob("*/generation.json"))
               if ".err" not in p.parent.name]
    folders += [ARCHIVES / key for key in ("gm20/trial/live", "gm22/trial/live", "gm25/trial/continued")]
    cases = {p.relative_to(ARCHIVES).as_posix(): stats for p in folders if (stats := measure(p))}
    print(json.dumps(dict(archives=len(cases), total=sum(cases.values(), Counter()), cases=cases), indent=2))
