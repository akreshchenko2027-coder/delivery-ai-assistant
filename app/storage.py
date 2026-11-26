import sqlite3
import json
from typing import Optional, List, Dict, Any
from app.settings import settings


class Storage:
    def __init__(self, db_path: str = None):
        self.db_path = db_path or getattr(settings, "db_path", getattr(settings, "DB_PATH", "app_database.db"))
        self._init_db()

    def _init_db(self):
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS orders (
                    request_id TEXT PRIMARY KEY,
                    idempotency_key TEXT UNIQUE,
                    raw_text TEXT,
                    response_json TEXT,
                    original_json TEXT,
                    order_status TEXT DEFAULT 'awaiting_confirmation',
                    edited INTEGER DEFAULT 0,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            cols = [row[1] for row in conn.execute("PRAGMA table_info(orders)").fetchall()]
            if "idempotency_key" not in cols:
                conn.execute("ALTER TABLE orders ADD COLUMN idempotency_key TEXT")
            if "original_json" not in cols:
                conn.execute("ALTER TABLE orders ADD COLUMN original_json TEXT")
            if "order_status" not in cols:
                conn.execute("ALTER TABLE orders ADD COLUMN order_status TEXT DEFAULT 'awaiting_confirmation'")
            if "edited" not in cols:
                conn.execute("ALTER TABLE orders ADD COLUMN edited INTEGER DEFAULT 0")
            conn.commit()

    def is_healthy(self) -> bool:
        try:
            with sqlite3.connect(self.db_path) as conn:
                conn.execute("SELECT 1")
            return True
        except Exception:
            return False

    def get_by_idempotency_key(self, key: str) -> Optional[Dict[str, Any]]:
        if not key:
            return None
        with sqlite3.connect(self.db_path) as conn:
            row = conn.execute(
                "SELECT request_id, raw_text, response_json, order_status, edited FROM orders WHERE idempotency_key = ?",
                (key,)
            ).fetchone()
            if row:
                return {
                    "request_id": row[0],
                    "raw_text": row[1],
                    "data": json.loads(row[2]),
                    "order_status": row[3],
                    "edited": bool(row[4])
                }
        return None

    def save_order(self, request_id: str, raw_text: str, response_json: str, idempotency_key: Optional[str] = None):
        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                """INSERT OR REPLACE INTO orders 
                   (request_id, idempotency_key, raw_text, response_json, original_json, order_status, edited) 
                   VALUES (?, ?, ?, ?, ?, 'awaiting_confirmation', 0)""",
                (request_id, idempotency_key, raw_text, response_json, response_json)
            )
            conn.commit()

    def save_order_log(self, request_id: str, raw_text: str, response_json: str):
        self.save_order(request_id, raw_text, response_json)

    def get_order(self, request_id: str) -> Optional[Dict[str, Any]]:
        with sqlite3.connect(self.db_path) as conn:
            row = conn.execute(
                "SELECT request_id, raw_text, response_json, original_json, order_status, edited FROM orders WHERE request_id = ?",
                (request_id,)
            ).fetchone()
            if row:
                return {
                    "request_id": row[0],
                    "raw_text": row[1],
                    "data": json.loads(row[2]),
                    "original_data": json.loads(row[3]) if row[3] else None,
                    "order_status": row[4],
                    "edited": bool(row[5])
                }
        return None

    def update_order(self, request_id: str, response_json: str) -> Optional[Dict[str, Any]]:
        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                "UPDATE orders SET response_json = ?, edited = 1 WHERE request_id = ?",
                (response_json, request_id)
            )
            conn.commit()
        return self.get_order(request_id)

    def confirm_order(self, request_id: str) -> Optional[Dict[str, Any]]:
        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                "UPDATE orders SET order_status = 'confirmed' WHERE request_id = ?",
                (request_id,)
            )
            conn.commit()
        return self.get_order(request_id)

    def list_orders(self, limit: int = 10) -> List[Dict[str, Any]]:
        with sqlite3.connect(self.db_path) as conn:
            rows = conn.execute(
                "SELECT request_id, raw_text, response_json, order_status, edited, created_at FROM orders ORDER BY created_at DESC LIMIT ?",
                (limit,)
            ).fetchall()
            return [
                {
                    "request_id": r[0],
                    "raw_text": r[1],
                    "data": json.loads(r[2]),
                    "order_status": r[3],
                    "edited": bool(r[4]),
                    "created_at": r[5]
                }
                for r in rows
            ]


storage = Storage()