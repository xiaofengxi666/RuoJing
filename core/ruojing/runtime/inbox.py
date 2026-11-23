"""Run-owned input routing; durable messages live in the existing run snapshot."""
import asyncio


def steering_text(item: dict) -> str:
    lines = [item["text"]] if item.get("text") else []
    for image in item.get("attachments", []):
        lines.append(f"附图「{image['name']}」，请用 view_image 查看，asset_id={image['ref']}。")
    return "\n".join(lines)


class RunInbox:
    def __init__(self, run):
        self.run = run
        self.changed = asyncio.Event()

    def messages(self, task_id):
        return [item for item in self.run.get("steering", [])
                if not item.get("target_task_id") or item["target_task_id"] == task_id]

    def notify(self):
        event, self.changed = self.changed, asyncio.Event()
        event.set()

    def restore_receipts(self, journals):
        changed = False
        for journal in journals:
            snapshot = journal.snapshot()
            if not snapshot:
                continue
            cursor = int(snapshot.get("execution", {}).get("steering_seen", 0))
            session_id = journal.identity["session_id"]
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
        return changed

    async def wait(self, task_id, after):
        # Check the durable cursor before subscribing, including when a message
        # arrived between create_task() and the first execution of this coroutine.
        while not any(item.get("status") != "withdrawn" and item["seq"] > after
                      for item in self.messages(task_id)):
            await self.changed.wait()
