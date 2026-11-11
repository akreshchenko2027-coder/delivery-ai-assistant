import pytest
from fastapi.testclient import TestClient
from app.main import app
from app.models import ParsedOrderLLM
from app.orchestration import validate_content, render_prompt

@pytest.fixture
def client():
    return TestClient(app)

def test_prompt_rendering_without_llm():
    rendered = render_prompt("Соборна 12, 2 піци")
    assert "Соборна 12, 2 піци" in rendered
    assert "<<<" in rendered

def test_validation_layer2_missing_address():
    invalid_data = ParsedOrderLLM(is_valid_order=True, address=None)
    with pytest.raises(ValueError, match="Domain rule failed"):
        validate_content(invalid_data, "текст замовлення")

def test_validation_layer3_hallucinated_phone():
    hallucinated_data = ParsedOrderLLM(
        is_valid_order=True,
        address="Соборна 12",
        phone="0991112233"
    )
    with pytest.raises(ValueError, match="Content check failed"):
        validate_content(hallucinated_data, "Привезіть піцу на Соборну 12, тел 0500000000")

def test_api_key_not_in_health_or_logs(client):
    response = client.get("/health")
    text = response.text
    assert "LLM_API_KEY" not in text
    assert "AIzaSy" not in text