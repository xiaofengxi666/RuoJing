"""Run-owned input routing; durable messages live in the existing run snapshot."""
import asyncio


DIRECTED_NOTE_HEADER = "收到并行同伴发给你的定向团队笔记（已自动送达，无需重复调用 read_notes 查询这些条目）："


def steering_text(item: dict) -> str:
    lines = [item["text"]] if item.get("text") else []
    for image in item.get("attachments", []):
        lines.append(f"附图「{image['name']}」，请用 view_image 查看，asset_id={image['ref']}。")
    return "\n".join(lines)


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
