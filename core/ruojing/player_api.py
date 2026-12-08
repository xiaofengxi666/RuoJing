"""Player services scoped to a published work, independent of creator credentials."""
import hashlib
import hmac
import json
import secrets
import sqlite3
import time
import unicodedata
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, HTTPException, Path as PathParam, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field, JsonValue, SecretStr, ValidationError, WrapValidator, field_validator

from . import player_telemetry as telemetry
from .community_api import _path, _post, _post_id, _read, _release_root, player_data_lock

router = APIRouter(prefix="/community/play", tags=["community-players"])
PLAYER_WEB = Path(__file__).with_name("player_web")
Slot = Annotated[str, PathParam(pattern=r"^[A-Za-z0-9_-]{1,40}$")]
RoomCode = Annotated[str, PathParam(pattern=r"^[a-f0-9]{10}$")]
TelemetryWindow = Annotated[
    int | None,
    Query(ge=1, le=telemetry.MAX_RETENTION_DAYS, description="汇总窗口天数，默认采用服务端保留期。查询最多覆盖已保留的数据。"),
]
SESSION_SECONDS = 30 * 24 * 60 * 60
SCHEMA = """
CREATE TABLE IF NOT EXISTS players (
    id INTEGER PRIMARY KEY, name_key TEXT NOT NULL UNIQUE, name TEXT NOT NULL,
    salt BLOB NOT NULL, password_hash BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS sessions (
    digest BLOB PRIMARY KEY, player INTEGER NOT NULL REFERENCES players(id), expires INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS session_expiration ON sessions(expires);
CREATE TABLE IF NOT EXISTS saves (
    player INTEGER NOT NULL REFERENCES players(id), slot TEXT NOT NULL,
    revision INTEGER NOT NULL, data TEXT NOT NULL, PRIMARY KEY(player, slot));
CREATE TABLE IF NOT EXISTS scores (
    board TEXT NOT NULL, player INTEGER NOT NULL REFERENCES players(id), score INTEGER NOT NULL,
    PRIMARY KEY(board, player));
CREATE INDEX IF NOT EXISTS score_order ON scores(board, score DESC, player);
CREATE TABLE IF NOT EXISTS rooms (
    code TEXT PRIMARY KEY, capacity INTEGER NOT NULL, revision INTEGER NOT NULL, data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS members (
    player INTEGER PRIMARY KEY REFERENCES players(id), room TEXT NOT NULL REFERENCES rooms(code) ON DELETE CASCADE);
CREATE INDEX IF NOT EXISTS room_members ON members(room);
"""


class PlayerInput(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Credentials(PlayerInput):
    name: str = Field(min_length=2, max_length=32)
    password: SecretStr = Field(min_length=8, max_length=128)

    @field_validator("name")
    @classmethod
    def clean_name(cls, value):
        name = unicodedata.normalize("NFKC", value).strip()
        if not 2 <= len(name) <= 32 or not all(c.isalnum() or c in "_-" for c in name):
            raise ValueError("玩家名须为 2 至 32 个汉字、字母、数字、下划线或短横线")
        return name


class StateWrite(PlayerInput):
    expected_revision: int = Field(ge=0, strict=True)
    data: JsonValue

    def encoded(self):
        try:
            raw = json.dumps(self.data, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
            size = len(raw.encode("utf-8"))
        except (ValueError, RecursionError):
            raise HTTPException(422, "状态须为有效的 UTF-8 JSON") from None
        if size > 64 * 1024:
            raise HTTPException(413, "每份状态最多 64 KiB")
        return raw


class Score(PlayerInput):
    score: int = Field(ge=-(2**53 - 1), le=2**53 - 1, strict=True)


class CreateRoom(PlayerInput):
    capacity: int = Field(default=4, ge=2, le=8, strict=True)


@contextmanager
def database(request, post_id, *, write=False, project_id=None):
    post_id = _post_id(post_id)
    # Withdrawal waits until SQLite closes the file so it can delete it on Windows.
    with player_data_lock(request, post_id):
        post = _post(_read(_path(request)), post_id)
        if project_id is not None and post["project_id"] != project_id:
            raise HTTPException(404, "此项目没有该发布作品")
        if not post.get("releases"):
            raise HTTPException(404, "作品尚无公开版本")
        path = _release_root(request) / post_id / "players.sqlite3"
        with closing(sqlite3.connect(path, timeout=5)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version < 2:
                schema = (SCHEMA if version == 0 else "") + telemetry.SCHEMA
                db.executescript("BEGIN IMMEDIATE;\n" + schema + "\nPRAGMA user_version=2;\nCOMMIT;")
            with db:
                db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
                yield db


def password_hash(body, salt):
    return hashlib.scrypt(body.password.get_secret_value().encode(), salt=salt, n=2**14, r=8, p=1)


def new_session(db, player):
    token = secrets.token_urlsafe(32)
    now = int(time.time())
    db.execute("DELETE FROM sessions WHERE expires<=?", (now,))
    db.execute("INSERT INTO sessions VALUES(?,?,?)",
               (hashlib.sha256(token.encode()).digest(), player["id"], now + SESSION_SECONDS))
    return {"token": token, "player": {"id": player["id"], "name": player["name"]}}


def session_player(db, digest):
    return db.execute("""SELECT p.id, p.name, s.digest FROM sessions s JOIN players p ON p.id=s.player
                         WHERE s.digest=? AND s.expires>?""", (digest, int(time.time()))).fetchone()


def authenticated(db, request):
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() == "bearer" and len(token) == 43 and token.isascii():
        if player := session_player(db, hashlib.sha256(token.encode()).digest()):
            return player
    raise HTTPException(401, "请先登录本作品的玩家账号")


@router.get("/sdk/player.js")
def player_sdk():
    return FileResponse(PLAYER_WEB / "player.js", media_type="text/javascript")


@router.get("/sdk/host.js")
def player_host():
    return FileResponse(PLAYER_WEB / "host.js", media_type="text/javascript")


@router.get("/sdk/player.css")
def player_css():
    return FileResponse(PLAYER_WEB / "player.css", media_type="text/css")


def _validate_telemetry_body(value, handler):
    try:
        return handler(value)
    except ValidationError:
        # Omit rejected input, which can contain identifiers or non-finite numbers.
        raise RequestValidationError([{
            "loc": ("body",), "type": "value_error", "msg": "匿名统计事件无效，请确认已同意且仅提交允许的字段",
        }]) from None


def _telemetry_retention_days():
    try:
        return telemetry.retention_policy_days()
    except ValueError as error:
        raise HTTPException(500, str(error)) from None


@router.post("/{post_id}/player/telemetry", status_code=202)
def record_telemetry(post_id: str, body: Annotated[telemetry.TelemetryEvent, WrapValidator(_validate_telemetry_body)],
                     request: Request) -> dict[str, bool]:
    days = _telemetry_retention_days()
    with database(request, post_id, write=True) as db:
        now = int(time.time())
        telemetry.prune_expired(db, now, days)
        telemetry.insert_event(db, body, now)
    return {"accepted": True}


def read_telemetry_summary(request: Request, post_id: str, retention_days: int | None, *,
                           project_id: str | None = None) -> telemetry.TelemetrySummary:
    policy = _telemetry_retention_days()
    with database(request, post_id, write=True, project_id=project_id) as db:
        now = int(time.time())
        telemetry.prune_expired(db, now, policy)
        window = policy if retention_days is None else min(retention_days, policy)
        return telemetry.summarize(db, post_id, now, window)


@router.get("/{post_id}/player/telemetry/summary")
def get_telemetry_summary(post_id: str, request: Request, retention_days: TelemetryWindow = None) -> telemetry.TelemetrySummary:
    return read_telemetry_summary(request, post_id, retention_days)


@router.post("/{post_id}/player/register", status_code=201)
def register(post_id: str, body: Credentials, request: Request):
    with database(request, post_id, write=True) as db:
        if db.execute("SELECT 1 FROM players WHERE name_key=?", (body.name.casefold(),)).fetchone():
            raise HTTPException(409, "该玩家名已注册")
        salt = secrets.token_bytes(16)
        pid = db.execute("INSERT INTO players(name_key,name,salt,password_hash) VALUES(?,?,?,?)",
                         (body.name.casefold(), body.name, salt, password_hash(body, salt))).lastrowid
        return new_session(db, {"id": pid, "name": body.name})


@router.post("/{post_id}/player/login")
def login(post_id: str, body: Credentials, request: Request):
    with database(request, post_id) as db:
        player = db.execute("SELECT * FROM players WHERE name_key=?", (body.name.casefold(),)).fetchone()
    derived = password_hash(body, player["salt"] if player else bytes(16))
    if not player or not hmac.compare_digest(derived, player["password_hash"]):
        raise HTTPException(401, "玩家名或密码错误")
    with database(request, post_id, write=True) as db:
        return new_session(db, player)


@router.get("/{post_id}/player/me")
def current_player(post_id: str, request: Request):
    with database(request, post_id) as db:
        player = authenticated(db, request)
        return {"id": player["id"], "name": player["name"]}


@router.delete("/{post_id}/player/session", status_code=204)
def logout(post_id: str, request: Request):
    with database(request, post_id, write=True) as db:
        db.execute("DELETE FROM sessions WHERE digest=?", (authenticated(db, request)["digest"],))


@router.get("/{post_id}/player/saves")
def list_saves(post_id: str, request: Request):
    with database(request, post_id) as db:
        pid = authenticated(db, request)["id"]
        return [dict(r) for r in db.execute("SELECT slot,revision FROM saves WHERE player=? ORDER BY slot", (pid,))]


@router.get("/{post_id}/player/saves/{slot}")
def load_save(post_id: str, slot: Slot, request: Request):
    with database(request, post_id) as db:
        pid = authenticated(db, request)["id"]
        row = db.execute("SELECT revision,data FROM saves WHERE player=? AND slot=?", (pid, slot)).fetchone()
        return {"revision": row["revision"], "data": json.loads(row["data"])} if row else {"revision": 0, "data": None}


@router.put("/{post_id}/player/saves/{slot}")
def store_save(post_id: str, slot: Slot, body: StateWrite, request: Request):
    raw = body.encoded()
    with database(request, post_id, write=True) as db:
        pid = authenticated(db, request)["id"]
        row = db.execute("SELECT revision FROM saves WHERE player=? AND slot=?", (pid, slot)).fetchone()
        if (row["revision"] if row else 0) != body.expected_revision:
            raise HTTPException(409, "存档已更新，请重新读取")
        if not row and db.execute("SELECT count(*) FROM saves WHERE player=?", (pid,)).fetchone()[0] >= 32:
            raise HTTPException(409, "每位玩家最多使用 32 个存档槽")
        revision = body.expected_revision + 1
        db.execute("INSERT OR REPLACE INTO saves VALUES(?,?,?,?)", (pid, slot, revision, raw))
        return {"revision": revision}


@router.get("/{post_id}/player/boards/{board}")
def leaderboard(post_id: str, board: Slot, request: Request):
    with database(request, post_id) as db:
        return [dict(row) for row in db.execute("""SELECT p.name, s.score FROM scores s JOIN players p ON p.id=s.player
                    WHERE s.board=? ORDER BY s.score DESC,s.player LIMIT 50""", (board,))]


@router.post("/{post_id}/player/boards/{board}")
def submit_score(post_id: str, board: Slot, body: Score, request: Request):
    with database(request, post_id, write=True) as db:
        pid = authenticated(db, request)["id"]
        db.execute("""INSERT INTO scores VALUES(?,?,?) ON CONFLICT(board,player)
                      DO UPDATE SET score=max(scores.score,excluded.score)""", (board, pid, body.score))
        best = db.execute("SELECT score FROM scores WHERE board=? AND player=?", (board, pid)).fetchone()[0]
        return {"score": best}


def membership(db, pid):
    row = db.execute("SELECT room FROM members WHERE player=?", (pid,)).fetchone()
    return row["room"] if row else None


def room_view(db, code):
    row = db.execute("SELECT * FROM rooms WHERE code=?", (code,)).fetchone()
    if not row:
        raise HTTPException(404, "房间不存在或已经关闭")
    members = db.execute("""SELECT p.id,p.name FROM members m JOIN players p ON p.id=m.player
                            WHERE m.room=? ORDER BY p.id""", (code,))
    return {"code": code, "capacity": row["capacity"], "revision": row["revision"],
            "members": [dict(m) for m in members], "data": json.loads(row["data"])}


@router.get("/{post_id}/player/room")
def current_room(post_id: str, request: Request):
    with database(request, post_id) as db:
        code = membership(db, authenticated(db, request)["id"])
        return room_view(db, code) if code else None


@router.post("/{post_id}/player/rooms", status_code=201)
def create_room(post_id: str, body: CreateRoom, request: Request):
    with database(request, post_id, write=True) as db:
        pid = authenticated(db, request)["id"]
        if membership(db, pid):
            raise HTTPException(409, "请先离开当前房间")
        code = secrets.token_hex(5)
        db.execute("INSERT INTO rooms VALUES(?,?,1,'null')", (code, body.capacity))
        db.execute("INSERT INTO members VALUES(?,?)", (pid, code))
        return room_view(db, code)


@router.post("/{post_id}/player/rooms/{code}/join")
def join_room(post_id: str, code: RoomCode, request: Request):
    with database(request, post_id, write=True) as db:
        pid = authenticated(db, request)["id"]
        room = room_view(db, code)
        current = membership(db, pid)
        if current == code:
            return room
        if current or len(room["members"]) >= room["capacity"]:
            raise HTTPException(409, "请先离开当前房间" if current else "房间已满")
        db.execute("INSERT INTO members VALUES(?,?)", (pid, code))
        db.execute("UPDATE rooms SET revision=revision+1 WHERE code=?", (code,))
        return room_view(db, code)


@router.put("/{post_id}/player/rooms/{code}")
def update_room(post_id: str, code: RoomCode, body: StateWrite, request: Request):
    raw = body.encoded()
    with database(request, post_id, write=True) as db:
        if membership(db, authenticated(db, request)["id"]) != code:
            raise HTTPException(403, "仅房间成员可以同步状态")
        if not db.execute("UPDATE rooms SET revision=revision+1,data=? WHERE code=? AND revision=?",
                          (raw, code, body.expected_revision)).rowcount:
            raise HTTPException(409, "房间已更新，请重新读取")
        return room_view(db, code)


@router.delete("/{post_id}/player/rooms/{code}/membership", status_code=204)
def leave_room(post_id: str, code: RoomCode, request: Request):
    with database(request, post_id, write=True) as db:
        pid = authenticated(db, request)["id"]
        if db.execute("DELETE FROM members WHERE player=? AND room=?", (pid, code)).rowcount:
            db.execute("UPDATE rooms SET revision=revision+1 WHERE code=?", (code,))
            db.execute("DELETE FROM rooms WHERE code=? AND NOT EXISTS(SELECT 1 FROM members WHERE room=?)", (code, code))
