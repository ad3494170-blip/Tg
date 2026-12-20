from __future__ import annotations
import sqlite3
import threading
import time

from config import DB_PATH

_lock = threading.Lock()
_conn = sqlite3.connect(DB_PATH, check_same_thread=False)
_conn.row_factory = sqlite3.Row


def init():
    with _lock:
        _conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users(
                tg_id INTEGER PRIMARY KEY, username TEXT,
                balance INTEGER NOT NULL DEFAULT 0, created INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS deposits(
                order_id TEXT PRIMARY KEY, tg_id INTEGER NOT NULL, amount INTEGER NOT NULL,
                payable TEXT, status TEXT NOT NULL DEFAULT 'pending', checkout_url TEXT,
                chat_id INTEGER, message_id INTEGER, utr TEXT, created INTEGER NOT NULL);
            CREATE UNIQUE INDEX IF NOT EXISTS ux_deposits_utr ON deposits(utr) WHERE utr IS NOT NULL;
            CREATE TABLE IF NOT EXISTS ledger(
                id INTEGER PRIMARY KEY AUTOINCREMENT, tg_id INTEGER NOT NULL, delta INTEGER NOT NULL,
                note TEXT NOT NULL, created INTEGER NOT NULL);
            """
        )
        _conn.commit()


def upsert_user(tg_id: int, username):
    with _lock:
        _conn.execute(
            "INSERT INTO users(tg_id, username, created) VALUES(?,?,?) "
            "ON CONFLICT(tg_id) DO UPDATE SET username=excluded.username",
            (tg_id, username, int(time.time())),
        )
        _conn.commit()


def balance(tg_id: int) -> int:
    with _lock:
        r = _conn.execute("SELECT balance FROM users WHERE tg_id=?", (tg_id,)).fetchone()
    return r["balance"] if r else 0


def _adjust(tg_id: int, delta: int, note: str):
    _conn.execute("UPDATE users SET balance = balance + ? WHERE tg_id=?", (delta, tg_id))
    _conn.execute("INSERT INTO ledger(tg_id, delta, note, created) VALUES(?,?,?,?)",
                  (tg_id, delta, note, int(time.time())))


def add_deposit(order_id, tg_id, amount, payable, checkout_url, chat_id, message_id):
    with _lock:
        _conn.execute(
            "INSERT INTO deposits(order_id, tg_id, amount, payable, checkout_url, chat_id, message_id, created) "
            "VALUES(?,?,?,?,?,?,?,?)",
            (order_id, tg_id, amount, payable, checkout_url, chat_id, message_id, int(time.time())),
        )
        _conn.commit()


def pending_deposits():
    with _lock:
        return _conn.execute("SELECT * FROM deposits WHERE status='pending'").fetchall()


def get_deposit(order_id: str):
    with _lock:
        return _conn.execute("SELECT * FROM deposits WHERE order_id=?", (order_id,)).fetchone()


def mark_deposit_paid(order_id: str, utr):
    """Credit exactly once. Returns the deposit row if this call credited, else None."""
    with _lock:
        try:
            cur = _conn.execute(
                "UPDATE deposits SET status='paid', utr=? WHERE order_id=? AND status='pending'",
                (utr, order_id))
            if cur.rowcount != 1:
                _conn.rollback()
                return None
            d = _conn.execute("SELECT * FROM deposits WHERE order_id=?", (order_id,)).fetchone()
            _adjust(d["tg_id"], d["amount"], f"Deposit {order_id}")
            _conn.commit()
            return d
        except sqlite3.IntegrityError:  # same UTR already used for another order
            _conn.rollback()
            _conn.execute("UPDATE deposits SET status='duplicate' WHERE order_id=? AND status='pending'", (order_id,))
            _conn.commit()
            return None


def mark_deposit(order_id: str, status: str):
    with _lock:
        _conn.execute("UPDATE deposits SET status=? WHERE order_id=? AND status='pending'", (status, order_id))
        _conn.commit()


def history(tg_id: int, limit: int = 10):
    with _lock:
        return _conn.execute(
            "SELECT delta, note, created FROM ledger WHERE tg_id=? ORDER BY id DESC LIMIT ?",
            (tg_id, limit)).fetchall()




def admin_credit(tg_id: int, delta: int, note: str):
    with _lock:
        _adjust(tg_id, delta, note)
        _conn.commit()


def stats():
    with _lock:
        u = _conn.execute("SELECT COUNT(*) c, COALESCE(SUM(balance),0) s FROM users").fetchone()
        d = _conn.execute("SELECT COALESCE(SUM(amount),0) s FROM deposits WHERE status='paid'").fetchone()
    return u["c"], u["s"], d["s"], 0


# ---------------------------------------------------------------- shop / admin
def init_extra():
    with _lock:
        _conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS products(
                id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, price INTEGER NOT NULL,
                days INTEGER NOT NULL, likes INTEGER NOT NULL DEFAULT 0,
                active INTEGER NOT NULL DEFAULT 1, created INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS orders(
                id INTEGER PRIMARY KEY AUTOINCREMENT, tg_id INTEGER NOT NULL, product_id INTEGER,
                name TEXT NOT NULL, price INTEGER NOT NULL, days INTEGER NOT NULL, likes INTEGER NOT NULL,
                ff_uid TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'active',
                days_done INTEGER NOT NULL DEFAULT 0, created INTEGER NOT NULL, last_sent INTEGER);
            """
        )
        for table in ("products", "orders"):
            cols = [r["name"] for r in _conn.execute(f"PRAGMA table_info({table})")]
            if "category" not in cols:
                _conn.execute(f"ALTER TABLE {table} ADD COLUMN category TEXT NOT NULL DEFAULT 'likes'")
        _conn.commit()


def init_all():
    init()
    init_extra()


def get_setting(key: str, default: str = "0") -> str:
    with _lock:
        r = _conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return r["value"] if r else default


def set_setting(key: str, value: str):
    with _lock:
        _conn.execute("INSERT INTO settings(key,value) VALUES(?,?) "
                      "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))
        _conn.commit()


def get_user(tg_id: int):
    with _lock:
        return _conn.execute("SELECT * FROM users WHERE tg_id=?", (tg_id,)).fetchone()


def user_ids():
    with _lock:
        return [r["tg_id"] for r in _conn.execute("SELECT tg_id FROM users").fetchall()]


def add_product(name: str, price: int, days: int, likes: int, category: str = "likes") -> int:
    with _lock:
        cur = _conn.execute("INSERT INTO products(name, price, days, likes, category, created) VALUES(?,?,?,?,?,?)",
                            (name, price, days, likes, category, int(time.time())))
        _conn.commit()
        return cur.lastrowid


def list_products(active_only: bool = True, category: str | None = None):
    cond, args = [], []
    if active_only:
        cond.append("active=1")
    if category:
        cond.append("category=?")
        args.append(category)
    q = "SELECT * FROM products" + (" WHERE " + " AND ".join(cond) if cond else "") + " ORDER BY price, id"
    with _lock:
        return _conn.execute(q, args).fetchall()


def get_product(pid: int):
    with _lock:
        return _conn.execute("SELECT * FROM products WHERE id=?", (pid,)).fetchone()


def update_product(pid: int, field: str, value):
    assert field in ("name", "price", "days", "likes", "active")
    with _lock:
        _conn.execute(f"UPDATE products SET {field}=? WHERE id=?", (value, pid))
        _conn.commit()


def delete_product(pid: int):
    with _lock:
        _conn.execute("DELETE FROM products WHERE id=?", (pid,))
        _conn.commit()


def buy_product(tg_id: int, pid: int, ff_uid: str):
    """Atomically charge wallet and create an order. Returns (status, order_row)."""
    with _lock:
        p = _conn.execute("SELECT * FROM products WHERE id=? AND active=1", (pid,)).fetchone()
        if not p:
            return "inactive", None
        u = _conn.execute("SELECT balance FROM users WHERE tg_id=?", (tg_id,)).fetchone()
        if not u or u["balance"] < p["price"]:
            return "nobalance", None
        _adjust(tg_id, -p["price"], f"Purchase: {p['name']}")
        cur = _conn.execute(
            "INSERT INTO orders(tg_id, product_id, name, price, days, likes, category, ff_uid, created) "
            "VALUES(?,?,?,?,?,?,?,?,?)",
            (tg_id, pid, p["name"], p["price"], p["days"], p["likes"], p["category"], ff_uid, int(time.time())))
        _conn.commit()
        return "ok", _conn.execute("SELECT * FROM orders WHERE id=?", (cur.lastrowid,)).fetchone()


def get_order(oid: int):
    with _lock:
        return _conn.execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone()


def user_orders(tg_id: int, limit: int = 10):
    with _lock:
        return _conn.execute("SELECT * FROM orders WHERE tg_id=? ORDER BY id DESC LIMIT ?",
                             (tg_id, limit)).fetchall()


def active_orders(limit: int = 20):
    with _lock:
        return _conn.execute("SELECT * FROM orders WHERE status='active' ORDER BY id LIMIT ?",
                             (limit,)).fetchall()


def advance_order(oid: int):
    """Admin marks one day's likes as sent. Returns updated row or None."""
    with _lock:
        o = _conn.execute("SELECT * FROM orders WHERE id=? AND status='active'", (oid,)).fetchone()
        if not o:
            return None
        done = o["days_done"] + 1
        status = "completed" if done >= o["days"] else "active"
        _conn.execute("UPDATE orders SET days_done=?, status=?, last_sent=? WHERE id=?",
                      (done, status, int(time.time()), oid))
        _conn.commit()
        return _conn.execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone()


def refund_amount(o) -> int:
    return o["price"] * (o["days"] - o["days_done"]) // o["days"]


def cancel_order(oid: int):
    """Cancel an active order and refund the unused days. Returns (order, refund) or None."""
    with _lock:
        o = _conn.execute("SELECT * FROM orders WHERE id=? AND status='active'", (oid,)).fetchone()
        if not o:
            return None
        refund = refund_amount(o)
        _conn.execute("UPDATE orders SET status='cancelled' WHERE id=?", (oid,))
        if refund > 0:
            _adjust(o["tg_id"], refund, f"Refund order #{oid}")
        _conn.commit()
        return o, refund



def adjust_wallet(tg_id: int, delta: int, note: str):
    """Add (+) or deduct (-) wallet money. Returns new balance, or None if user missing / would go negative."""
    with _lock:
        u = _conn.execute("SELECT balance FROM users WHERE tg_id=?", (tg_id,)).fetchone()
        if not u or u["balance"] + delta < 0:
            return None
        _adjust(tg_id, delta, note)
        _conn.commit()
        return u["balance"] + delta


def find_user(q: str):
    """Find a user by Telegram id or @username."""
    q = q.strip().lstrip("@")
    with _lock:
        if q.isdigit():
            return _conn.execute("SELECT * FROM users WHERE tg_id=?", (int(q),)).fetchone()
        return _conn.execute("SELECT * FROM users WHERE lower(username)=lower(?)", (q,)).fetchone()


def wallet_adjust(tg_id: int, delta: int, note: str):
    """Admin add (+) / deduct (-). Deductions never take the balance below zero.
    Returns the new balance, or None if a deduction exceeds the balance."""
    with _lock:
        r = _conn.execute("SELECT balance FROM users WHERE tg_id=?", (tg_id,)).fetchone()
        if not r or r["balance"] + delta < 0:
            return None
        _adjust(tg_id, delta, note)
        _conn.commit()
        return r["balance"] + delta
