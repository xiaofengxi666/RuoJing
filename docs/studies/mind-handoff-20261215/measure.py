"""Offline eligibility on archived draft checkpoints. Never runs a model or reads live game files."""
import json
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "core"))

from ruojing.runtime.draft_context import compact_delivery, indexed_handoff
from ruojing.runtime.mind_draft import fold_scaffold
from ruojing.runtime.request_guards import (
    PROVENANCE_KEY, PROVENANCE_RUNTIME, fold_blocked_write_payloads,
    repair_tool_call_messages, sanitize_request_messages,
)
from ruojing.runtime.web_creation import fold_duplicate_reads
from ruojing.storage import content_revision, safe_join


class DraftBytes:
    """Resolve archived absolute registration keys against a separate, immutable draft copy."""
    def __init__(self, folder, versions):
        self.folder = folder
        self.keys = {f.replace("\\", "/").split("/game/")[-1]: f for f in versions}

    def game_file_key(self, pid, path):
        return self.keys.get(path)

    def read_game_bytes_snapshot(self, pid, path):
        raw = safe_join(self.folder, path).read_bytes()
        return raw, content_revision(raw)

    def game_file_digest(self, pid, path):
        raw, rev = self.read_game_bytes_snapshot(pid, path)
        return rev, len(raw)


def checkpoints(source):
    history = []
    for raw in source.read_bytes().splitlines():
        record = json.loads(raw)
        if record["type"] != "checkpoint":
            continue
        data = record["data"]
        history = history[:data["base"]] + data["tail"]
        if data["execution"]["phase"] == "sample" and data["execution"].get("mind_draft_done"):
            yield history, data


def index_for(root, history, data):
    # The old checkpoint predates the opt-in bit. Add only that bit to the
    # runtime notice on an analysis copy, retaining all original tool receipts.
    messages = list(history)
    pos, = (i for i, m in enumerate(messages) if m.get("role") == "user"
            and m.get(PROVENANCE_KEY) == PROVENANCE_RUNTIME
            and m.get("content", "").startswith("已进入 GameMind 交付阶段"))
    messages[pos] = dict(messages[pos], _draft_index=True)
    draft = data["result"]["diagnostics"]["mind_draft"]
    assert draft["reason"] in ("pages", "maker") and draft["status"] == "submitted"
    messages, _ = fold_blocked_write_payloads(fold_scaffold(messages), elide_superseded_writes=True)
    messages, _ = fold_duplicate_reads(messages)
    messages, _ = compact_delivery(messages, draft, step=data["execution"]["step"])
    messages, _ = sanitize_request_messages(messages)
    messages, _ = repair_tool_call_messages(messages)
    store = DraftBytes(root / "draft", data["state"]["file_revisions"])
    ctx = SimpleNamespace(project_id="archived", services=SimpleNamespace(storage=store), state=data["state"])
    result, info = indexed_handoff(messages, ctx)
    if not info:
        return set(), 0
    assert result[:-1] == messages and len(result) == len(messages) + 1
    paths = {line.split("（", 1)[0] for line in result[-1]["content"].splitlines()[1:]}
    assert len(paths) == info["files"]
    return paths, info["chars"]


def measure(root):
    source, = (root / "home/projects").glob("prj_*/runtime/rollouts/*/*.jsonl")
    rows = list(checkpoints(source))
    assert len(rows) > 1
    matched = files = projects = requests = 0
    initial = None
    for (history, data), (later, _) in zip(rows, rows[1:]):
        paths, chars = index_for(root, history, data)
        if initial is None:
            initial = dict(step=data["execution"]["step"], files=len(paths), hint_chars=chars)
        calls = next((m.get("tool_calls", []) for m in later[len(history):] if m["role"] == "assistant"), [])
        names = [c["function"]["name"] for c in calls]
        if any(name in {"write_file", "edit_file", "patch_files"} for name in names):
            break
        if not names:  # A repeated checkpoint with no new model response
            continue
        assert set(names) <= {"read_file", "read_project"}, names
        requests += 1
        projects += names.count("read_project")
        for call in calls:
            if call["function"]["name"] == "read_file":
                files += 1
                matched += json.loads(call["function"]["arguments"])["path"] in paths
    else:
        raise ValueError("Missing first edit")
    return dict(**initial, read_only_requests=requests, project_reads=projects, file_reads=files, indexed_reads=matched)


if __name__ == "__main__":
    sources = sys.argv[1:] or [".validation/gm20/trial/live", ".validation/gm22/trial/live",
                               ".validation/gm25/trial/continued"]
    print(json.dumps([measure(Path(folder).resolve()) for folder in sources], indent=2))
