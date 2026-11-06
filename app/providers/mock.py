import asyncio
from app.providers.base import BaseLLMProvider
from app.models import StructuredOrderOutput, OrderItem
from app.telemetry import logger

class ProviderException(Exception):
    def __init__(self, kind: str, message: str, retryable: bool = False):
        self.kind = kind
        self.message = message
        self.retryable = retryable

class MockLLMProvider(BaseLLMProvider):
    def __init__(self, delay_ms: int = 0, failure_kind: str = "none"):
        self.delay_ms = delay_ms
        self.failure_kind = failure_kind

    async def extract_order_data(self, prompt_text: str) -> StructuredOrderOutput:
        logger.info(f"[MockProvider] Отримано вхідний текст завдовжки {len(prompt_text)} симв.")
        
        if self.delay_ms > 0:
            await asyncio.sleep(self.delay_ms / 1000.0)

        if self.failure_kind == "timeout":
            raise ProviderException("timeout", "Провайдер не відповів за відведений час", retryable=True)
        elif self.failure_kind == "rate_limit":
            raise ProviderException("rate_limit", "Перевищено ліміт запитів (429)", retryable=True)
        elif self.failure_kind == "unavailable":
            raise ProviderException("provider_unavailable", "ШІ Сервіс тимчасово недоступний", retryable=True)
        elif self.failure_kind == "invalid_json":
            raise ProviderException("invalid_json", "Згенеровано невалідну JSON-структуру", retryable=False)

        if "невалідний" in prompt_text.lower() or "години" in prompt_text.lower():
            return StructuredOrderOutput(address="", is_valid_order=False)

        return StructuredOrderOutput(
            address="Соборна 12, кв 45",
            customer_name="Влад",
            phone="0971234567",
            items=[
                OrderItem(raw_name="піца маргарита", count=2, price_per_item=150.0),
                OrderItem(raw_name="кола 0.5", count=1, price_per_item=45.0)
            ],
            payment_method="cash",
            cash_change_from=500.0,
            is_valid_order=True
        )
