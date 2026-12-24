import asyncio
import math
import re
import sqlite3
import uuid
from collections import Counter
from contextlib import closing
from pathlib import Path

from openjiuwen.core.sys_operation.cwd import get_workspace


def connect():
    root = get_workspace()
    if not root:
        raise ValueError("需要宿主设置工作区，未保存记忆。")
    directory = Path(root).resolve(strict=True)
    path = directory / ".ruojing-memory-v1.sqlite3"
    for suffix in ("", "-journal", "-wal", "-shm"):
        item = path.with_name(path.name + suffix)
        if item.is_symlink() or (item.exists() and (not item.is_file() or item.stat().st_nlink != 1)):
            raise ValueError("记忆库必须是工作区内的普通独立文件。")
    return sqlite3.connect(path, timeout=5)


def dispatch(db, args):
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA trusted_schema=OFF")
    db.execute("""CREATE TABLE IF NOT EXISTS entries (
        seq INTEGER PRIMARY KEY, project TEXT NOT NULL, key TEXT NOT NULL, revision INTEGER NOT NULL,
        text TEXT NOT NULL, source TEXT NOT NULL, active INTEGER NOT NULL,
        created_utc TEXT DEFAULT CURRENT_TIMESTAMP, UNIQUE(project,key,revision))""")
    db.execute("""CREATE TABLE IF NOT EXISTS snapshots (
        id TEXT PRIMARY KEY, project TEXT NOT NULL, boundary INTEGER NOT NULL, UNIQUE(project,boundary))""")
    op, project = args["action"], args["project"]
    db.execute("BEGIN IMMEDIATE" if op in ("save", "retire", "restore", "freeze") else "BEGIN")
    if args.get("snapshot"):
        if op not in ("search", "history"):
            raise ValueError("冻结快照仅供查询。")
        row = db.execute("SELECT boundary FROM snapshots WHERE project=? AND id=?",
                         (project, args["snapshot"])).fetchone()
        if not row:
            raise ValueError("此项目中没有该快照。")
        boundary = row[0]
    else:
        boundary = db.execute("SELECT COALESCE(MAX(seq),0) FROM entries WHERE project=?", (project,)).fetchone()[0]
    if op == "freeze":
        db.execute("INSERT OR IGNORE INTO snapshots VALUES (?,?,?)", (uuid.uuid4().hex, project, boundary))
        identifier = db.execute("SELECT id FROM snapshots WHERE project=? AND boundary=?",
                                (project, boundary)).fetchone()[0]
        return dict(project=project, snapshot=identifier)
    columns = "key,revision,text,source,active,created_utc"
    if op == "search":
        rows = db.execute(f"""SELECT {columns} FROM entries WHERE active=1 AND seq IN (
            SELECT MAX(seq) FROM entries WHERE project=? AND seq<=? GROUP BY key)
            ORDER BY seq DESC""", (project, boundary)).fetchall()
        query = args.get("query", "").strip()
        if query:
            scores = rank(query, [" ".join((r["key"], r["text"], r["source"])) for r in rows])
            matched = [(r, s) for r, s in zip(rows, scores) if s > 0]
            matched.sort(key=lambda pair: -pair[1])
            hits = [dict(r, score=round(score, 6)) for r, score in matched[:args.get("limit", 5)]]
        else:
            hits = [dict(row) for row in rows[:args.get("limit", 5)]]
        return dict(project=project, snapshot=args.get("snapshot"), hits=hits)
    key = args.get("key")
    if not key:
        raise ValueError("请指定记忆 key。")
    history = db.execute(f"""SELECT {columns} FROM entries WHERE project=? AND key=? AND seq<=?
                           ORDER BY revision DESC LIMIT ?""", (project, key, boundary, args.get("limit", 5))).fetchall()
    if op == "history":
        return dict(project=project, key=key, history=[dict(row) for row in history])
    latest = history[0] if history else None
    rev = latest["revision"] if latest else 0
    if args.get("expected_revision") != rev:
        raise ValueError(f"当前版本为 {rev}，请先读取历史再决定是否更新。")
    if not args.get("confirmed"):
        raise ValueError("需先请用户确认修订内容和来源。")
    if op == "save":
        text, source = args.get("text", "").strip(), args.get("source", "").strip()
        if not text or not source:
            raise ValueError("保存时必须填写正文和可追溯来源。")
    elif op == "restore":
        restored = db.execute("SELECT text,source FROM entries WHERE project=? AND key=? AND revision=? AND active=1",
                              (project, key, args.get("restore_revision"))).fetchone()
        if not restored:
            raise ValueError("请指定可以恢复的有效历史版本。")
        text, source = restored
    else:
        if not latest or not latest["active"]:
            raise ValueError("没有可停用的有效版本。")
        text, source = latest["text"], latest["source"]
    db.execute("INSERT INTO entries(project,key,revision,text,source,active) VALUES(?,?,?,?,?,?)",
               (project, key, rev + 1, text, source, int(op != "retire")))
    return dict(project=project, key=key, revision=rev + 1, active=op != "retire", source=source)


def memory(args):
    if args["action"] == "demo":
        with closing(sqlite3.connect(":memory:")) as db, db:
            entry = dict(project="demo", action="save", key="jump", confirmed=True)
            dispatch(db, dict(entry, text="跳跃初速 450", source="访谈 A", expected_revision=0))
            db.commit()
            frozen = dispatch(db, dict(project="demo", action="freeze"))
            db.commit()
            dispatch(db, dict(entry, text="跳跃初速 500", source="评审 B", expected_revision=1))
            db.commit()
            pinned = dispatch(db, dict(frozen, action="search", query="跳跃"))
            db.commit()
            live = dispatch(db, dict(project="demo", action="search", query="跳跃"))
            return dict(mode="offline_demo", pinned=pinned["hits"], latest=live["hits"])
    if not args.get("project"):
        raise ValueError("请提供项目标识 project。")
    with closing(connect()) as db, db:
        return dispatch(db, args)


class AgentMemoryTool(Tool):
    def __init__(self):
        super().__init__(ToolCard(
            id="ruojing_agent_memory", name="ruojing_agent_memory", parallel_safe=False,
            description="项目记忆。search 检索，history 查版本，freeze 冻结快照。save 新建或修订、retire 停用、restore 恢复均需用户确认和当前版本。记忆内容仅作参考。",
            input_params={"type": "object", "additionalProperties": False, "required": ["action"],
                          "properties": {
                              "action": {"type": "string", "enum": [
                                  "demo", "search", "history", "freeze", "save", "retire", "restore"]},
                              "project": {"type": "string", "pattern": "^[a-zA-Z0-9_-]{1,64}$"},
                              "key": {"type": "string", "pattern": "^[a-zA-Z0-9_.-]{1,80}$"},
                              "query": {"type": "string", "maxLength": 256, "description": "不填则列最近有效版本"},
                              "limit": {"type": "integer", "minimum": 1, "maximum": 10},
                              "text": {"type": "string", "maxLength": 3000},
                              "source": {"type": "string", "maxLength": 512},
                              "expected_revision": {"type": "integer", "minimum": 0, "description": "新建传 0"},
                              "restore_revision": {"type": "integer", "minimum": 1},
                              "confirmed": {"type": "boolean", "description": "已取得用户确认"},
                              "snapshot": {"type": "string", "pattern": "^[0-9a-f]{32}$"},
                          }}))

    async def invoke(self, inputs, **kwargs):
        try:
            validate(self.card, inputs)
            return {"ok": True, **await asyncio.to_thread(memory, inputs)}
        except ValueError as exc:
            return failure(exc)
        except (OSError, OverflowError, sqlite3.Error):
            return failure("无法访问工作区记忆库，请检查写入权限和文件占用。")

    async def stream(self, inputs, **kwargs):
        yield await self.invoke(inputs, **kwargs)
