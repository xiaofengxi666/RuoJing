"""Durable, transactional orders. No browser-supplied price or payment status is trusted."""
import hashlib
import secrets
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

from .alipay import ORDER_TTL, PaymentError, cents

# 退款、分账等事件的通知同样携带 TRADE_SUCCESS，出现这些字段时不是新的付款成功。
EVENT_MARKERS = ('out_biz_no', 'gmt_refund', 'refund_fee')


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


class OrderLedger:
    def __init__(self, path: Path, schema: str):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        with self.connect() as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS orders (
                    id TEXT PRIMARY KEY, buyer TEXT NOT NULL, title TEXT NOT NULL, price_cents INTEGER NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending', trade_no TEXT UNIQUE, created REAL NOT NULL,
                    updated REAL NOT NULL, last_query REAL NOT NULL DEFAULT 0);
                CREATE INDEX IF NOT EXISTS buyer_orders ON orders(buyer, created);
                CREATE TABLE IF NOT EXISTS refunds (
                    order_id TEXT NOT NULL, request TEXT NOT NULL, amount INTEGER NOT NULL,
                    status TEXT NOT NULL, created REAL NOT NULL, updated REAL NOT NULL,
                    PRIMARY KEY(order_id, request));
                CREATE TABLE IF NOT EXISTS notify_events (
                    notify_id TEXT NOT NULL, out_trade_no TEXT NOT NULL,
                    trade_no TEXT, trade_status TEXT, received REAL NOT NULL,
                    PRIMARY KEY(notify_id, out_trade_no));
            ''' + schema)

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=15)
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA foreign_keys=ON')
        try:
            with db:
                yield db
        finally:
            db.close()

    @staticmethod
    def expired(order) -> bool:
        return time.time() - order['created'] >= ORDER_TTL.total_seconds()

    @staticmethod
    def _insert_order(db, buyer, title, price_cents):
        oid = 'RJ' + secrets.token_hex(15)
        now = time.time()
        db.execute('INSERT INTO orders(id,buyer,title,price_cents,created,updated) VALUES (?,?,?,?,?,?)',
                   (oid, buyer, title, price_cents, now, now))
        return dict(db.execute('SELECT * FROM orders WHERE id=?', (oid,)).fetchone())

    def get(self, oid, buyer=None):
        with self.connect() as db:
            row = db.execute('SELECT * FROM orders WHERE id=?', (oid,)).fetchone()
        if not row or (buyer is not None and row['buyer'] != buyer):
            raise PaymentError('订单不存在')
        return dict(row)

    def claim_query(self, oid, min_interval=5):
        now = time.time()
        with self.connect() as db:
            return db.execute('UPDATE orders SET last_query=? WHERE id=? AND last_query<?',
                              (now, oid, now - min_interval)).rowcount == 1

    @staticmethod
    def _record_notify(db, result) -> bool:
        notify_id = (result.get('notify_id') or '').strip()
        if not notify_id:
            return True
        cursor = db.execute(
            'INSERT OR IGNORE INTO notify_events(notify_id, out_trade_no, trade_no, trade_status, received) VALUES (?,?,?,?,?)',
            (notify_id, result['out_trade_no'], result.get('trade_no'), result.get('trade_status'), time.time()),
        )
        return cursor.rowcount == 1

    def apply(self, result, *, notification=False):
        """Called only after provider signature verification (or explicit local demo)."""
        status = result.get('trade_status')
        if status not in {'WAIT_BUYER_PAY', 'TRADE_SUCCESS', 'TRADE_FINISHED', 'TRADE_CLOSED', 'NOT_CREATED'}:
            raise PaymentError('无法识别支付状态')
        if notification and (status == 'NOT_CREATED' or result.get('total_amount') is None):
            raise PaymentError('支付通知缺少金额或交易状态无效')
        paid_now = status in {'TRADE_SUCCESS', 'TRADE_FINISHED'} and not any(result.get(k) for k in EVENT_MARKERS)
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT * FROM orders WHERE id=?', (result.get('out_trade_no'),)).fetchone()
            if not row:
                raise PaymentError('订单或支付金额不匹配')
            if notification and not self._record_notify(db, result):
                return
            if status == 'NOT_CREATED':
                db.execute("UPDATE orders SET status='closed',updated=? WHERE id=? AND status='pending'", (time.time(), row['id']))
                return
            # Notifications always carry the amount; a close reply does not, and a closed trade stays closed.
            amount = result.get('total_amount')
            if (status != 'TRADE_CLOSED' and amount is None) or (amount is not None and cents(amount) != row['price_cents']):
                raise PaymentError('订单或支付金额不匹配')
            trade = result.get('trade_no') or (row['trade_no'] if status == 'TRADE_CLOSED' else None)
            if not isinstance(trade, str) or not trade or len(trade) > 128 or (row['trade_no'] and row['trade_no'] != trade):
                raise PaymentError('支付宝交易号不匹配')
            # CLOSED is terminal, including full refunds. A delayed SUCCESS cannot reopen it.
            next_status = 'closed' if status == 'TRADE_CLOSED' or row['status'] == 'closed' else (
                'paid' if paid_now or row['status'] == 'paid' else 'pending')
            try:
                db.execute('UPDATE orders SET status=?,trade_no=?,updated=? WHERE id=?',
                           (next_status, trade, time.time(), row['id']))
            except sqlite3.IntegrityError:
                raise PaymentError('支付宝交易号已关联其他订单') from None

    def plan_refund(self, oid, amount=None):
        """Reserve one refund request number. Retrying an unresolved amount reuses its number."""
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT * FROM orders WHERE id=?', (oid,)).fetchone()
            if not row or row['status'] != 'paid':
                raise PaymentError('仅已支付订单可以退款')
            done = db.execute("SELECT COALESCE(SUM(amount),0) FROM refunds WHERE order_id=? AND status='success'", (oid,)).fetchone()[0]
            pending = db.execute("SELECT * FROM refunds WHERE order_id=? AND status='pending' ORDER BY created DESC", (oid,)).fetchall()
            if pending:
                if amount is None or any(r['amount'] == amount for r in pending):
                    return dict(pending[0])
                raise PaymentError('有结果未确认的退款，请先用 refund-query 核实后再发起新的退款')
            amount = row['price_cents'] - done if amount is None else amount
            if isinstance(amount, bool) or not isinstance(amount, int) or amount <= 0 or amount > row['price_cents'] - done:
                raise PaymentError('退款金额无效，或超过该订单可退金额')
            request = 'RF' + secrets.token_hex(8)
            now = time.time()
            db.execute('INSERT INTO refunds VALUES (?,?,?,?,?,?)', (oid, request, amount, 'pending', now, now))
            return dict(db.execute('SELECT * FROM refunds WHERE order_id=? AND request=?', (oid, request)).fetchone())

    def refund(self, oid, request):
        with self.connect() as db:
            row = db.execute('SELECT * FROM refunds WHERE order_id=? AND request=?', (oid, request)).fetchone()
        if not row:
            raise PaymentError('退款单不存在')
        return dict(row)

    def refunds(self, oid):
        with self.connect() as db:
            return [dict(row) for row in db.execute('SELECT * FROM refunds WHERE order_id=? ORDER BY created', (oid,))]

    def settle_refund(self, oid, request, success):
        """Record a provider-confirmed refund result; a full refund revokes access at once."""
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT * FROM orders WHERE id=?', (oid,)).fetchone()
            if not row:
                raise PaymentError('订单不存在')
            db.execute("UPDATE refunds SET status=?,updated=? WHERE order_id=? AND request=? AND status='pending'",
                       ('success' if success else 'failed', time.time(), oid, request))
            done = db.execute("SELECT COALESCE(SUM(amount),0) FROM refunds WHERE order_id=? AND status='success'", (oid,)).fetchone()[0]
            if row['status'] == 'paid' and done >= row['price_cents']:
                db.execute("UPDATE orders SET status='closed',updated=? WHERE id=?", (time.time(), oid))


class Orders(OrderLedger):
    """Single-product storefront with its own buyer sessions and recovery codes."""

    def __init__(self, directory: Path, product: dict, config):
        self.product, self.config = product, config
        scope = digest('|'.join((config.mode, config.app_id, config.seller_id, product['id'])))[:24]
        super().__init__(directory / f'orders-{scope}.sqlite3', '''
            CREATE TABLE IF NOT EXISTS buyers (id TEXT PRIMARY KEY, recovery TEXT UNIQUE);
            CREATE TABLE IF NOT EXISTS sessions (token TEXT PRIMARY KEY, buyer TEXT NOT NULL, expires REAL NOT NULL);
            CREATE UNIQUE INDEX IF NOT EXISTS one_pending ON orders(buyer) WHERE status = 'pending';
        ''')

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

    def recent(self, limit=50):
        with self.connect() as db:
            return [dict(row) for row in db.execute('SELECT * FROM orders ORDER BY created DESC LIMIT ?', (limit,))]

    def checkout(self, buyer):
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute("SELECT * FROM orders WHERE buyer=? AND status IN ('pending','paid') ORDER BY (status='paid') DESC LIMIT 1",
                             (buyer,)).fetchone()
            if row:
                return dict(row), False
            return self._insert_order(db, buyer, self.product['title'], self.product['price_cents']), True

    def entitled(self, buyer):
        with self.connect() as db:
            return bool(db.execute("SELECT 1 FROM orders WHERE buyer=? AND status='paid'", (buyer,)).fetchone())


def public_order(order):
    return {key: order[key] for key in ('id', 'title', 'price_cents', 'status', 'created')} if order else None
