import sqlite3
from app.settings import settings

class Storage:
    def __init__(self, db_path: str = None):
        self.db_path = db_path or settings.DB_PATH
        self._init_db()

    def _init_db(self):
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS orders (
                    request_id TEXT PRIMARY KEY,
                    raw_text TEXT,
                    response_json TEXT,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            conn.commit()

    def is_healthy(self) -> bool:
        try:
            with sqlite3.connect(self.db_path) as conn:
                conn.execute("SELECT 1")
            return True
        except Exception:
            return False

    def save_order(self, request_id: str, raw_text: str, response_json: str):
        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                "INSERT OR REPLACE INTO orders (request_id, raw_text, response_json) VALUES (?, ?, ?)",
                (request_id, raw_text, response_json)
            )
            conn.commit()

    def save_order_log(self, request_id: str, raw_text: str, response_json: str):
        self.save_order(request_id, raw_text, response_json)

storage = Storage()