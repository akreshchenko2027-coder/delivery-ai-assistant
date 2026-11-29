import pytest
from app.main import ERROR_CATALOG, build_error_response
from app.providers.mock import ProviderException
from app.service import order_service


def _sample_exc_for_kind(kind: str) -> ProviderException:
    retryable = kind in ("rate_limit", "timeout", "provider_unavailable", "dependency_unavailable", "storage_error")
    return ProviderException(kind, f"Test error: {kind}", retryable=retryable)


@pytest.mark.parametrize("kind", list(ERROR_CATALOG.keys()))
def test_error_catalog_completeness_and_mapping(kind):
    assert kind in ERROR_CATALOG
    http_status, headers, err_body = build_error_response(kind, "req-test-1")
    assert isinstance(http_status, int)
    assert err_body.error.kind == kind


@pytest.mark.asyncio
async def test_scenario_mock_happy_path_and_missing_fields():
    ok_res = await order_service.process_order_request(
        request_id="req-happy-1",
        text="вул. Соборна, 14. Піца Маргарита 2 шт по 180 грн, карткою, тел +380001112233.",
        owner_id="u1",
    )
    assert ok_res.address is not None
    assert ok_res.total_price == 345.0
    assert ok_res.missing_fields == []

    incomplete_res = await order_service.process_order_request(
        request_id="req-inc-1",
        text="Хочу замовити піцу",
        owner_id="u1",
    )
    assert incomplete_res is not None
    assert isinstance(incomplete_res.missing_fields, list)


@pytest.mark.asyncio
async def test_scenario_recorded_provider_replay(monkeypatch):
    from app.gateway import GatewayResult
    from app.models import StructuredOrderOutput, OrderItem

    recorded_output = StructuredOrderOutput(
        is_valid_order=True,
        address="вул. Свободи, 48, кв. 12",
        customer_name="Олена",
        phone="+380002223344",
        items=[OrderItem(raw_name="Бургер Класичний", count=2, price_per_item=120.0)],
        payment_method="cash",
        cash_change_from=500.0,
        missing_fields=[],
    )

    async def replay_process(text, deadline=None):
        return GatewayResult(
            output=recorded_output,
            provider_kind="recorded",
            model_name="recorded-fixture-v1",
            attempts=1,
            latency_ms=2.5,
        )

    monkeypatch.setattr("app.service.orchestrator.process_text", replay_process)
    res = await order_service.process_order_request(
        request_id="req-replay-1",
        text="вул. Свободи, 48, кв. 12. Олена. 2 бургери по 120, готівкою з 500, +380002223344",
        owner_id="u1",
    )
    assert res.total_price == 240.0
    assert res.calculated_change == 260.0
    assert res.provider_kind == "recorded"


@pytest.mark.asyncio
async def test_scenario_geo_component_failure_degrades_gracefully(monkeypatch):
    async def failing_geo(address, deadline=None):
        from app.geo import GeoResult
        return GeoResult(maps_url=None, verified=False, degraded=True, cached=False)

    monkeypatch.setattr("app.service.geo_verifier.verify_and_build_url", failing_geo)
    res = await order_service.process_order_request(
        request_id="req-geo-fail",
        text="вул. Соборна, 14. Піца 1 шт 180 грн, карткою, +380001112233.",
        owner_id="u1",
    )
    assert res is not None
    assert res.maps_url is None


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
        json={"customer_name": "Оновлений Клієнт", "address": "вул. Соборна, 14, кв. 5"},
    )
    assert r_patch.status_code == 200
    assert r_patch.json()["data"]["customer_name"] == "Оновлений Клієнт"

    r_confirm = client.post(f"/api/v1/orders/{req_id}/confirm")
    assert r_confirm.status_code == 200
    assert r_confirm.json()["data"]["order_status"] == "confirmed"
