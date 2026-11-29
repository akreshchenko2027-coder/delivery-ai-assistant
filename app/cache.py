import hashlib
import json
import time
from dataclasses import dataclass
from typing import Any, Dict, Optional
from app.settings import settings


@dataclass
class CacheEntry:
    value: Dict[str, Any]
    expires_at: float
    owner_id: str
    order_id: Optional[str] = None


class OrderCache:
    def __init__(self, ttl_s: int = None, max_size: int = None):
        self.ttl_s = ttl_s or settings.cache_ttl_s
        self.max_size = max_size or settings.cache_max_size
        self._store: Dict[str, CacheEntry] = {}

    @staticmethod
    def build_key(
        text: str,
        model: str = None,
        prompt_version: str = None,
        schema_version: str = None,
        temperature: float = 0.0,
        owner_id: str = "default",
    ) -> str:
        normalized = " ".join(text.strip().lower().split())
        payload = {
            "model": model or settings.llm_model,
            "prompt_version": prompt_version or settings.prompt_version,
            "schema_version": schema_version or settings.schema_version,
            "text": normalized,
            "temperature": temperature,
            "owner_id": owner_id,
        }
        raw = json.dumps(payload, sort_keys=True, ensure_ascii=False)
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def get(self, key: str) -> Optional[Dict[str, Any]]:
        if not settings.cache_enabled:
            return None
        entry = self._store.get(key)
        if not entry:
            return None
        if time.monotonic() > entry.expires_at:
            self._store.pop(key, None)
            return None
        return entry.value

    def set(self, key: str, value: Dict[str, Any], owner_id: str = "default", order_id: Optional[str] = None) -> None:
        if not settings.cache_enabled:
            return
        if len(self._store) >= self.max_size:
            oldest_key = next(iter(self._store))
            self._store.pop(oldest_key, None)
        self._store[key] = CacheEntry(
            value=value,
            expires_at=time.monotonic() + self.ttl_s,
            owner_id=owner_id,
            order_id=order_id,
        )

    def invalidate_by_order_id(self, order_id: str) -> int:
        to_delete = [k for k, v in self._store.items() if v.order_id == order_id]
        for k in to_delete:
            self._store.pop(k, None)
        return len(to_delete)

    def clear(self) -> None:
        self._store.clear()


order_cache = OrderCache()
