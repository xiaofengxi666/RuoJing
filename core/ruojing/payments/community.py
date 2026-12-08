"""Private release artifacts and the order ledger for one community site."""
import os
import secrets
import time
import zipfile
from pathlib import Path

from .alipay import Alipay, PayConfig, PaymentError
from .orders import OrderLedger, digest, public_order


MAX_BUNDLE_BYTES = 512 * 1024 * 1024
MAX_PRICE_CENTS = 999999
DOWNLOAD_SECONDS = 180
NOTIFY_PATH = '/community/play/pay/notify'

SCHEMA = '''
    CREATE TABLE IF NOT EXISTS products (
        id TEXT PRIMARY KEY, post_id TEXT NOT NULL, release_id TEXT NOT NULL,
        version TEXT NOT NULL, title TEXT NOT NULL, filename TEXT NOT NULL,
        size INTEGER NOT NULL, sha256 TEXT NOT NULL, price_cents INTEGER NOT NULL,
        state TEXT NOT NULL CHECK(state IN ('selling','stopped','archived')));
    CREATE UNIQUE INDEX IF NOT EXISTS current_product ON products(post_id) WHERE state != 'archived';
    CREATE TABLE IF NOT EXISTS sales (
        order_id TEXT PRIMARY KEY REFERENCES orders(id), product_id TEXT NOT NULL REFERENCES products(id),
        mode TEXT NOT NULL, merchant TEXT NOT NULL);
    CREATE INDEX IF NOT EXISTS sales_by_product ON sales(product_id);
    CREATE INDEX IF NOT EXISTS products_by_post ON products(post_id);
    CREATE TABLE IF NOT EXISTS download_grants (
        token TEXT PRIMARY KEY, order_id TEXT NOT NULL REFERENCES orders(id),
        session BLOB NOT NULL, expires REAL NOT NULL);
    CREATE INDEX IF NOT EXISTS download_expiration ON download_grants(expires);
'''

SALE_ROWS = '''SELECT o.*, s.mode, s.merchant, p.id AS product_id, p.post_id, p.release_id,
                      p.version, p.filename, p.size,
                      EXISTS(SELECT 1 FROM refunds r WHERE r.order_id=o.id AND r.status='pending') AS refund_pending,
                      EXISTS(SELECT 1 FROM refunds r WHERE r.order_id=o.id AND r.status='success') AS refunded
               FROM orders o JOIN sales s ON s.order_id=o.id JOIN products p ON p.id=s.product_id'''


def buyer_key(post_id, player_id):
    return f'{post_id}:{player_id}'


def validate_bundle(path: Path):
    try:
        with zipfile.ZipFile(path) as archive:
            if any(not entry.is_dir() and entry.file_size > 0 and entry.filename.lower().endswith('.exe')
                   for entry in archive.infolist()):
                return
    except (zipfile.BadZipFile, UnicodeError, OSError):
        pass
    raise PaymentError('请选择包含 Windows EXE 的 ZIP 文件')


class CommunityOrders(OrderLedger):
    def __init__(self, directory: Path):
        super().__init__(directory / 'orders.sqlite3', SCHEMA)
        self.bundles = directory / 'bundles'
        self.bundles.mkdir(exist_ok=True)

    def bundle(self, product_id):
        return self.bundles / (product_id + '.zip')

    def product(self, post_id):
        with self.connect() as db:
            row = db.execute("SELECT * FROM products WHERE post_id=? AND state!='archived'", (post_id,)).fetchone()
            return dict(row) if row else None

    def publish_product(self, staged, *, post_id, release, title, filename, size, sha256, price_cents):
        product_id = 'sku_' + secrets.token_hex(12)
        destination = self.bundle(product_id)
        moved = False
        try:
            with self.connect() as db:
                db.execute('BEGIN IMMEDIATE')
                current = db.execute("SELECT id FROM products WHERE post_id=? AND release_id=? AND sha256=? AND state!='archived'",
                                     (post_id, release['id'], sha256)).fetchone()
                if current:
                    existing = self.bundle(current['id'])
                    if not existing.is_file() or existing.stat().st_size != size:
                        staged.replace(existing)
                    db.execute("UPDATE products SET title=?, price_cents=?, state='selling' WHERE id=?",
                               (title, price_cents, current['id']))
                    return
                staged.rename(destination)
                moved = True
                db.execute("UPDATE products SET state='archived' WHERE post_id=? AND state!='archived'", (post_id,))
                db.execute("INSERT INTO products VALUES (?,?,?,?,?,?,?,?,?,'selling')",
                           (product_id, post_id, release['id'], release['version'], title, filename, size, sha256, price_cents))
        except Exception:
            if moved:
                destination.unlink(missing_ok=True)
            raise

    def set_selling(self, post_id, product_id, active):
        with self.connect() as db:
            result = db.execute("UPDATE products SET state=? WHERE post_id=? AND id=? AND state!='archived'",
                                ('selling' if active else 'stopped', post_id, product_id))
            if not result.rowcount:
                raise PaymentError('商品已更新，请刷新后重试')

    def blocks_withdrawal(self, post_id):
        with self.connect() as db:
            return bool(db.execute('''SELECT 1 FROM products WHERE post_id=? AND state='selling'
                UNION ALL
                SELECT 1 FROM products p JOIN sales s ON p.id=s.product_id JOIN orders o ON o.id=s.order_id
                    WHERE p.post_id=? AND o.status IN ('pending','paid') LIMIT 1''', (post_id, post_id)).fetchone())

    def prepare_checkout(self, post_id, player_id, product_id, expected_price, mode, merchant):
        buyer = buyer_key(post_id, player_id)
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            existing = db.execute(SALE_ROWS + " WHERE o.buyer=? AND s.product_id=? AND s.mode=?"
                                  " AND o.status IN ('pending','paid') ORDER BY o.status='paid' DESC LIMIT 1",
                                  (buyer, product_id, mode)).fetchone()
            if existing:
                return dict(existing)
            product = db.execute("SELECT * FROM products WHERE post_id=? AND id=? AND state='selling'",
                                 (post_id, product_id)).fetchone()
            if not product:
                raise PaymentError('商品已停售或更新，请刷新作品页')
            if product['price_cents'] != expected_price:
                raise PaymentError('售价已更新，请核对金额后购买')
            bundle = self.bundle(product_id)
            if not bundle.is_file() or bundle.stat().st_size != product['size']:
                raise PaymentError('完整版文件暂时无法下载，请联系创作者')
            order = self._insert_order(db, buyer, product['title'], product['price_cents'])
            db.execute('INSERT INTO sales VALUES (?,?,?,?)', (order['id'], product_id, mode, merchant))
            return dict(order, product_id=product_id, release_id=product['release_id'], version=product['version'],
                        filename=product['filename'], mode=mode, merchant=merchant, refund_pending=False, refunded=False)

    def sale(self, oid, post_id=None):
        with self.connect() as db:
            row = db.execute(SALE_ROWS + ' WHERE o.id=? AND (? IS NULL OR p.post_id=?)',
                             (oid, post_id, post_id)).fetchone()
            return dict(row) if row else None

    def purchases(self, post_id, player_id, mode):
        with self.connect() as db:
            return [dict(row) for row in db.execute(SALE_ROWS + ' WHERE o.buyer=? AND s.mode=? ORDER BY o.created DESC',
                                                    (buyer_key(post_id, player_id), mode))]

    def sales(self, post_id, offset):
        with self.connect() as db:
            return [dict(row) for row in db.execute(SALE_ROWS + ' WHERE p.post_id=? ORDER BY o.created DESC LIMIT 51 OFFSET ?',
                                                    (post_id, offset))]

    def grant_download(self, oid, session):
        token = secrets.token_urlsafe(32)
        now = time.time()
        with self.connect() as db:
            db.execute('DELETE FROM download_grants WHERE expires<=?', (now,))
            db.execute('INSERT INTO download_grants VALUES (?,?,?,?)',
                       (digest(token), oid, session, now + DOWNLOAD_SECONDS))
        return token

    def download_session(self, oid, token):
        if len(token) != 43 or not token.isascii():
            return None
        with self.connect() as db:
            row = db.execute('SELECT session FROM download_grants WHERE token=? AND order_id=? AND expires>?',
                             (digest(token), oid, time.time())).fetchone()
            return row['session'] if row else None


class CommunityPayments:
    def __init__(self, directory: Path):
        self.orders = CommunityOrders(directory)
        self.mode = os.getenv('RUOJING_COMMUNITY_PAY_MODE', '').strip() or 'disabled'
        self.issue = ''
        self.provider = None
        self.merchant = ''
        if self.mode == 'disabled':
            self.issue = '请在玩家站配置 Vibe Pay 收款'
            return
        if self.mode not in {'sandbox', 'production'}:
            self.issue = 'RUOJING_COMMUNITY_PAY_MODE 须为 sandbox 或 production'
            return
        try:
            public_url = os.getenv('RUOJING_COMMUNITY_PUBLIC_URL', '').strip()
            config = PayConfig.from_env(mode=self.mode, public_url=public_url,
                                        notify_url=os.getenv('RUOJING_COMMUNITY_NOTIFY_URL', ''))
        except (OSError, ValueError):
            self.issue = '无法读取玩家站收款配置，请检查沙箱配置或密钥文件'
            return
        self.provider = Alipay(config)
        self.issue = self.provider.issue.replace('独立商店的 HTTPS 根域名 RUOJING_PUBLIC_URL',
                                                 '玩家站根地址 RUOJING_COMMUNITY_PUBLIC_URL')
        self.merchant = digest('|'.join((config.mode, config.app_id, config.seller_id)))

    @property
    def ready(self):
        return bool(self.provider and self.provider.ready)

    @property
    def purchase_mode(self):
        return 'sandbox' if self.mode == 'sandbox' else 'production'

    def manages(self, order):
        return self.ready and order['merchant'] == self.merchant

    def order_view(self, order):
        return dict(public_order(order), product_id=order['product_id'], version=order['version'],
                    filename=order['filename'], mode=order['mode'], managed=self.manages(order),
                    refund_pending=bool(order['refund_pending']), refunded=bool(order['refunded']))

    async def query(self, order, *, close_unpaid=False):
        if order['status'] == 'closed' or (order['status'] == 'paid' and close_unpaid):
            return order
        if not self.orders.claim_query(order['id']):
            return self.orders.sale(order['id'])
        result = await self.provider.query(order)
        if result.get('trade_status') == 'NOT_CREATED':
            if order['status'] == 'pending' and self.orders.expired(order):
                self.orders.apply(dict(result, out_trade_no=order['id']))
        else:
            config = self.provider.config
            if result.get('out_trade_no') != order['id'] or any(
                key in result and result[key] != expected
                for key, expected in (('app_id', config.app_id), ('seller_id', config.seller_id))
            ):
                raise PaymentError('查单返回的订单、收款账户或应用不匹配')
            self.orders.apply(result)
            if close_unpaid and result.get('trade_status') == 'WAIT_BUYER_PAY':
                current = self.orders.sale(order['id'])
                if current['status'] == 'pending':
                    self.orders.apply(await self.provider.close(current))
        return self.orders.sale(order['id'])
