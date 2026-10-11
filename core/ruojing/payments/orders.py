"""Durable, transactional orders. No browser-supplied price or payment status is trusted."""
import hashlib
import secrets
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

from .alipay import PaymentError, cents


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


class Orders:
    def __init__(self, directory: Path, product: dict, config):
        directory.mkdir(parents=True, exist_ok=True)
        self.product, self.config = product, config
        scope = digest('|'.join((config.mode, config.app_id, config.seller_id, product['id'])))[:24]
        self.path = directory / f'orders-{scope}.sqlite3'
        with self.connect() as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS buyers (id TEXT PRIMARY KEY, recovery TEXT UNIQUE);
                CREATE TABLE IF NOT EXISTS sessions (token TEXT PRIMARY KEY, buyer TEXT NOT NULL, expires REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS orders (
                    id TEXT PRIMARY KEY, buyer TEXT NOT NULL, title TEXT NOT NULL, price_cents INTEGER NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending', trade_no TEXT UNIQUE, created REAL NOT NULL,
                    updated REAL NOT NULL, last_query REAL NOT NULL DEFAULT 0);
                CREATE UNIQUE INDEX IF NOT EXISTS one_pending ON orders(buyer) WHERE status = 'pending';
                CREATE INDEX IF NOT EXISTS buyer_orders ON orders(buyer, created);
            ''')

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=15)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def buyer(self, token: str) -> str | None:
        with self.connect() as db:
            row = db.execute('SELECT buyer FROM sessions WHERE token=? AND expires>?',
                             (digest(token), time.time())).fetchone()
            return row['buyer'] if row else None

    def session(self, buyer=None):
        token = secrets.token_urlsafe(32)
        with self.connect() as db:
            if buyer is None:
                buyer = secrets.token_hex(16)
                db.execute('INSERT INTO buyers(id) VALUES (?)', (buyer,))
            db.execute('INSERT INTO sessions VALUES (?,?,?)', (digest(token), buyer, time.time() + 31536000))
        return buyer, token

    def recovery(self, buyer):
        code = secrets.token_urlsafe(24)
        with self.connect() as db:
            db.execute('UPDATE buyers SET recovery=? WHERE id=?', (digest(code), buyer))
        return code

    def restore(self, code):
        with self.connect() as db:
            row = db.execute('SELECT id FROM buyers WHERE recovery=?', (digest(code),)).fetchone()
        if not row:
            raise PaymentError('恢复码无效，请核对字符或联系创作者')
        return self.session(row['id'])

    def latest(self, buyer):
        with self.connect() as db:
            row = db.execute("SELECT * FROM orders WHERE buyer=? ORDER BY (status='paid') DESC, created DESC LIMIT 1",
                             (buyer,)).fetchone()
            return dict(row) if row else None

    def checkout(self, buyer):
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute("SELECT * FROM orders WHERE buyer=? AND status IN ('pending','paid') ORDER BY (status='paid') DESC LIMIT 1",
                             (buyer,)).fetchone()
            if row:
                return dict(row), False
            oid = 'RJ' + secrets.token_hex(15)
            now = time.time()
            db.execute('INSERT INTO orders(id,buyer,title,price_cents,created,updated) VALUES (?,?,?,?,?,?)',
                       (oid, buyer, self.product['title'], self.product['price_cents'], now, now))
            return dict(db.execute('SELECT * FROM orders WHERE id=?', (oid,)).fetchone()), True

    def get(self, oid, buyer=None):
        with self.connect() as db:
            row = db.execute('SELECT * FROM orders WHERE id=?', (oid,)).fetchone()
        if not row or (buyer is not None and row['buyer'] != buyer):
            raise PaymentError('订单不存在')
        return dict(row)

    def claim_query(self, oid):
        now = time.time()
        with self.connect() as db:
            return db.execute('UPDATE orders SET last_query=? WHERE id=? AND last_query<?',
                              (now, oid, now - 5)).rowcount == 1

    def apply(self, result):
        """Called only after provider signature verification (or explicit local demo)."""
        status = result.get('trade_status')
        if status not in {'WAIT_BUYER_PAY', 'TRADE_SUCCESS', 'TRADE_FINISHED', 'TRADE_CLOSED'}:
            raise PaymentError('无法识别支付状态')
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT * FROM orders WHERE id=?', (result.get('out_trade_no'),)).fetchone()
            if not row or cents(result.get('total_amount')) != row['price_cents']:
                raise PaymentError('订单或支付金额不匹配')
            trade = result.get('trade_no')
            if not isinstance(trade, str) or not trade or len(trade) > 128 or (row['trade_no'] and row['trade_no'] != trade):
                raise PaymentError('支付宝交易号不匹配')
            # CLOSED is terminal, including full refunds. A delayed SUCCESS cannot reopen it.
            next_status = 'closed' if status == 'TRADE_CLOSED' or row['status'] == 'closed' else (
                'paid' if status in {'TRADE_SUCCESS', 'TRADE_FINISHED'} or row['status'] == 'paid' else 'pending')
            try:
                db.execute('UPDATE orders SET status=?,trade_no=?,updated=? WHERE id=?',
                           (next_status, trade, time.time(), row['id']))
            except sqlite3.IntegrityError:
                raise PaymentError('支付宝交易号已关联其他订单') from None

    def entitled(self, buyer):
        with self.connect() as db:
            return bool(db.execute("SELECT 1 FROM orders WHERE buyer=? AND status='paid'", (buyer,)).fetchone())


def public_order(order):
    return {key: order[key] for key in ('id', 'title', 'price_cents', 'status', 'created')} if order else None
