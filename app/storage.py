import sqlite3
from app.settings import settings
from app.telemetry import logger

class Storage:
    def __init__(self, db_path: str = None):
        self.db_path = db_path or settings.db_path
        self._init_db()

    def _init_db(self):
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS orders_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    request_id TEXT NOT NULL,
                    raw_text TEXT NOT NULL,
                    address TEXT,
                    total_price REAL,
                    created_at DATETIME DEFAULT CURRENT_TIMESTAMP
                )
            """)
            conn.commit()

    def save_order(self, request_id: str, raw_text: str, address: str, total_price: float):
        logger.info(f"[Storage] Збереження запису {request_id} у базу SQLite ({self.db_path})")
        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                "INSERT INTO orders_log (request_id, raw_text, address, total_price) VALUES (?, ?, ?, ?)",
                (request_id, raw_text, address, total_price)
            )
            conn.commit()

    def is_healthy(self) -> bool:
        try:
            with sqlite3.connect(self.db_path) as conn:
                conn.execute("SELECT 1")
            return True
        except Exception:
            return False

storage = Storage()
