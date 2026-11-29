import asyncio
import random
import re
import time
from dataclasses import dataclass
from typing import Optional
from app.settings import settings
from app.models import StructuredOrderOutput, OrderItem
from app.providers.base import BaseLLMProvider, ProviderCallMeta
from app.providers.mock import MockLLMProvider, ProviderException
from app.providers.real import RealLLMProvider
from app.reliability import (
    main_breaker,
    fallback_breaker,
    budget_tracker,
    llm_semaphore,
    CircuitBreaker,
)
from app.telemetry import log_stage_event


@dataclass
class GatewayResult:
    output: StructuredOrderOutput
    provider_kind: str
    provider: str
    model: str
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: float = 0.0
    fallback_used: bool = False


def rule_based_degraded_parse(text: str) -> StructuredOrderOutput:
    """Детермінований запасний розбір за правилами, коли АІ вимкнено або всі моделі недоступні."""
    phone_match = re.search(r"(\+?380\d{9}|\b0\d{9}\b)", text)
    phone = phone_match.group(1) if phone_match else None

    cash_match = re.search(r"(?:з|купюра|решта\s*з)\s*(\d{2,5})", text.lower())
    cash_from = float(cash_match.group(1)) if cash_match else None

    payment = "unknown"
    low = text.lower()
    if "готівк" in low or cash_from is not None:
        payment = "cash"
    elif "картк" in low or "термінал" in low:
        payment = "card"

    missing = ["address", "items"]
    if not phone:
        missing.append("phone")

    return StructuredOrderOutput(
        is_valid_order=True,
        address=None,
        customer_name=None,
        phone=phone,
        items=[OrderItem(raw_name="Потребує ручного уточнення оператором", count=1, price_per_item=0.0)],
        payment_method=payment,
        cash_change_from=cash_from,
        missing_fields=missing,
    )


class LLMGateway:
    def __init__(self):
        self._custom_provider: Optional[BaseLLMProvider] = None
        self._custom_fallback: Optional[BaseLLMProvider] = None

    @property
    def provider(self) -> Optional[BaseLLMProvider]:
        return self._custom_provider

    @provider.setter
    def provider(self, value: Optional[BaseLLMProvider]) -> None:
        self._custom_provider = value

    def _get_main_provider(self) -> BaseLLMProvider:
        if self._custom_provider is not None:
            return self._custom_provider
        if settings.llm_provider == "mock":
            return MockLLMProvider(provider_name="mock", model_name=settings.llm_model)
        return RealLLMProvider(model_name=settings.llm_model)

    def _get_fallback_provider(self) -> Optional[BaseLLMProvider]:
        if self._custom_fallback is not None:
            return self._custom_fallback
        if settings.llm_fallback_provider == "mock":
            return MockLLMProvider(
                delay_ms=0,
                failure_kind="none",
                failure_rate=0.0,
                provider_name="mock_fallback",
                model_name=settings.llm_fallback_model,
            )
        if settings.llm_fallback_provider == "gemini" and settings.llm_api_key:
            return RealLLMProvider(model_name=settings.llm_fallback_model)
        return None

    async def _call_with_retries(
        self,
        provider: BaseLLMProvider,
        breaker: CircuitBreaker,
        text: str,
        deadline: float,
        max_retries: int,
        is_fallback: bool = False,
    ) -> tuple[StructuredOrderOutput, ProviderCallMeta]:
        last_exc: Optional[ProviderException] = None
        total_attempts = max(1, 1 + max_retries)

        for attempt in range(1, total_attempts + 1):
            remaining = deadline - time.monotonic()
            if remaining <= 0.4:
                raise ProviderException("timeout", "Вичерпано загальний дедлайн запиту", retryable=True)

            if not breaker.allow_request():
                raise ProviderException(
                    "provider_unavailable",
                    f"Запобіжник '{breaker.name}' розімкнений — звернення до провайдера заблоковано",
                    retryable=True,
                )

            attempt_timeout = min(settings.llm_attempt_timeout_s, remaining)
            q_start = time.monotonic()
            try:
                await asyncio.wait_for(llm_semaphore.acquire(), timeout=min(settings.llm_queue_timeout_s, remaining))
            except asyncio.TimeoutError:
                raise ProviderException(
                    "rate_limit",
                    "Черга паралельних запитів до АІ переповнена. Спробуйте через кілька секунд.",
                    retryable=True,
                    retry_after_s=2,
                )

            queue_ms = round((time.monotonic() - q_start) * 1000, 2)
            t0 = time.monotonic()
            try:
                out, meta = await provider.extract_order_data(
                    prompt_text=text,
                    timeout_s=attempt_timeout,
                    connect_timeout_s=min(settings.llm_connect_timeout_s, attempt_timeout),
                    stream_idle_timeout_s=min(settings.stream_idle_timeout_s, attempt_timeout),
                )
                duration_ms = round((time.monotonic() - t0) * 1000, 2)
                breaker.record_success()
                budget_tracker.record_spend(meta.cost_usd)

                log_stage_event(
                    stage="llm_call",
                    event="llm_attempt_success",
                    provider=meta.provider,
                    provider_kind="fallback" if is_fallback else ("mock" if meta.provider == "mock" else "main"),
                    model=meta.model,
                    prompt_version=settings.prompt_version,
                    schema_version=settings.schema_version,
                    attempt=attempt,
                    duration_ms=duration_ms,
                    ttft_ms=meta.ttft_ms,
                    queue_ms=queue_ms,
                    status="ok",
                    cached=False,
                    fallback=is_fallback,
                    tokens_in=meta.tokens_in,
                    tokens_out=meta.tokens_out,
                    cost_usd=meta.cost_usd,
                    cost_estimated=meta.cost_estimated,
                    context_chars=len(text),
                    breaker_state=breaker.state,
                )
                return out, meta

            except ProviderException as exc:
                duration_ms = round((time.monotonic() - t0) * 1000, 2)
                last_exc = exc
                breaker.record_failure(exc.kind)

                log_stage_event(
                    stage="llm_call",
                    event="llm_attempt_failed",
                    level="WARNING",
                    provider=provider.provider_name,
                    provider_kind="fallback" if is_fallback else ("mock" if provider.provider_name == "mock" else "main"),
                    model=provider.model_name,
                    prompt_version=settings.prompt_version,
                    schema_version=settings.schema_version,
                    attempt=attempt,
                    duration_ms=duration_ms,
                    queue_ms=queue_ms,
                    status="error",
                    kind=exc.kind,
                    retryable=exc.retryable,
                    fallback=is_fallback,
                    context_chars=len(text),
                    breaker_state=breaker.state,
                )

                if not exc.retryable or attempt >= total_attempts:
                    raise exc

                # Розрахунок паузи з експоненційним backoff + jitter або Retry-After
                if exc.retry_after_s is not None:
                    delay = float(exc.retry_after_s)
                else:
                    delay = settings.llm_retry_base_delay_s * (2 ** (attempt - 1)) + random.uniform(0.0, 0.2)

                rem_after_fail = deadline - time.monotonic()
                # Якщо Retry-After або пауза не вкладається в дедлайн — не чекаємо, переходимо до fallback/відмови
                if delay + 0.5 >= rem_after_fail:
                    raise exc

                await asyncio.sleep(delay)
            finally:
                llm_semaphore.release()

        raise last_exc or ProviderException("provider_unavailable", "Не вдалося отримати відповідь від провайдера", retryable=True)

    async def parse_order(self, text: str, deadline: Optional[float] = None) -> GatewayResult:
        req_deadline = deadline or (time.monotonic() + settings.request_deadline_s)

        # Вимикач АІ в конфігурації -> миттєва деградація до детермінованого парсера
        if not settings.ai_enabled:
            log_stage_event(
                stage="degradation",
                event="ai_disabled_degraded_mode",
                level="WARNING",
                provider="rule_engine",
                provider_kind="degraded",
                status="degraded",
                fallback=True,
                context_chars=len(text),
            )
            return GatewayResult(
                output=rule_based_degraded_parse(text),
                provider_kind="degraded",
                provider="rule_engine",
                model="rules-v1",
                fallback_used=True,
            )

        if not budget_tracker.can_spend():
            raise ProviderException(
                "budget_exceeded",
                "Вичерпано денний бюджет витрат на АІ-модель",
                retryable=False,
                retry_after_s=3600,
            )

        main_provider = self._get_main_provider()
        try:
            out, meta = await self._call_with_retries(
                provider=main_provider,
                breaker=main_breaker,
                text=text,
                deadline=req_deadline,
                max_retries=settings.llm_max_retries,
                is_fallback=False,
            )
            p_kind = "mock" if meta.provider == "mock" else "main"
            return GatewayResult(
                output=out,
                provider_kind=p_kind,
                provider=meta.provider,
                model=meta.model,
                tokens_in=meta.tokens_in,
                tokens_out=meta.tokens_out,
                cost_usd=meta.cost_usd,
                fallback_used=False,
            )
        except ProviderException as main_exc:
            # Сходинка погіршення 1: запасна модель (якщо налаштована і помилка не пов'язана з поганим вводом/бюджетом)
            fb_provider = self._get_fallback_provider()
            if fb_provider is not None and main_exc.kind not in ("validation_error", "budget_exceeded"):
                rem = req_deadline - time.monotonic()
                if rem > 0.6 and fallback_breaker.allow_request():
                    try:
                        fb_out, fb_meta = await self._call_with_retries(
                            provider=fb_provider,
                            breaker=fallback_breaker,
                            text=text,
                            deadline=req_deadline,
                            max_retries=0,
                            is_fallback=True,
                        )
                        return GatewayResult(
                            output=fb_out,
                            provider_kind="fallback",
                            provider=fb_meta.provider,
                            model=fb_meta.model,
                            tokens_in=fb_meta.tokens_in,
                            tokens_out=fb_meta.tokens_out,
                            cost_usd=fb_meta.cost_usd,
                            fallback_used=True,
                        )
                    except ProviderException:
                        pass
            raise main_exc


gateway = LLMGateway()

