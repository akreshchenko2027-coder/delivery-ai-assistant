from uuid import uuid4
from fastapi.testclient import TestClient
from app.main import app
from app.gateway import gateway
from app.providers.mock import MockLLMProvider

client = TestClient(app)

def test_e2e_happy_path():
    gateway.provider = MockLLMProvider(delay_ms=0, failure_kind="none")

    cfg_res = client.get("/api/ui-config")
    assert cfg_res.status_code == 200
    assert cfg_res.json()["min_length"] == 3

    bad_res = client.post("/api/v1/orders/parse", json={"text": "hi"})
    assert bad_res.status_code == 422

    idem_key = f"e2e-idem-key-{uuid4().hex[:8]}"
    payload = {"text": "Привезіть 2 піци маргарити на Соборну 12, кв 45. Тел 0971234567"}

    res1 = client.post("/api/v1/orders/parse", json=payload, headers={"Idempotency-Key": idem_key})
    assert res1.status_code == 200
    req_id = res1.json()["request_id"]
    assert res1.json()["data"]["order_status"] == "awaiting_confirmation"

    res2 = client.post("/api/v1/orders/parse", json=payload, headers={"Idempotency-Key": idem_key})
    assert res2.status_code == 200
    assert res2.json()["data"]["address"] == res1.json()["data"]["address"]

    patch_res = client.patch(
        f"/api/v1/orders/{req_id}",
        json={"address": "Соборна 12, кв 99", "cash_change_from": 500.0}
    )
    assert patch_res.status_code == 200
    patched = patch_res.json()["data"]
    assert patched["address"] == "Соборна 12, кв 99"
    assert patched["edited"] is True
    assert patched["original_data"]["address"] == "Соборна 12, кв 45"

    conf1 = client.post(f"/api/v1/orders/{req_id}/confirm")
    assert conf1.status_code == 200
    assert conf1.json()["data"]["order_status"] == "confirmed"

    conf2 = client.post(f"/api/v1/orders/{req_id}/confirm")
    assert conf2.status_code == 200
    assert conf2.json()["data"]["order_status"] == "confirmed"

    saved = client.get(f"/api/v1/orders/{req_id}")
    assert saved.status_code == 200
    assert saved.json()["data"]["order_status"] == "confirmed"

    history = client.get("/api/v1/orders")
    assert history.status_code == 200
    assert any(item["request_id"] == req_id for item in history.json()["items"])


def test_e2e_failure_path():
    gateway.provider = MockLLMProvider(delay_ms=0, failure_kind="rate_limit")

    res = client.post("/api/v1/orders/parse", json={"text": "Соборна 12, 2 піци маргарити"})
    assert res.status_code == 429
    assert res.headers.get("Retry-After") == "10"
    err = res.json()["error"]
    assert err["kind"] == "rate_limit"
    assert err["retryable"] is True
    assert "request_id" in err

    gateway.provider = MockLLMProvider(delay_ms=0, failure_kind="none")