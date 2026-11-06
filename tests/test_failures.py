from fastapi.testclient import TestClient
from app.main import app
from app.gateway import gateway
from app.providers.mock import MockLLMProvider

client = TestClient(app)

def test_mock_provider_failure_handling():
    gateway.provider = MockLLMProvider(delay_ms=0, failure_kind="unavailable")
    
    response = client.post(
        "/api/v1/orders/parse",
        json={"text": "Соборна 12, 2 піци"}
    )
    
    assert response.status_code == 503
    err = response.json()["error"]
    assert err["kind"] == "provider_unavailable"
    assert err["retryable"] is True
    
    gateway.provider = MockLLMProvider(delay_ms=0, failure_kind="none")