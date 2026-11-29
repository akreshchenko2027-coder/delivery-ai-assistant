import json
import time
from pathlib import Path
from unittest.mock import AsyncMock, patch
import pytest
from fastapi.testclient import TestClient

from app.main import app, build_error_response, ERROR_CATALOG
from app.service import order_service
from app.settings import settings
from app.reliability import (
    main_breaker,
    fallback_breaker,
    geo_breaker,
    user_rate_limiter,
    budget_tracker,
)
from app.cache import order_cache
from app.geo import geo_verifier
from app.gateway import gateway
from app.providers.mock import MockLLMProvider, ProviderException


@pytest.fixture(autouse=True)
def reset_reliability_state(monkeypatch):
    main_breaker.state = "closed"
    main_breaker.failures.clear()
    main_breaker.opened_at = None

    fallback_breaker.state = "closed"
    fallback_breaker.failures.clear()
    fallback_breaker.opened_at = None

    geo_breaker.state = "closed"
    geo_breaker.failures.clear()
    geo_breaker.opened_at = None

    user_rate_limiter.reset()
    budget_tracker.reset()
    order_cache.clear()
    geo_verifier.reset_cache()
    gateway._custom_provider = None
    gateway._custom_fallback = None

    monkeypatch.setattr(settings, "ai_enabled", True)
    monkeypatch.setattr(settings, "llm_provider", "mock")
    monkeypatch.setattr(settings, "llm_fallback_provider", "none")
    monkeypatch.setattr(settings, "mock_failure_kind", "none")
    monkeypatch.setattr(settings, "mock_delay_ms", 0)
    monkeypatch.setattr(settings, "geo_failure_kind", "none")
    monkeypatch.setattr(settings, "llm_max_retries", 1)
    monkeypatch.setattr(settings, "llm_retry_base_delay_s", 0.01)
    monkeypatch.setattr(settings, "cache_enabled", True)
    yield


client = TestClient(app)


def test_retry_only_transient_and_max_attempts_bound():
    calls = {"count": 0}

    class FlakyProvider(MockLLMProvider):
        async def extract_order_data(self, prompt_text: str, **kwargs):
            calls["count"] += 1
            if calls["count"] == 1:
                raise ProviderException("timeout", "Тимчасовий таймаут", retryable=True)
            return await super().extract_order_data(prompt_text, **kwargs)

    gateway._custom_provider = FlakyProvider()
    resp = client.post("/api/v1/orders/parse", json={"text": "Піца на Соборну 12, тел 0971234567"})
    assert resp.status_code == 200
    assert calls["count"] == 2  # 1 початкова + 1 повтор врятували запит

    # Нетимчасова помилка (auth) не повторюється взагалі
    calls["count"] = 0

    class AuthFailProvider(MockLLMProvider):
        async def extract_order_data(self, prompt_text: str, **kwargs):
            calls["count"] += 1
            raise ProviderException("auth", "Невірний ключ", retryable=False)

    gateway._custom_provider = AuthFailProvider()
    resp_auth = client.post("/api/v1/orders/parse", json={"text": "Бургер на Київську 5, тел 0971234567"})
    assert resp_auth.status_code == 502
    assert resp_auth.json()["error"]["kind"] == "auth"
    assert resp_auth.json()["error"]["retryable"] is False
    assert calls["count"] == 1
    # Помилка auth не розмикає запобіжник
    assert main_breaker.state == "closed"


def test_circuit_breaker_opens_and_reflects_in_health(monkeypatch):
    monkeypatch.setattr(settings, "llm_max_retries", 0)
    monkeypatch.setattr(settings, "mock_failure_kind", "unavailable")

    for _ in range(settings.cb_failure_threshold):
        r = client.post("/api/v1/orders/parse", json={"text": "Суші сет на Перемоги 10"})
        assert r.status_code == 503

    assert main_breaker.state == "open"

    health = client.get("/health").json()
    assert health["status"] == "degraded"
    assert health["provider"]["breaker"] == "open"

    # Наступний запит блокується запобіжником миттєво без виклику моделі
    r_blocked = client.post("/api/v1/orders/parse", json={"text": "Суші сет на Перемоги 10"})
    assert r_blocked.status_code == 503
    assert "Запобіжник" in r_blocked.json()["error"]["message"]


def test_degradation_ladder_fallback_and_kill_switch(monkeypatch):
    # 1. Перехід на запасну модель при відмові основної
    monkeypatch.setattr(settings, "llm_max_retries", 0)
    monkeypatch.setattr(settings, "mock_failure_kind", "timeout")
    monkeypatch.setattr(settings, "llm_fallback_provider", "mock")

    r_fb = client.post("/api/v1/orders/parse", json={"text": "2 піци на Соборну 12"})
    assert r_fb.status_code == 200
    assert r_fb.json()["data"]["provider_kind"] == "fallback"

    # 2. Вимикач AI_ENABLED=False -> детермінований парсер за правилами
    monkeypatch.setattr(settings, "ai_enabled", False)
    r_off = client.post(
        "/api/v1/orders/parse",
        json={"text": "Замовлення на Київську 8, тел 0979998877, готівка з 500", "bypass_cache": True},
    )
    assert r_off.status_code == 200
    body = r_off.json()["data"]
    assert body["provider_kind"] == "degraded"
    assert body["phone"] == "0979998877"
    assert body["cash_change_from"] == 500.0


def test_geo_dependency_failure_degrades_gracefully(monkeypatch):
    monkeypatch.setattr(settings, "geo_failure_kind", "unavailable")
    r = client.post("/api/v1/orders/parse", json={"text": "Піца на Соборну 12"})
    assert r.status_code == 200
    data = r.json()["data"]
    assert data["provider_kind"] == "degraded"
    assert data["geo_verified"] is False
    assert "maps/search" in data["maps_url"]


def test_rate_limits_budget_and_closed_error_catalog(monkeypatch):
    # Власний ліміт на користувача -> 429 з Retry-After
    monkeypatch.setattr(user_rate_limiter, "max_requests", 2)
    assert client.post("/api/v1/orders/parse", json={"text": "Замовлення один на Соборну 1"}).status_code == 200
    assert client.post("/api/v1/orders/parse", json={"text": "Замовлення два на Соборну 2"}).status_code == 200
    r_lim = client.post("/api/v1/orders/parse", json={"text": "Замовлення три на Соборну 3"})
    assert r_lim.status_code == 429
    assert r_lim.json()["error"]["kind"] == "user_rate_limit"
    assert "Retry-After" in r_lim.headers

    user_rate_limiter.reset()

    # Вичерпаний денний бюджет -> 429 budget_exceeded
    monkeypatch.setattr(budget_tracker, "daily_limit_usd", 0.0)
    r_bud = client.post("/api/v1/orders/parse", json={"text": "Замовлення бюджет на Соборну 4"})
    assert r_bud.status_code == 429
    assert r_bud.json()["error"]["kind"] == "budget_exceeded"
    assert r_bud.json()["error"]["retryable"] is False

    # Перевірка всіх видів закритого каталогу помилок
    for kind, (expected_status, _, _, _) in ERROR_CATALOG.items():
        st, hdrs, err = build_error_response(kind, "req-test123")
        assert st == expected_status
        assert err.error.kind == kind
        assert err.error.request_id == "req-test123"


def test_unhandled_exception_returns_safe_internal_error():
    with patch.object(order_service, "process_order_request", side_effect=RuntimeError("SECRET_DB_PATH=/var/secret/prod.db")):
        safe_client = TestClient(app, raise_server_exceptions=False)
        r = safe_client.post("/api/v1/orders/parse", json={"text": "Тест непередбаченої помилки"})
        assert r.status_code == 500
        payload = r.json()
        assert payload["error"]["kind"] == "internal"
        assert "SECRET_DB_PATH" not in json.dumps(payload)
        assert "X-Request-ID" in r.headers


def test_cache_hit_owner_isolation_invalidation_and_bypass():
    text = "2 піци маргарити на Соборну 12, кв 45, тел 0971234567"
    r1 = client.post("/api/v1/orders/parse", json={"text": text, "owner_id": "operator_1"})
    assert r1.status_code == 200
    assert r1.json()["data"]["cached"] is False
    req_id_1 = r1.json()["request_id"]

    # Повторний запит того ж власника -> влучання в кеш
    r2 = client.post("/api/v1/orders/parse", json={"text": text, "owner_id": "operator_1"})
    assert r2.status_code == 200
    assert r2.json()["data"]["cached"] is True
    assert r2.json()["data"]["provider_kind"] == "cache"

    # Запит іншого власника -> ізоляція кешу (промах)
    r_other = client.post("/api/v1/orders/parse", json={"text": text, "owner_id": "operator_2"})
    assert r_other.status_code == 200
    assert r_other.json()["data"]["cached"] is False

    # Обхід кешу з інтерфейсу (bypass_cache=True)
    r_bypass = client.post("/api/v1/orders/parse", json={"text": text, "owner_id": "operator_1", "bypass_cache": True})
    assert r_bypass.status_code == 200
    assert r_bypass.json()["data"]["cached"] is False

    # Інвалідація кешу при редагуванні замовлення через PATCH
    client.patch(f"/api/v1/orders/{r_bypass.json()['request_id']}", json={"address": "Нова адреса 99"})
    r_after_patch = client.post("/api/v1/orders/parse", json={"text": text, "owner_id": "operator_1"})
    assert r_after_patch.status_code == 200
    assert r_after_patch.json()["data"]["cached"] is False


def test_logs_contain_no_secrets_or_pii(monkeypatch):
    fake_secret = "AIzaSyFakeSecretKeyForTesting987654321"
    monkeypatch.setattr(settings, "llm_api_key", fake_secret)

    secret_text = "Привезіть суші на вул. Шевченка 100, клієнт Олександр, тел 0975554433"
    r = client.post("/api/v1/orders/parse", json={"text": secret_text})
    assert r.status_code == 200
    rid = r.json()["request_id"]

    log_path = Path(settings.log_dir) / settings.log_file
    assert log_path.exists()
    content = log_path.read_text(encoding="utf-8")

    # Перевірка, що в журналі немає ключа, ПДн та сирого тексту користувача
    assert fake_secret not in content
    assert "0975554433" not in content
    assert "Шевченка 100" not in content
    assert "Олександр" not in content

    # Перевірка, що за request_id збирається траса етапів
    lines = [json.loads(line) for line in content.splitlines() if line.strip()]
    trace = [entry for entry in lines if entry.get("request_id") == rid]
    stages = {entry.get("stage") for entry in trace}
    assert {"http_in", "orchestrator", "llm_call", "geo_verifier", "http_out"}.issubset(stages)

