from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app)

def test_parse_order_api_success():
    response = client.post(
        "/api/v1/orders/parse",
        json={"text": "Привезіть 2 піци маргарити на Соборну 12, кв 45."}
    )
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "success"
    assert data["data"]["address"] == "Соборна 12, кв 45"
    assert "X-Request-ID" in response.headers
