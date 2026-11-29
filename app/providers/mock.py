import asyncio
import random
import time
from typing import Optional
from app.providers.base import BaseLLMProvider, ProviderCallMeta
from app.models import StructuredOrderOutput, OrderItem
from app.settings import settings


class ProviderException(Exception):
    def __init__(
        self,
        kind: str,
        message: str,
        retryable: bool = False,
        retry_after_s: Optional[int] = None,
    ):
        super().__init__(message)
        self.kind = kind
        self.message = message
        self.retryable = retryable
        self.retry_after_s = retry_after_s


class MockLLMProvider(BaseLLMProvider):
    def __init__(
        self,
        delay_ms: Optional[int] = None,
        failure_kind: Optional[str] = None,
        failure_rate: Optional[float] = None,
        model_name: Optional[str] = None,
        provider_name: str = "mock",
    ):
        self.delay_ms = delay_ms
        self.failure_kind = failure_kind
        self.failure_rate = failure_rate
        self.model_name = model_name or settings.llm_model
        self.provider_name = provider_name

    async def extract_order_data(
        self,
        prompt_text: str,
        timeout_s: float = 6.0,
        connect_timeout_s: float = 2.0,
        stream_idle_timeout_s: float = 3.0,
    ) -> tuple[StructuredOrderOutput, ProviderCallMeta]:
        t0 = time.monotonic()
        delay = self.delay_ms if self.delay_ms is not None else settings.mock_delay_ms
        f_kind = self.failure_kind if self.failure_kind is not None else settings.mock_failure_kind
        f_rate = self.failure_rate if self.failure_rate is not None else settings.mock_failure_rate

        if delay > 0:
            sleep_s = delay / 1000.0
            if sleep_s > timeout_s:
                await asyncio.sleep(timeout_s)
                raise ProviderException("timeout", "Провайдер не відповів за відведений час", retryable=True)
            await asyncio.sleep(sleep_s)

        if f_kind == "none" and f_rate > 0 and random.random() < f_rate:
            f_kind = random.choice(["timeout", "rate_limit", "unavailable"])

        if f_kind == "timeout":
            raise ProviderException("timeout", "Провайдер не відповів за відведений час", retryable=True)
        if f_kind == "rate_limit":
            raise ProviderException("rate_limit", "Перевищено ліміт запитів провайдера (429)", retryable=True, retry_after_s=10)
        if f_kind == "unavailable":
            raise ProviderException("provider_unavailable", "АІ-сервіс тимчасово недоступний (503)", retryable=True, retry_after_s=15)
        if f_kind == "auth":
            raise ProviderException("auth", "Помилка автентифікації API-ключа (401)", retryable=False)
        if f_kind == "invalid_json":
            raise ProviderException("invalid_output", "Модель повернула невалідну JSON-структуру", retryable=True)
        if f_kind == "mid_stream":
            await asyncio.sleep(min(0.05, stream_idle_timeout_s))
            raise ProviderException("provider_unavailable", "Обрив потоку відповіді моделі посеред генерації", retryable=True)

        if "невалідний" in prompt_text.lower() or "години" in prompt_text.lower():
            out = StructuredOrderOutput(address="", is_valid_order=False)
        else:
            out = StructuredOrderOutput(
                address="Соборна 12, кв 45",
                customer_name="Влад",
                phone="0971234567",
                items=[
                    OrderItem(raw_name="піца маргарита", count=2, price_per_item=150.0),
                    OrderItem(raw_name="кола 0.5", count=1, price_per_item=45.0),
                ],
                payment_method="cash",
                cash_change_from=500.0,
                is_valid_order=True,
            )

        tokens_in = max(12, len(prompt_text) // 4)
        tokens_out = 68
        cost = round((tokens_in * 0.0000001) + (tokens_out * 0.0000004), 6)
        ttft = round((time.monotonic() - t0) * 1000, 2)
        meta = ProviderCallMeta(
            provider=self.provider_name,
            model=self.model_name,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            cost_usd=cost,
            cost_estimated=True,
            ttft_ms=ttft,
        )
        return out, meta

