import asyncio
import json
import random
from app.providers.base import BaseLLMProvider
from app.models import ParsedOrderLLM

class ProviderException(Exception):
    def __init__(self, kind: str, message: str, retryable: bool):
        self.kind = kind
        self.message = message
        self.retryable = retryable
        super().__init__(message)

class MockLLMProvider(BaseLLMProvider):
    def __init__(self, delay_ms: int = 0, failure_rate: float = 0.0, failure_kind: str = "none"):
        self.delay_ms = delay_ms
        self.failure_rate = failure_rate
        self.failure_kind = failure_kind

    async def generate_parsed_order(self, prompt_text: str, request_id: str) -> dict:
        if self.delay_ms > 0:
            await asyncio.sleep(self.delay_ms / 1000.0)

        if self.failure_kind == "unavailable":
            raise ProviderException("provider_unavailable", "Mock provider unavailable", True)
        elif self.failure_kind == "timeout":
            raise ProviderException("timeout", "Mock provider timeout", True)
        elif self.failure_kind == "rate_limit":
            raise ProviderException("rate_limit", "Mock provider rate limit", True)
        elif self.failure_kind == "auth":
            raise ProviderException("auth_error", "Mock provider auth error", False)

        if self.failure_rate > 0 and random.random() < self.failure_rate:
            raise ProviderException("provider_unavailable", "Mock provider random failure", True)

        has_phone = "0971234567" in prompt_text or "050" in prompt_text or "067" in prompt_text
        phone_val = "0971234567" if has_phone else None

        mock_data = {
            "is_valid_order": True,
            "address": "Соборна 12, кв 45",
            "customer_name": "Влад",
            "phone": phone_val,
            "items": [{"raw_name": "піца маргарита", "count": 2, "price_per_item": 172.5}],
            "payment_method": "cash",
            "cash_change_from": 500.0,
            "missing_fields": []
        }

        return {
            "raw_text": json.dumps(mock_data, ensure_ascii=False),
            "model": "mock",
            "prompt_tokens": 100,
            "completion_tokens": 50,
            "cost_usd": 0.0
        }

    async def generate(self, prompt_text: str, request_id: str) -> dict:
        return await self.generate_parsed_order(prompt_text, request_id)

    async def extract_order_data(self, text: str) -> ParsedOrderLLM:
        res = await self.generate_parsed_order(text, "req-mock")
        parsed_json = json.loads(res["raw_text"])
        return ParsedOrderLLM.model_validate(parsed_json)