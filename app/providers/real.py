import json
import time
import httpx
from pydantic import ValidationError
from app.providers.base import BaseLLMProvider, ProviderCallMeta
from app.providers.mock import ProviderException
from app.models import StructuredOrderOutput
from app.settings import settings

SYSTEM_PROMPT = (
    "Ти асистент служби доставки. Витягни з тексту замовлення JSON за схемою: "
    '{"is_valid_order": bool, "address": str|null, "customer_name": str|null, "phone": str|null, '
    '"items": [{"raw_name": str, "count": int, "price_per_item": float|null}], '
    '"payment_method": "cash"|"card"|"unknown", "cash_change_from": float|null, "missing_fields": [str]}. '
    "Не вигадуй дані, яких немає в тексті."
)


class RealLLMProvider(BaseLLMProvider):
    def __init__(self, model_name: str = None):
        self.provider_name = "gemini"
        self.model_name = model_name or settings.llm_model

    async def extract_order_data(
        self,
        prompt_text: str,
        timeout_s: float = 6.0,
        connect_timeout_s: float = 2.0,
        stream_idle_timeout_s: float = 3.0,
    ) -> tuple[StructuredOrderOutput, ProviderCallMeta]:
        if not settings.llm_api_key:
            raise ProviderException("auth", "Відсутній LLM_API_KEY для запиту до моделі", retryable=False)

        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.model_name}:generateContent"
        headers = {
            "Content-Type": "application/json",
            "x-goog-api-key": settings.llm_api_key,
        }
        body = {
            "contents": [
                {
                    "role": "user",
                    "parts": [{"text": f"{SYSTEM_PROMPT}\n\nЗамовлення: {prompt_text}"}],
                }
            ],
            "generationConfig": {
                "temperature": 0.0,
                "responseMimeType": "application/json",
            },
        }

        timeout = httpx.Timeout(timeout=timeout_s, connect=connect_timeout_s, read=timeout_s)
        t0 = time.monotonic()
        try:
            # Вимикаємо автоматичні повтори транспорту (retries=0) — повторами керує лише LLMGateway
            transport = httpx.AsyncHTTPTransport(retries=0)
            async with httpx.AsyncClient(timeout=timeout, transport=transport) as client:
                resp = await client.post(url, headers=headers, json=body)
        except httpx.TimeoutException:
            raise ProviderException("timeout", "Перевищено таймаут очікування відповіді від Gemini API", retryable=True)
        except httpx.ConnectError:
            raise ProviderException("provider_unavailable", "Не вдалося встановити з'єднання з сервером провайдера", retryable=True)
        except httpx.HTTPError:
            raise ProviderException("provider_unavailable", "Мережева помилка під час звернення до провайдера", retryable=True)

        ttft = round((time.monotonic() - t0) * 1000, 2)

        if resp.status_code in (401, 403):
            raise ProviderException("auth", "Помилка автентифікації ключа Gemini API", retryable=False)
        if resp.status_code == 429:
            retry_after = 5
            raw_ra = resp.headers.get("Retry-After")
            if raw_ra and raw_ra.isdigit():
                retry_after = int(raw_ra)
            raise ProviderException("rate_limit", "Перевищено ліміт запитів Gemini API (429)", retryable=True, retry_after_s=retry_after)
        if resp.status_code >= 500:
            raise ProviderException("provider_unavailable", f"Сервер провайдера повернув помилку {resp.status_code}", retryable=True)
        if resp.status_code >= 400:
            raise ProviderException("validation_error", f"Провайдер відхилив запит ({resp.status_code})", retryable=False)

        try:
            data = resp.json()
            raw_text = data["candidates"][0]["content"]["parts"][0]["text"]
            parsed_json = json.loads(raw_text)
            structured = StructuredOrderOutput.model_validate(parsed_json)
        except (KeyError, IndexError, json.JSONDecodeError, ValidationError):
            raise ProviderException("invalid_output", "Модель повернула відповідь, що не відповідає схемі JSON", retryable=True)

        usage = data.get("usageMetadata", {})
        tokens_in = int(usage.get("promptTokenCount") or max(10, len(prompt_text) // 4))
        tokens_out = int(usage.get("candidatesTokenCount") or 60)
        estimated = not bool(usage)
        cost_usd = round((tokens_in * 0.000000075) + (tokens_out * 0.0000003), 6)

        meta = ProviderCallMeta(
            provider=self.provider_name,
            model=self.model_name,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            cost_usd=cost_usd,
            cost_estimated=estimated,
            ttft_ms=ttft,
        )
        return structured, meta
