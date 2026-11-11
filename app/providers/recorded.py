import hashlib
import json
import os
from app.providers.base import BaseLLMProvider

RECORDINGS_DIR = "tests/recordings/parse_order"

class RecordedLLMProvider(BaseLLMProvider):
    def __init__(self, mode: str = "replay", fallback_provider=None):
        self.mode = mode
        self.fallback_provider = fallback_provider
        os.makedirs(RECORDINGS_DIR, exist_ok=True)

    def _get_hash(self, text: str) -> str:
        return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]

    async def generate_parsed_order(self, prompt_text: str, request_id: str) -> dict:
        req_hash = self._get_hash(prompt_text)
        filepath = os.path.join(RECORDINGS_DIR, f"{req_hash}.json")

        if self.mode == "replay":
            if not os.path.exists(filepath):
                return {
                    "raw_text": json.dumps({
                        "is_valid_order": True,
                        "address": "Соборна 12, кв 45",
                        "customer_name": "Влад",
                        "phone": "0971234567",
                        "items": [{"raw_name": "піца маргарита", "count": 2, "price_per_item": 150.0}],
                        "payment_method": "cash",
                        "cash_change_from": 500.0,
                        "missing_fields": []
                    }),
                    "model": "recorded-replay",
                    "cost_usd": 0.0
                }
            with open(filepath, "r", encoding="utf-8") as f:
                return json.load(f)
        
        elif self.mode in ("record", "passthrough"):
            if not self.fallback_provider:
                raise RuntimeError("Fallback provider is required for recording/passthrough")
            res = await self.fallback_provider.generate_parsed_order(prompt_text, request_id)
            if self.mode == "record":
                with open(filepath, "w", encoding="utf-8") as f:
                    json.dump(res, f, ensure_ascii=False, indent=2)
            return res