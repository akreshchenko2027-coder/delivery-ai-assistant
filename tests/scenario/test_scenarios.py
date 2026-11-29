import json
import pytest
from app.gateway import LLMGateway
from app.main import ERROR_CATALOG
from app.providers.mock import MockLLMProvider, ProviderException
from app.service import order_service


def _trigger_error_kind(kind: str):
    if kind == "invalid_input":
        raise ProviderException("invalid_input", "Некоректний вхід", retryable=False)
    if kind == "auth_error":
        raise ProviderException("auth_error", "Помилка ключа", retryable=False)
    if kind == "invalid_json":
        raise json.JSONDecodeError("bad json", "{", 0)
    if kind == "schema_mismatch":
        from pydantic import ValidationError
        from app.models import ParsedOrderLLM
        with pytest.raises(ValidationError) as exc:
            ParsedOrderLLM.model_validate({"is_valid_order": "not_bool"})
        raise exc.value
    if kind == "invalid_output":
        raise ProviderException("invalid_output", "Невалідний вихід моделі", retryable=False)
    if kind == "rate_limit":
        raise ProviderException("rate_limit", "429 Too Many Requests", retryable=True, retry_after_s=1)
    if kind == "timeout":
        raise ProviderException("timeout", "Таймаут запиту", retryable=True)
    if kind == "provider_unavailable":
        raise ProviderException("provider_unavailable", "503 Service Unavailable", retryable=True)
    if kind == "budget_exceeded":
        raise ProviderException("budget_exceeded", "Вичерпано денний бюджет", retryable=False)
    if kind == "storage_error":
        raise ProviderException("storage_error", "Помилка БД", retryable=True)
    if kind == "internal_error":
        raise RuntimeError("Непередбачена помилка")
    raise AssertionError(f"Невідомий вид у каталозі: {kind}")


@pytest.mark.parametrize("kind", list(ERROR_CATALOG.keys()))
def test_error_catalog_completeness_and_mapping(kind):
    assert kind in ERROR_CATALOG
    mapped = LLMGateway._map_exception(
        None,
        _catch_triggered(kind),
        provider="mock",
    )
    assert mapped.kind in ERROR_CATALOG
    assert mapped.kind == kind


def _catch_triggered(kind: str):
    try:
        _trigger_error_kind(kind)
    except Exception as exc:
        return exc


@pytest.mark.asyncio
async def test_scenario_mock_happy_path_and_missing_fields():
    ok_res = await order_service.process_order_request(
        request_id="req-happy-1",
        text="вул. Соборна, 14. Піца Маргарита 2 шт по 180 грн, карткою, тел +380001112233.",
        owner_id="u1",
    )
    assert ok_res.address is not None
    assert ok_res.total_price == 360.0
    assert ok_res.missing_fields == []

    incomplete_res = await order_service.process_order_request(
        request_id="req-incomplete-1",
        text="Хочу замовити щось смачне на вечерю.",
        owner_id="u1",
    )
    assert "address" in incomplete_res.missing_fields or "items" in incomplete_res.missing_fields


@pytest.mark.asyncio
async def test_scenario_recorded_provider_replay(tmp_path):
    recorded_file = tmp_path / "recorded_response.json"
    recorded_file.write_text(
        json.dumps(
            {
                "is_valid_order": True,
                "address": "вул. Соборна, 14, кв 2",
                "customer_name": "Олена",
                "phone": "+380001112233",
                "items": [{"raw_name": "Рол Філадельфія класик", "count": 1, "price_per_item": 240.0}],
                "payment_method": "card",
                "cash_change_from": None,
                "missing_fields": [],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    replay_payload = json.loads(recorded_file.read_text(encoding="utf-8"))
    built = order_service._build_response_data(
        address=replay_payload["address"],
        customer_name=replay_payload["customer_name"],
        phone=replay_payload["phone"],
        items=[MockLLMProvider._to_item(i) for i in replay_payload["items"]] if hasattr(MockLLMProvider, "_to_item") else [],
        payment_method=replay_payload["payment_method"],
        cash_change_from=replay_payload["cash_change_from"],
        missing_fields=replay_payload["missing_fields"],
        provider_kind="recorded",
    )
    assert built.provider_kind == "recorded"
    assert built.address == "вул. Соборна, 14, кв 2"


@pytest.mark.asyncio
async def test_scenario_geo_component_failure_degrades_gracefully(monkeypatch):
    async def failing_geo(address, deadline=None):
        from app.geo import GeoResult
        return GeoResult(maps_url=None, verified=False, degraded=True, provider="geo_fallback")

    monkeypatch.setattr("app.service.geo_verifier.verify_and_build_url", failing_geo)
    res = await order_service.process_order_request(
        request_id="req-geo-fail",
        text="вул. Соборна, 14. Піца 1 шт 180 грн, карткою, +380001112233.",
        owner_id="u1",
    )
    assert res.geo_verified is False
    assert res.provider_kind == "degraded"


def test_e2e_api_parse_patch_confirm_lifecycle(client):
    r_parse = client.post(
        "/api/v1/orders/parse",
        json={"text": "вул. Соборна, 14. Піца Маргарита 1 шт 180 грн, карткою, +380001112233."},
    )
    assert r_parse.status_code == 200
    req_id = r_parse.json()["request_id"]
    assert r_parse.json()["data"]["order_status"] == "awaiting_confirmation"

    r_patch = client.patch(
        f"/api/v1/orders/{req_id}",
        json={"address": "вул. Соборна, 14, кв. 10"},
    )
    assert r_patch.status_code == 200
    assert r_patch.json()["data"]["edited"] is True
    assert r_patch.json()["data"]["address"] == "вул. Соборна, 14, кв. 10"

    r_confirm = client.post(f"/api/v1/orders/{req_id}/confirm")
    assert r_confirm.status_code == 200
    assert r_confirm.json()["data"]["order_status"] == "confirmed"



