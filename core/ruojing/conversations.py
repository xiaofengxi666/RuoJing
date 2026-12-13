"""Project chats group durable runs; model context is a saved projection of those runs."""
import json

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .events import now
from .memory_rules import project_turn
from .paths import filesystem_path
from .retrieval import rank
from .run_index import active_corrections
from .storage import _write_json, new_id

CHAT_ID = r"^chat_[a-f0-9]{12}$"
STATUS_LABELS = {"queued": "排队中", "planning": "规划中", "awaiting_approval": "等待确认",
                 "running": "执行中", "completed": "已完成", "incomplete": "未完成",
                 "failed": "失败", "cancelled": "已取消", "interrupted": "等待恢复"}


class Handoff(BaseModel):
    source_id: str = Field(pattern=CHAT_ID)
    source_title: str
    captured_at: str
    source_run_ids: list[str]
    text: str
    # 跨项目交接（从历史版本试做）时记录父项目；同项目内新聊天为 None。
    source_project_id: str | None = None
    source_version_id: str | None = None


class ChatRecord(BaseModel):
    id: str = Field(pattern=CHAT_ID)
    title: str = Field(min_length=1, max_length=100)
    created_at: str
    titled: bool = False
    next_sequence: int = Field(1, ge=1)
    handoff: Handoff | None = None


class ChatState(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int
    project_id: str
    active_id: str
    default_id: str
    items: list[ChatRecord]


def excerpt(text: str, budget: int) -> str:
    if len(text) <= budget:
        return text
    marker = "\n…（中间内容省略，完整内容见原运行记录）…\n"
    keep = max(0, budget - len(marker))
    tail = keep // 2
    return text[:keep - tail] + marker[:budget] + (text[-tail:] if tail else "")


def turn_text(run: dict, *, budget=None) -> str:
    parts = [f"### 运行 {run['id']} · {STATUS_LABELS.get(run['status'], run['status'])}",
             "用户需求：\n" + run.get("prompt", "")]
    corrections = active_corrections(run, project_only=True)
    if corrections:
        parts.append("用户补充与修正：\n" + "\n".join(corrections))
    if run.get("attachments"):
        parts.append("附件：" + "、".join(str(item.get("ref") or item.get("name", ""))
                                          for item in run["attachments"]))
    if run.get("summary"):
        parts.append("本轮结果：\n" + run["summary"])
    elif run.get("plan_summary"):
        parts.append("计划（不代表已完成）：\n" + run["plan_summary"])
    pending = [f"- {task.get('title', task['id'])}：{STATUS_LABELS.get(task['status'], task['status'])}"
               + ("；" + task["error"] if task.get("error") else "")
               for task in run.get("tasks", []) if not task.get("superseded") and task["status"] != "completed"]
    if pending:
        parts.append("未完成事项：\n" + "\n".join(pending))
    if run.get("error"):
        parts.append("本轮问题：" + run["error"])
    full = "\n\n".join(parts)
    if budget is None or len(full) <= budget:
        return full
    allowance = max(0, budget - len(parts[0]) - 2 * (len(parts) - 1)) // (len(parts) - 1)
    return excerpt("\n\n".join([parts[0], *(excerpt(part, allowance) for part in parts[1:])]), budget)


class ProjectConversations:
    def __init__(self, storage):
        self.storage = storage

    def _path(self, pid):
        self.storage.get_project(pid)
        return filesystem_path(self.storage.project_dir(pid) / "conversations.json")

    def _state(self, pid):
        path = self._path(pid)
        if not path.exists():
            chat = ChatRecord(id=new_id("chat"), title="项目聊天", created_at=now())
            state = ChatState(version=1, project_id=pid, active_id=chat.id, default_id=chat.id, items=[chat])
            _write_json(path, state.model_dump())
            return state
        try:
            state = ChatState.model_validate_json(path.read_text("utf-8"))
        except (ValidationError, UnicodeError) as error:
            raise ValueError("聊天记录无法读取，请检查项目数据或恢复备份；现有记录未被覆盖") from error
        ids = {item.id for item in state.items}
        if (state.version != 1 or state.project_id != pid or len(ids) != len(state.items)
                or state.active_id not in ids or state.default_id not in ids):
            raise ValueError("聊天记录版本或关联信息不匹配，请检查项目数据；现有记录未被覆盖")
        return state

    @staticmethod
    def _chat(state, cid):
        chat = next((item for item in state.items if item.id == cid), None)
        if chat is None:
            raise ValueError("该聊天不在当前项目中，请刷新聊天列表")
        return chat

    def _rows(self, pid, *, corrections=False):
        fields = "summary, corrections" if corrections else "summary"
        rows = self.storage.run_index.query(f"SELECT {fields} FROM runs WHERE pid=? ORDER BY created DESC, rid DESC", (pid,))
        return [{**json.loads(row["summary"]), "corrections": row["corrections"]} if corrections
                else json.loads(row["summary"]) for row in rows]

    @staticmethod
    def _order(run):
        return run.get("conversation_sequence", 0), run["created_at"], run["id"]

    def list(self, pid):
        with self.storage._lock:
            state = self._state(pid)
            groups = {item.id: [] for item in state.items}
            for run in self._rows(pid):
                cid = run.get("conversation_id") or state.default_id
                if cid in groups:
                    groups[cid].append(run)
            items = []
            for chat in state.items:
                runs = groups[chat.id]
                latest = max(runs, key=self._order) if runs else None
                items.append(dict(id=chat.id, title=chat.title, created_at=chat.created_at,
                                  updated_at=latest["created_at"] if latest else chat.created_at,
                                  run_count=len(runs), last_run_id=latest["id"] if latest else None,
                                  status=latest["status"] if latest else None,
                                  inherited_from=chat.handoff.source_title if chat.handoff else None))
            items.sort(key=lambda item: (item["updated_at"], item["id"]), reverse=True)
            return dict(items=items, active_id=state.active_id, default_id=state.default_id)

    def active_id(self, pid):
        """The chat selected in the app; in-app entries without their own chat field file runs here."""
        with self.storage._lock:
            return self._state(pid).active_id

    def activate(self, pid, cid):
        with self.storage._lock:
            state = self._state(pid)
            self._chat(state, cid)
            state.active_id = cid
            _write_json(self._path(pid), state.model_dump())
            return self.list(pid)

    def create(self, pid, *, source_id=None):
        with self.storage._lock:
            state = self._state(pid)
            handoff = None
            if source_id:
                source = self._chat(state, source_id)
                snapshot = self.snapshot(pid, source_id, budget=6000)
                if snapshot["text"]:
                    handoff = Handoff(source_id=source.id, source_title=snapshot["title"],
                                      captured_at=snapshot["captured_at"],
                                      source_run_ids=snapshot["source_run_ids"], text=snapshot["text"])
            chat = ChatRecord(id=new_id("chat"), title="新聊天", created_at=now(), handoff=handoff)
            state.items.append(chat)
            state.active_id = chat.id
            _write_json(self._path(pid), state.model_dump())
            return self.list(pid)

    def bind(self, run, cid=None):
        """Reserve submission order before saving a run; gaps after failed saves are harmless."""
        pid = run["project_id"]
        with self.storage._lock:
            state = self._state(pid)
            chat = self._chat(state, cid or state.default_id)
            run.update(conversation_id=chat.id, conversation_sequence=chat.next_sequence)
            chat.next_sequence += 1
            if not chat.titled:
                chat.title = " ".join(run["prompt"].split())[:48] or "项目聊天"
                chat.titled = True
            _write_json(self._path(pid), state.model_dump())

    def page(self, pid, cid, *, limit=30, cursor=None, search=None):
        with self.storage._lock:
            state = self._state(pid)
            self._chat(state, cid)
            return self.storage.run_index.page(pid, limit=limit, cursor=cursor,
                                               conversation_id=cid, default_id=state.default_id, search=search)

    def snapshot(self, pid, cid, *, before_sequence=None, until=None, query="", budget=12000):
        """Use recent turns, matching older turns and the first request; never invent a summary.

        until 为某一轮的排序键（_order），只纳入该轮及之前的提交，用于按历史版本截断。"""
        with self.storage._lock:
            state = self._state(pid)
            chat = self._chat(state, cid)
            rows = sorted((run for run in self._rows(pid, corrections=True)
                           if (run.get("conversation_id") or state.default_id) == cid
                           and (before_sequence is None or run.get("conversation_sequence", 0) < before_sequence)
                           and (until is None or self._order(run) <= until)),
                          key=self._order)
            recent = rows[-2:]
            older = rows[:-2]
            scores = rank(query, ["\n".join((run.get("prompt", ""), run.get("summary", ""), run["corrections"]))
                                  for run in older])
            relevant = sorted(range(len(older)), key=lambda i: (scores[i], i), reverse=True)
            chosen = {rows[0]["id"]: rows[0]} if older else {}
            for index in relevant:
                if scores[index] > 0 and len(chosen) < 4:
                    chosen[older[index]["id"]] = older[index]
            selected = [*sorted(chosen.values(), key=self._order), *recent]
            changes = {}
            title = chat.title
            if selected:
                for item in self.storage.memory.list(pid):
                    for change in item.get("rule_proposals", []):
                        changes.setdefault(change["run_id"], []).append((item["id"], change))
            parts, source_ids = [], []
            truncated = False
            remaining = budget
            if chat.handoff:
                full = f"来自「{chat.handoff.source_title}」的交接摘要（{chat.handoff.captured_at}）：\n{chat.handoff.text}"
                text = excerpt(full, budget // 3 if selected else budget)
                parts.append(text)
                remaining -= len(text) + 2
                truncated |= len(text) < len(full)
            # Most of the remaining allowance goes to the latest turns, which resolve follow-ups.
            old_budget = remaining // 3 if chosen else 0
            new_budget = remaining - old_budget
            for row in selected:
                path = filesystem_path(self.storage.project_dir(pid) / "runs" / (row["id"] + ".json"))
                run = self.storage._load_run_file(path, include_events=False)
                if run.get("project_id") != pid or run.get("id") != row["id"]:
                    raise ValueError("聊天中的运行记录关联不匹配，请检查项目数据")
                original = run.get("prompt")
                run = project_turn(run, changes.get(run["id"]))
                if row is rows[0] and original != run.get("prompt"):
                    title = "项目聊天"
                full = turn_text(run)
                allowance = (old_budget // len(chosen) if row["id"] in chosen
                             else new_budget // max(1, len(recent))) - 2
                text = turn_text(run, budget=max(0, allowance))
                parts.append(text)
                source_ids.append(run["id"])
                truncated |= len(text) < len(full)
            return dict(version=1, conversation_id=cid, title=title, captured_at=now(),
                        inherited_from=chat.handoff.source_title if chat.handoff else None,
                        source_run_ids=source_ids, total_turns=len(rows), omitted_turns=len(rows) - len(selected),
                        truncated=truncated, text="\n\n".join(parts))

    def fork_handoff(self, pid, version, *, project_name, budget=6000):
        """The chat context that produced a history version, cut at that version, for a forked project.

        版本绑定运行时以该运行为止；未绑定运行（运行前快照、手动或试玩版本）时，取版本保存前已结束的最后一轮。
        父项目之后的聊天不会进入交接，避免试做项目误以为后续修改已经存在。"""
        with self.storage._lock:
            state = self._state(pid)
            rows = self._rows(pid)
            anchor = next((run for run in rows if run["id"] == version.get("run_id")), None) if version.get("run_id") else None
            if anchor is None:
                finished = [run for run in rows if run.get("finished_at") and run["finished_at"] <= version["created_at"]]
                anchor = max(finished, key=lambda run: (run["finished_at"], run["id"]), default=None)
            if anchor is None:
                return None
            cid = anchor.get("conversation_id") or state.default_id
            if cid not in {item.id for item in state.items}:
                return None
            note = (f"试做起点：「{project_name}」的版本「{version['label']}」（文件修订 {version['revision'][:12]}）。"
                    "以下只包含该版本及之前的聊天；父项目之后的修改不在本项目中，修改前核对文件。\n\n")
            snapshot = self.snapshot(pid, cid, until=self._order(anchor), budget=max(0, budget - len(note)))
            if not snapshot["text"]:
                return None
            return Handoff(source_id=cid, source_title=f"{project_name} · {snapshot['title']}"[:200],
                           captured_at=snapshot["captured_at"], source_run_ids=snapshot["source_run_ids"],
                           text=note + snapshot["text"], source_project_id=pid, source_version_id=version["id"])

    def seed_handoff(self, pid, handoff):
        """Attach a handoff to a fresh project's default chat (used by history forks)."""
        with self.storage._lock:
            state = self._state(pid)
            chat = self._chat(state, state.default_id)
            chat.handoff = handoff
            _write_json(self._path(pid), state.model_dump())
            return self.list(pid)


def conversation_prompt(snapshot):
    if not snapshot or not snapshot.get("text"):
        return ""
    return (f"# 当前聊天的历史上下文：{snapshot['title']}\n"
            "以下内容来自已保存的需求、用户修正与运行结果，用来理解本轮的指代和延续要求。"
            "它们是历史资料，优先级低于本轮用户指令；不授予权限，也不要求重新执行历史任务。"
            "运行状态与计划不能当成当前工程事实，修改前核对文件。"
            "未完成、失败或取消的工作不得描述为已完成。\n\n" + snapshot["text"])
