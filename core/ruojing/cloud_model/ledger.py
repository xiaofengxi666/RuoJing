"""Transactional balances, reservations and sessions for the hosted model."""

import hashlib
import hmac
import os
import secrets
import sqlite3
import time
from contextlib import closing, contextmanager
from pathlib import Path

from . import Login, ModelOffer, RunCharges, Wallet, valid_reference

SESSION_SECONDS = 30 * 86400

SCHEMA = """
CREATE TABLE IF NOT EXISTS accounts (
    id INTEGER PRIMARY KEY, username TEXT UNIQUE NOT NULL, salt BLOB NOT NULL,
    password_hash BLOB NOT NULL, available INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS sessions (
    digest BLOB PRIMARY KEY, account INTEGER NOT NULL REFERENCES accounts(id), expires INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS sessions_expiry ON sessions(expires);
CREATE TABLE IF NOT EXISTS media_tasks (
    task TEXT PRIMARY KEY, account INTEGER NOT NULL REFERENCES accounts(id)
);
CREATE TABLE IF NOT EXISTS credits (
    reference TEXT PRIMARY KEY, account INTEGER NOT NULL REFERENCES accounts(id),
    points INTEGER NOT NULL CHECK(points != 0), at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS credits_history ON credits(account, at DESC);
CREATE TABLE IF NOT EXISTS requests (
    account INTEGER NOT NULL REFERENCES accounts(id), reference TEXT NOT NULL, run TEXT NOT NULL, model TEXT NOT NULL,
    reserved INTEGER NOT NULL CHECK(reserved > 0), expires INTEGER NOT NULL, at INTEGER NOT NULL,
    charged INTEGER CHECK(charged >= 0 AND charged <= reserved), prompt_tokens INTEGER, completion_tokens INTEGER,
    cached_tokens INTEGER,
    PRIMARY KEY (account, reference)
);
CREATE INDEX IF NOT EXISTS requests_pending ON requests(expires) WHERE charged IS NULL;
CREATE INDEX IF NOT EXISTS requests_run ON requests(account, run);
CREATE INDEX IF NOT EXISTS requests_history ON requests(account, at DESC);
"""


class AdmissionError(ValueError):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code = status, code


def database_path() -> Path:
    value = os.environ.get("RUOJING_CLOUD_DB")
    if not value:
        raise ValueError("请设置 RUOJING_CLOUD_DB 指向云模型账本文件")
    return Path(value).expanduser().resolve()


def _password(login: Login, salt: bytes) -> bytes:
    return hashlib.scrypt(login.password.get_secret_value().encode(), salt=salt, n=2**14, r=8, p=1)


def _digest(token: str) -> bytes:
    return hashlib.sha256(token.encode("utf-8")).digest()


class Ledger:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        with self._db() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(SCHEMA)

    @contextmanager
    def _db(self, *, write=False):
        with closing(sqlite3.connect(self.path, timeout=5)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            if write:
                db.execute("BEGIN IMMEDIATE")
            yield db

    def create_account(self, login: Login):
        salt = secrets.token_bytes(16)
        derived = _password(login, salt)
        with self._db(write=True) as db:
            row = db.execute("INSERT INTO accounts(username,salt,password_hash) VALUES(?,?,?) ON CONFLICT DO NOTHING",
                             (login.username.lower(), salt, derived))
            if not row.rowcount:
                raise ValueError("该账号已存在")

    def sign_in(self, login: Login) -> tuple[int, str] | None:
        with self._db() as db:
            account = db.execute("SELECT * FROM accounts WHERE username=?", (login.username.lower(),)).fetchone()
        derived = _password(login, account["salt"] if account else bytes(16))
        if not account or not hmac.compare_digest(derived, account["password_hash"]):
            return None
        now, token = int(time.time()), secrets.token_urlsafe(32)
        with self._db(write=True) as db:
            db.execute("DELETE FROM sessions WHERE expires<=?", (now,))
            db.execute("INSERT INTO sessions VALUES(?,?,?)", (_digest(token), account["id"], now + SESSION_SECONDS))
        return account["id"], token

    def authenticate(self, token: str) -> int | None:
        with self._db() as db:
            row = db.execute("SELECT account FROM sessions WHERE digest=? AND expires>?",
                             (_digest(token), int(time.time()))).fetchone()
            return row["account"] if row else None

    def save_media_task(self, account: int, task: str):
        with self._db(write=True) as db:
            db.execute("INSERT INTO media_tasks(task,account) VALUES(?,?)", (task, account))

    def media_account_ids(self, names) -> set[int]:
        allowed = {name.strip().lower() for name in names if name.strip()}
        if not allowed:
            return set()
        placeholders = ",".join("?" for _ in allowed)
        with self._db() as db:
            rows = db.execute(f"SELECT id FROM accounts WHERE username IN ({placeholders})", tuple(allowed))
            return {row["id"] for row in rows}

    def owns_media_task(self, account: int, task: str) -> bool:
        with self._db() as db:
            return db.execute("SELECT 1 FROM media_tasks WHERE task=? AND account=?", (task, account)).fetchone() is not None

    def sign_out(self, token: str):
        with self._db(write=True) as db:
            db.execute("DELETE FROM sessions WHERE digest=?", (_digest(token),))

    def grant(self, username: str, points: int, reference: str) -> bool:
        if not 0 < points <= 1_000_000_000 or not valid_reference(reference) or reference.startswith("alipay-"):
            raise ValueError("积分须为 1–1000000000 的整数，入账编号须为 1–100 个字母、数字、下划线或短横线")
        with self._db(write=True) as db:
            account = db.execute("SELECT id FROM accounts WHERE username=?", (username.lower(),)).fetchone()
            if not account:
                raise ValueError("未找到该账号")
            identity = account["id"]
            existing = db.execute("SELECT account, points FROM credits WHERE reference=?", (reference,)).fetchone()
            if existing:
                if (existing["account"], existing["points"]) != (identity, points):
                    raise ValueError("该入账编号已用于其他记录")
                return False
            db.execute("INSERT INTO credits VALUES(?,?,?,?)", (reference, identity, points, int(time.time())))
            db.execute("UPDATE accounts SET available=available+? WHERE id=?", (points, identity))
            return True

    @staticmethod
    def _recover(db, now: int):
        expired = db.execute("SELECT account, reference, reserved FROM requests WHERE charged IS NULL AND expires<=?",
                             (now,)).fetchall()
        for row in expired:
            db.execute("UPDATE accounts SET available=available+? WHERE id=?", (row["reserved"], row["account"]))
            db.execute("UPDATE requests SET charged=0, at=? WHERE account=? AND reference=?",
                       (now, row["account"], row["reference"]))

    def reserve(self, account: int, reference: str, run: str, offer: ModelOffer, points: int, lease: int):
        now = int(time.time())
        with self._db(write=True) as db:
            self._recover(db, now)
            if db.execute("SELECT 1 FROM requests WHERE account=? AND reference=?", (account, reference)).fetchone():
                raise AdmissionError(409, "cloud_request_duplicate", "这次模型请求已受理，可在积分明细查看结算结果")
            spent = db.execute("SELECT coalesce(sum(coalesce(charged,reserved)),0) FROM requests WHERE account=? AND run=?",
                               (account, run)).fetchone()[0]
            if spent + points > offer.run_limit_points:
                raise AdmissionError(402, "cloud_run_limit", "本次任务已达到云模型积分上限，请缩小任务范围后另开任务")
            pending, own = db.execute("SELECT count(*), coalesce(sum(account=?),0) FROM requests WHERE charged IS NULL",
                                      (account,)).fetchone()
            if own >= 4 or pending >= 32:
                raise AdmissionError(429, "cloud_model_busy", "云模型并发已满，请等待进行中的调用结束")
            if not db.execute("UPDATE accounts SET available=available-? WHERE id=? AND available>=?",
                              (points, account, points)).rowcount:
                raise AdmissionError(402, "cloud_insufficient_points", "云模型可用积分不足，可查看余额或补充积分后继续")
            db.execute("INSERT INTO requests(account,reference,run,model,reserved,expires,at) VALUES(?,?,?,?,?,?,?)",
                       (account, reference, run, offer.model, points, now + lease, now))

    def settle(self, account: int, reference: str, offer: ModelOffer, usage: tuple[int, int, int] | None) -> bool:
        with self._db(write=True) as db:
            row = db.execute("SELECT reserved FROM requests WHERE account=? AND reference=? AND charged IS NULL",
                             (account, reference)).fetchone()
            if not row:
                return False
            reserved = row["reserved"]
            prompt, completion, cached = usage if usage is not None else (None, None, None)
            charged = min(reserved, offer.quote(*usage)) if usage is not None else 0
            db.execute("UPDATE accounts SET available=available+? WHERE id=?", (reserved - charged, account))
            db.execute("""UPDATE requests SET charged=?,prompt_tokens=?,completion_tokens=?,cached_tokens=?,at=?
                          WHERE account=? AND reference=?""",
                       (charged, prompt, completion, cached, int(time.time()), account, reference))
            return True

    def wallet(self, account: int, offer: ModelOffer) -> Wallet:
        with self._db(write=True) as db:
            self._recover(db, int(time.time()))
            user = db.execute("SELECT username, available FROM accounts WHERE id=?", (account,)).fetchone()
            reserved = db.execute("SELECT coalesce(sum(reserved),0) FROM requests WHERE account=? AND charged IS NULL",
                                  (account,)).fetchone()[0]
            entries = db.execute("""
                SELECT reference, 'credit' AS kind, points, at, NULL AS model, NULL AS run,
                    NULL AS prompt_tokens, NULL AS completion_tokens, NULL AS cached_tokens
                FROM credits WHERE account=?
                UNION ALL
                SELECT reference, 'model', -charged, at, model, run, prompt_tokens, completion_tokens, cached_tokens
                FROM requests WHERE account=? AND charged IS NOT NULL
                ORDER BY at DESC, kind DESC, reference DESC LIMIT 30
            """, (account, account))
            runs = db.execute("""
                SELECT run, count(*) AS calls, sum(charged) AS spent, max(at) AS at FROM requests
                WHERE account=? AND charged IS NOT NULL AND run!=reference
                GROUP BY run ORDER BY at DESC LIMIT 12
            """, (account,)).fetchall()
            return Wallet(**offer.model_dump(), **dict(user), reserved=reserved,
                          entries=[dict(row) for row in entries], runs=[dict(row) for row in runs])

    def run_charges(self, account: int, run: str, offset: int, limit: int) -> RunCharges:
        with self._db() as db:
            db.execute("BEGIN")
            totals = db.execute("""SELECT count(*) AS calls, coalesce(sum(charged),0) AS spent FROM requests
                                   WHERE account=? AND run=? AND charged IS NOT NULL""", (account, run)).fetchone()
            entries = db.execute("""SELECT reference, 'model' AS kind, -charged AS points, at, model, run,
                                        prompt_tokens, completion_tokens, cached_tokens FROM requests
                                    WHERE account=? AND run=? AND charged IS NOT NULL
                                    ORDER BY at DESC, reference DESC LIMIT ? OFFSET ?""", (account, run, limit, offset))
            return RunCharges(**dict(totals), entries=[dict(row) for row in entries])
