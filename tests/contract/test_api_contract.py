import json
from pathlib import Path
from app.main import app
from app.gateway import ERROR_CATALOG


def test_openapi_matches_frozen_snapshot():
    snapshot_path = Path("docs/openapi.json")
    assert snapshot_path.exists(), "docs/openapi.json відсутній"
    expected = json.loads(snapshot_path.read_text(encoding="utf-8"))
    actual = app.openapi()
    assert actual == expected, "Поточна схема OpenAPI розійшлася зі збереженим знімком docs/openapi.json"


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
    assert "circuits" in body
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
    assert body["status"] == "ok"
    data = body["data"]
    for field in (
        "address",
        "customer_name",
        "phone",
        "items",
        "total_price",
        "payment_method",
        "cash_change_from",
        "calculated_change",
        "maps_url",
        "missing_fields",
        "provider_kind",
        "cached",
        "order_status",
    ):
        assert field in data
    assert data["order_status"] == "awaiting_confirmation"
    assert data["total_price"] == 360.0


def test_422_validation_includes_field_name(client):
    resp = client.post("/api/v1/orders/parse", json={"text": "ab"})
    assert resp.status_code == 422
    detail_str = json.dumps(resp.json(), ensure_ascii=False)
    assert "text" in detail_str


def test_idempotency_key_returns_consistent_order(client):
    headers = {"Idempotency-Key": "idem-key-001"}
    payload = {"text": "вул. Соборна, 14. Піца 1 шт 180 грн, карткою, +380001112233."}
    r1 = client.post("/api/v1/orders/parse", json=payload, headers=headers)
    r2 = client.post("/api/v1/orders/parse", json=payload, headers=headers)
    assert r1.status_code == 200
    assert r2.status_code == 200
    assert r1.json()["data"]["total_price"] == r2.json()["data"]["total_price"]
    assert r1.json()["data"]["address"] == r2.json()["data"]["address"]


def test_foreign_or_nonexistent_order_rejected(client):
    resp = client.get("/api/v1/orders/nonexistent-id-999")
    assert resp.status_code == 404
    err_body = resp.json()
    assert "error" in err_body
    assert err_body["error"]["kind"] in ERROR_CATALOG


def test_confirm_requires_valid_order_data(client):
    # Створюємо замовлення без адреси і без позицій
    r_create = client.post("/api/v1/orders/parse", json={"text": "Просто привіт, без замовлення."})
    assert r_create.status_code == 200
    req_id = r_create.json()["request_id"]

    # Спроба підтвердити замовлення з відсутніми обов'язковими полями має відхилятися (422)
    r_confirm = client.post(f"/api/v1/orders/{req_id}/confirm")
    assert r_confirm.status_code == 422
