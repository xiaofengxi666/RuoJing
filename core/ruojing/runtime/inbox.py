"""Run-owned input routing; durable messages live in the existing run snapshot."""
import asyncio


DIRECTED_NOTE_HEADER = "收到并行同伴发给你的定向团队笔记（已自动送达，无需重复调用 read_notes 查询这些条目）："
STEERING_MERGE_SEPARATOR = "\n\n"
DELIVERY_MODES = frozenset({"steer", "queue", "interject"})


def normalize_delivery_mode(item: dict) -> str:
    """Normalize steering delivery mode: steer (default), queue (next turn), or interject (urgent)."""
    mode = str(item.get("delivery_mode") or item.get("mode") or "steer").strip().lower()
    return mode if mode in DELIVERY_MODES else "steer"


def has_interrupting_steering(items: list[dict], *, include_steer: bool = True) -> bool:
    """Return True when any pending steering item should interrupt the current step."""
    for item in items:
        mode = normalize_delivery_mode(item)
        if mode == "interject" or (include_steer and mode == "steer"):
            return True
    return False


def steering_text(item: dict) -> str:
    lines = [item["text"]] if item.get("text") else []
    for image in item.get("attachments", []):
        lines.append(f"附图「{image['name']}」，请用 view_image 查看，asset_id={image['ref']}。")
    return "\n".join(lines)


def can_merge_steering_front(item: dict, *, skip_ids: set[str] | frozenset[str] = frozenset()) -> bool:
    """Eligible front entry for steering batch merge: active plain user prompt with text."""
    if item.get("status") == "withdrawn" or item.get("synthetic"):
        return False
    if item.get("id") in skip_ids:
        return False
    return bool((item.get("text") or "").strip())


def can_merge_steering_follower(
    item: dict,
    *,
    front_target: str | None = None,
    skip_ids: set[str] | frozenset[str] = frozenset(),
) -> bool:
    """Follower entry: same target scope, no attachments, and not held/skipped."""
    if not can_merge_steering_front(item, skip_ids=skip_ids):
        return False
    if item.get("attachments"):
        return False
    if normalize_delivery_mode(item) == "interject":
        return False
    return item.get("target_task_id") == front_target


def combine_steering_batch(
    items: list[dict],
    *,
    skip_ids: set[str] | frozenset[str] = frozenset(),
) -> list[dict]:
    """Merge consecutive plain queued steering prompts into compact batches while preserving order."""
    merged: list[dict] = []
    index = 0
    total = len(items)
    while index < total:
        front = items[index]
        if not can_merge_steering_front(front, skip_ids=skip_ids):
            merged.append(dict(front))
            index += 1
            continue
        group = [front]
        front_target = front.get("target_task_id")
        cursor = index + 1
        while cursor < total and can_merge_steering_follower(
            items[cursor], front_target=front_target, skip_ids=skip_ids
        ):
            group.append(items[cursor])
            cursor += 1
        if len(group) == 1:
            merged.append(dict(front))
        else:
            texts = [str(item.get("text") or "").strip() for item in group]
            combined = dict(front)
            combined["text"] = STEERING_MERGE_SEPARATOR.join(texts)
            combined["combined_ids"] = [item.get("id") for item in group if item.get("id") is not None]
            combined["combined_seqs"] = [item.get("seq") for item in group if item.get("seq") is not None]
            combined["combined_texts"] = texts
            merged.append(combined)
        index = cursor
    return merged


def format_steering_batch(items: list[dict], *, skip_ids: set[str] | frozenset[str] = frozenset()) -> str:
    """Render queued steering entries with merged plain follow-ups."""
    rendered: list[str] = []
    for entry in combine_steering_batch(items, skip_ids=skip_ids):
        seqs = entry.get("combined_seqs")
        if seqs and len(seqs) > 1:
            prefix = f"[{seqs[0]}..{seqs[-1]}]"
        else:
            prefix = f"[{entry.get('seq')}]"
        if normalize_delivery_mode(entry) == "interject":
            prefix = f"{prefix} [紧急插话]"
        rendered.append(f"{prefix} {steering_text(entry)}")
    return STEERING_MERGE_SEPARATOR.join(rendered)


def note_targets_task(note: dict, task_id: str | None, role: str | None) -> bool:
    if not task_id or note.get("task_id") == task_id or not note.get("seq"):
        return False
    mentions = note.get("mentions")
    if not isinstance(mentions, dict):
        return False
    return task_id in mentions.get("task_ids", ()) or bool(role and role in mentions.get("roles", ()))


class RunInbox:
    def __init__(self, run):
        self.run = run
        self.changed = asyncio.Event()

    def messages(self, task_id):
        return [item for item in self.run.get("steering", [])
                if not item.get("target_task_id") or item["target_task_id"] == task_id]

    def directed_notes(self, task_id: str | None, role: str | None) -> list[dict]:
        return [note for note in self.run.get("notes", []) if note_targets_task(note, task_id, role)]

    def mark_note_received(self, seq: int, session_id: str) -> bool:
        receipts = self.run.setdefault("note_receipts", {})
        readers = receipts.setdefault(str(seq), [])
        if session_id not in readers:
            readers.append(session_id)
            return True
        return False

    def notify(self):
        event, self.changed = self.changed, asyncio.Event()
        event.set()

    def restore_receipts(self, journals):
        changed = False
        for journal in journals:
            snapshot = journal.snapshot()
            if not snapshot:
                continue
            execution = snapshot.get("execution", {})
            cursor = int(execution.get("steering_seen", 0))
            note_cursor = int(execution.get("note_seen", 0))
            session_id = journal.identity["session_id"]
            role = journal.identity.get("role")
            # Task IDs cannot contain a colon. A fresh verification pass may have its own session.
            task_id = session_id.split(":", 2)[1] if session_id.startswith("task:") else None
            for item in self.run.get("steering", []):
                if (item.get("status") == "withdrawn" or item.get("seq", 0) > cursor
                        or item.get("target_task_id") and item["target_task_id"] != task_id):
                    continue
                readers = item.setdefault("received_by", [])
                if session_id not in readers:
                    readers.append(session_id)
                    item["received"] = True
                    changed = True
            if note_cursor > 0 and task_id:
                for note in self.directed_notes(task_id, role):
                    if note["seq"] <= note_cursor and self.mark_note_received(note["seq"], session_id):
                        changed = True
        return changed

    async def wait(self, task_id, after, *, role=None, after_note=None):
        # Check the durable cursor before subscribing, including when a message
        # arrived between create_task() and the first execution of this coroutine.
        while not (
            any(item.get("status") != "withdrawn" and item["seq"] > after
                for item in self.messages(task_id))
            or (after_note is not None and any(
                note["seq"] > after_note for note in self.directed_notes(task_id, role)))
        ):
            await self.changed.wait()
