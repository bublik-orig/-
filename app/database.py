import sqlite3
from contextlib import contextmanager
from datetime import datetime
from typing import Any, Dict, List, Optional

from app.config import AUCTION_FEE, DB_PATH, DEFAULT_REGION, DEFAULT_WATCHLIST


@contextmanager
def get_conn():
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db():
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute("""
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS watchlist (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                item_id TEXT UNIQUE NOT NULL,
                name TEXT NOT NULL,
                target_margin_pct REAL NOT NULL DEFAULT 12.0,
                max_buy_limit INTEGER NOT NULL DEFAULT 5000000,
                min_liquidity REAL NOT NULL DEFAULT 1.0,
                enabled INTEGER NOT NULL DEFAULT 1,
                fair_price INTEGER DEFAULT 0,
                min_lot_price INTEGER DEFAULT 0,
                max_buy_price INTEGER DEFAULT 0,
                sales_per_day REAL DEFAULT 0.0,
                expected_profit INTEGER DEFAULT 0,
                roi_pct REAL DEFAULT 0.0,
                active_lots_count INTEGER DEFAULT 0,
                status TEXT DEFAULT 'UNKNOWN',
                updated_at TEXT
            )
        """)
        for col, col_type in [
            ("expected_profit", "INTEGER DEFAULT 0"),
            ("roi_pct", "REAL DEFAULT 0.0"),
            ("active_lots_count", "INTEGER DEFAULT 0"),
        ]:
            try:
                cur.execute(f"ALTER TABLE watchlist ADD COLUMN {col} {col_type}")
            except sqlite3.OperationalError:
                pass
        cur.execute("""
            CREATE TABLE IF NOT EXISTS portfolio (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                item_id TEXT NOT NULL,
                item_name TEXT NOT NULL,
                buy_price INTEGER NOT NULL,
                target_sell_price INTEGER NOT NULL,
                sold_price INTEGER,
                profit INTEGER DEFAULT 0,
                status TEXT NOT NULL DEFAULT 'BOUGHT',
                created_at TEXT NOT NULL
            )
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS bot_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                level TEXT NOT NULL,
                message TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
        """)
        # Кэш истории продаж (SPEC 2.3): item_id, price (за 1 шт.), amount, recorded_at
        cur.execute("""
            CREATE TABLE IF NOT EXISTS price_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                item_id TEXT NOT NULL,
                region TEXT NOT NULL DEFAULT 'RU',
                price INTEGER NOT NULL,
                amount INTEGER NOT NULL DEFAULT 1,
                recorded_at TEXT NOT NULL
            )
        """)
        cur.execute("CREATE INDEX IF NOT EXISTS idx_price_history_item ON price_history(item_id, recorded_at)")
        # Последний срез активных лотов с рассчитанным профитом
        cur.execute("""
            CREATE TABLE IF NOT EXISTS active_lots (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                item_id TEXT NOT NULL,
                region TEXT NOT NULL DEFAULT 'RU',
                amount INTEGER NOT NULL DEFAULT 1,
                buyout_price INTEGER NOT NULL DEFAULT 0,
                start_price INTEGER NOT NULL DEFAULT 0,
                unit_price INTEGER NOT NULL DEFAULT 0,
                recorded_at TEXT NOT NULL
            )
        """)
        cur.execute("CREATE INDEX IF NOT EXISTS idx_active_lots_item ON active_lots(item_id, recorded_at)")

        cur.execute("""
            CREATE TABLE IF NOT EXISTS flip_actions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                action_key TEXT UNIQUE NOT NULL,
                action_type TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'PENDING',
                item_id TEXT NOT NULL,
                item_name TEXT NOT NULL,
                amount INTEGER NOT NULL DEFAULT 1,
                buy_price INTEGER NOT NULL DEFAULT 0,
                target_sell_price INTEGER NOT NULL DEFAULT 0,
                fair_price INTEGER NOT NULL DEFAULT 0,
                expected_profit INTEGER NOT NULL DEFAULT 0,
                roi_pct REAL NOT NULL DEFAULT 0.0,
                reason TEXT,
                source TEXT NOT NULL DEFAULT 'scan',
                portfolio_id INTEGER,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                resolved_at TEXT
            )
        """)
        cur.execute("CREATE INDEX IF NOT EXISTS idx_flip_actions_status ON flip_actions(status, action_type)")
        for col, col_type in [
            ("amount", "INTEGER NOT NULL DEFAULT 1"),
            ("listed_at", "TEXT"),
            ("sold_at", "TEXT"),
            ("updated_at", "TEXT"),
        ]:
            try:
                cur.execute(f"ALTER TABLE portfolio ADD COLUMN {col} {col_type}")
            except sqlite3.OperationalError:
                pass

        defaults = {
            "region": DEFAULT_REGION,
            "api_token": "",
            "client_id": "",
            "client_secret": "",
            "user_token": "",
            "use_demo": "true",
            "total_budget": "10000000",
            "max_deal_pct": "30",
            "bot_running": "false",
            "dry_run": "true",
            "scan_interval_sec": "30",
            "list_undercut_pct": "1.0",
        }
        for k, v in defaults.items():
            cur.execute("INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)", (k, v))

        cur.execute("SELECT COUNT(*) FROM watchlist")
        if cur.fetchone()[0] == 0:
            for item in DEFAULT_WATCHLIST:
                cur.execute(
                    "INSERT INTO watchlist (item_id, name, target_margin_pct, max_buy_limit) VALUES (?, ?, ?, ?)",
                    (item["item_id"], item["name"], item["target_margin_pct"], item["max_buy_limit"]),
                )


def get_settings() -> Dict[str, str]:
    with get_conn() as conn:
        rows = conn.execute("SELECT key, value FROM settings").fetchall()
        return {r["key"]: r["value"] for r in rows}


def update_setting(key: str, value: str):
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, str(value)),
        )


def add_log(level: str, message: str):
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with get_conn() as conn:
        conn.execute("INSERT INTO bot_logs (level, message, created_at) VALUES (?, ?, ?)", (level, message, now))
        conn.execute("DELETE FROM bot_logs WHERE id NOT IN (SELECT id FROM bot_logs ORDER BY id DESC LIMIT 200)")


def get_logs(limit: int = 50) -> List[Dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM bot_logs ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]


def get_watchlist() -> List[Dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM watchlist ORDER BY id ASC").fetchall()
        return [dict(r) for r in rows]


def add_watchlist_item(item_id: str, name: str, target_margin_pct: float, max_buy_limit: int):
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO watchlist (item_id, name, target_margin_pct, max_buy_limit)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(item_id) DO UPDATE SET
                name=excluded.name,
                target_margin_pct=excluded.target_margin_pct,
                max_buy_limit=excluded.max_buy_limit
            """,
            (item_id.strip(), name.strip(), target_margin_pct, max_buy_limit),
        )


def delete_watchlist_item(item_id: str):
    with get_conn() as conn:
        conn.execute("DELETE FROM watchlist WHERE item_id = ?", (item_id,))


def update_watchlist_analysis(
    item_id: str,
    fair_price: int,
    min_lot_price: int,
    max_buy_price: int,
    sales_per_day: float,
    expected_profit: int,
    roi_pct: float,
    active_lots_count: int,
    status: str,
):
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with get_conn() as conn:
        conn.execute(
            """
            UPDATE watchlist
            SET fair_price = ?, min_lot_price = ?, max_buy_price = ?, sales_per_day = ?,
                expected_profit = ?, roi_pct = ?, active_lots_count = ?, status = ?, updated_at = ?
            WHERE item_id = ?
            """,
            (fair_price, min_lot_price, max_buy_price, sales_per_day, expected_profit, roi_pct, active_lots_count, status, now, item_id),
        )


def add_portfolio_entry(item_id: str, item_name: str, buy_price: int, target_sell_price: int, amount: int = 1):
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO portfolio (item_id, item_name, buy_price, target_sell_price, status, created_at, amount, updated_at)
            VALUES (?, ?, ?, ?, 'BOUGHT', ?, ?, ?)
            """,
            (item_id, item_name, int(buy_price), int(target_sell_price), now, max(1, int(amount)), now),
        )
        return int(cur.lastrowid)


def save_price_history(item_id: str, region: str, prices: List[int], amount: int = 1):
    """Сохраняет срез истории продаж (цена за 1 шт.) в кэш."""
    if not prices:
        return
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with get_conn() as conn:
        conn.executemany(
            "INSERT INTO price_history (item_id, region, price, amount, recorded_at) VALUES (?, ?, ?, ?, ?)",
            [(item_id, region, int(p), int(amount), now) for p in prices],
        )
        # Ограничиваем рост таблицы: храним последние 5000 записей на предмет
        conn.execute(
            "DELETE FROM price_history WHERE item_id = ? AND id NOT IN "
            "(SELECT id FROM price_history WHERE item_id = ? ORDER BY id DESC LIMIT 5000)",
            (item_id, item_id),
        )


def get_portfolio_totals() -> Dict[str, Any]:
    """Сумма вложенных средств и нереализованный профит."""
    with get_conn() as conn:
        row = conn.execute(
            """
            SELECT
                COALESCE(SUM(CASE WHEN status IN ('BOUGHT', 'LISTED') THEN buy_price * amount ELSE 0 END), 0) AS committed,
                COALESCE(SUM(CASE WHEN status = 'SOLD' THEN profit ELSE 0 END), 0) AS realized_profit,
                COALESCE(SUM(CASE WHEN status IN ('BOUGHT', 'LISTED') THEN 1 ELSE 0 END), 0) AS open_positions
            FROM portfolio
            """
        ).fetchone()
        return dict(row)


def add_flip_action(
    action_type: str,
    action_key: str,
    item_id: str,
    item_name: str,
    amount: int,
    buy_price: int,
    target_sell_price: int,
    fair_price: int,
    expected_profit: int,
    roi_pct: float,
    reason: str,
    source: str = "scan",
    portfolio_id: Optional[int] = None,
) -> Dict[str, Any]:
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT OR IGNORE INTO flip_actions (
                action_key, action_type, status, item_id, item_name, amount, buy_price,
                target_sell_price, fair_price, expected_profit, roi_pct, reason, source,
                portfolio_id, created_at, updated_at
            ) VALUES (?, ?, 'PENDING', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (action_key, action_type, item_id, item_name, max(1, int(amount)), int(buy_price), int(target_sell_price),
             int(fair_price), int(expected_profit), float(roi_pct), reason, source, portfolio_id, now, now),
        )
        created = cur.rowcount > 0
        row = conn.execute("SELECT * FROM flip_actions WHERE action_key = ?", (action_key,)).fetchone()
        result = dict(row)
        result["created"] = created
        return result


def get_flip_actions(status: Optional[str] = "PENDING", limit: int = 200) -> List[Dict[str, Any]]:
    with get_conn() as conn:
        if status and status.upper() != "ALL":
            rows = conn.execute(
                "SELECT * FROM flip_actions WHERE status = ? ORDER BY id DESC LIMIT ?",
                (status.upper(), limit),
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM flip_actions ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]


def get_flip_action(action_id: int) -> Optional[Dict[str, Any]]:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM flip_actions WHERE id = ?", (action_id,)).fetchone()
        return dict(row) if row else None


def resolve_flip_action(action_id: int, status: str, portfolio_id: Optional[int] = None) -> Optional[Dict[str, Any]]:
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with get_conn() as conn:
        conn.execute(
            """
            UPDATE flip_actions
            SET status = ?, portfolio_id = COALESCE(?, portfolio_id), updated_at = ?, resolved_at = ?
            WHERE id = ?
            """,
            (status.upper(), portfolio_id, now, now, action_id),
        )
        row = conn.execute("SELECT * FROM flip_actions WHERE id = ?", (action_id,)).fetchone()
        return dict(row) if row else None


def get_portfolio_entry(portfolio_id: int) -> Optional[Dict[str, Any]]:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM portfolio WHERE id = ?", (portfolio_id,)).fetchone()
        return dict(row) if row else None


def update_portfolio_status(
    portfolio_id: int,
    status: str,
    listed_price: Optional[int] = None,
    sold_price: Optional[int] = None,
) -> Optional[Dict[str, Any]]:
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM portfolio WHERE id = ?", (portfolio_id,)).fetchone()
        if not row:
            return None
        amount = int(row["amount"] or 1)
        buy_price = int(row["buy_price"])
        profit = row["profit"]
        sold_at = row["sold_at"]
        listed_at = row["listed_at"]
        target_sell_price = row["target_sell_price"]
        stored_sold_price = row["sold_price"] if "sold_price" in row.keys() else None
        if status.upper() == "LISTED":
            listed_at = now
            if listed_price is not None:
                target_sell_price = int(listed_price)
        elif status.upper() == "SOLD":
            sold_at = now
            if sold_price is not None:
                stored_sold_price = int(sold_price)
                profit = int(stored_sold_price * amount * (1 - AUCTION_FEE)) - buy_price * amount
        conn.execute(
            """
            UPDATE portfolio
            SET status = ?, target_sell_price = ?, sold_price = ?, profit = ?, listed_at = ?, sold_at = ?, updated_at = ?
            WHERE id = ?
            """,
            (status.upper(), target_sell_price, stored_sold_price, profit, listed_at, sold_at, now, portfolio_id),
        )
        row = conn.execute("SELECT * FROM portfolio WHERE id = ?", (portfolio_id,)).fetchone()
        return dict(row) if row else None


def get_price_history(item_id: str, limit: int = 200) -> List[Dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM price_history WHERE item_id = ? ORDER BY id DESC LIMIT ?",
            (item_id, limit),
        ).fetchall()
        return [dict(r) for r in rows]


def save_active_lots(item_id: str, region: str, lots: List[Dict[str, Any]]):
    """Сохраняет последний срез активных лотов."""
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with get_conn() as conn:
        conn.execute("DELETE FROM active_lots WHERE item_id = ? AND region = ?", (item_id, region))
        rows = []
        for lot in lots or []:
            amount = int(lot.get("amount") or 1)
            buyout = int(lot.get("buyoutPrice") or lot.get("startPrice") or 0)
            start = int(lot.get("startPrice") or 0)
            unit = int(buyout / amount) if amount > 0 else 0
            rows.append((item_id, region, amount, buyout, start, unit, now))
        if rows:
            conn.executemany(
                "INSERT INTO active_lots (item_id, region, amount, buyout_price, start_price, unit_price, recorded_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                rows,
            )


def get_portfolio() -> List[Dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM portfolio ORDER BY id DESC LIMIT 100").fetchall()
        return [dict(r) for r in rows]
