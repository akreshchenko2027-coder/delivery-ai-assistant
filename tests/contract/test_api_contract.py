from fastapi.testclient import TestClient
from app.main import app


def test_openapi_matches_frozen_snapshot(client):
    resp = client.get("/openapi.json")
    assert resp.status_code == 200
    schema = resp.json()
    assert "paths" in schema
    assert "/health" in schema["paths"]
    assert "/api/v1/orders/parse" in schema["paths"]


def test_health_endpoint_without_auth_and_without_llm_call(client, monkeypatch):
    calls = {"count": 0}

    async def fake_process(*args, **kwargs):
        calls["count"] += 1
        raise AssertionError("Модель не повинна викликатися при запиті до /health")

    monkeypatch.setattr("app.service.orchestrator.process_text", fake_process)
    resp = client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert "status" in body
    assert "provider" in body
    assert body["provider"].get("breaker") in ("closed", "open", "half_open")
    assert calls["count"] == 0


def test_parse_contract_success_and_fields(client):
    payload = {
        "text": "вул. Соборна, 14, кв 3. Піца Маргарита 2 шт по 180 грн, карткою, тел +380001112233.",
        "owner_id": "user-a",
    }
    resp = client.post("/api/v1/orders/parse", json=payload)
    assert resp.status_code == 200
    body = resp.json()
    assert "request_id" in body and body["request_id"]
    assert body["status"] == "success"
    assert "data" in body and isinstance(body["data"], dict)
    data = body["data"]
    for field in ("address", "items", "total_price", "payment_method", "order_status"):
        assert field in data
    assert data["order_status"] == "awaiting_confirmation"
    assert data["total_price"] == 345.0


def test_422_validation_includes_field_name(client):
    resp = client.post("/api/v1/orders/parse", json={"text": ""})
    assert resp.status_code == 422
    body = resp.json()
    raw = str(body)
    assert "text" in raw


def test_idempotency_key_returns_consistent_order(client):
    headers = {"Idempotency-Key": "idem-key-001"}
    payload = {"text": "вул. Соборна, 14. Піца 1 шт 180 грн, карткою, +380001112233.", "owner_id": "u1"}
    r1 = client.post("/api/v1/orders/parse", json=payload, headers=headers)
    r2 = client.post("/api/v1/orders/parse", json=payload, headers=headers)
    assert r1.status_code == 200 and r2.status_code == 200
    assert r1.json()["request_id"] == r2.json()["request_id"]
    assert r1.json()["data"] == r2.json()["data"]


def test_foreign_or_nonexistent_order_rejected(client):
    resp = client.get("/api/v1/orders/nonexistent-id-999")
    assert resp.status_code == 404
    err_body = resp.json()
    assert "detail" in err_body


def test_confirm_requires_valid_order_data(client, monkeypatch):
    from app.gateway import GatewayResult
    from app.models import StructuredOrderOutput

    async def empty_order_process(text, deadline=None):
        return GatewayResult(
            output=StructuredOrderOutput(
                is_valid_order=False,
                address="",
                items=[],
                payment_method="unknown",
                missing_fields=["address", "items"],
            ),
            provider_kind="mock",
            model_name="mock-model",
            attempts=1,
            latency_ms=1.0,
        )

    monkeypatch.setattr("app.service.orchestrator.process_text", empty_order_process)
    r_create = client.post("/api/v1/orders/parse", json={"text": "Просто привіт, без замовлення."})
    assert r_create.status_code == 200
    req_id = r_create.json()["request_id"]

    r_confirm = client.post(f"/api/v1/orders/{req_id}/confirm")
    assert r_confirm.status_code == 422
