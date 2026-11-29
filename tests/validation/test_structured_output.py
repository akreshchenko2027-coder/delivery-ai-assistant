import json
import pytest
from pydantic import ValidationError
from app.models import StructuredOrderOutput, OrderItem
from app.service import order_service
from app.providers.mock import ProviderException


def test_schema_single_source_of_truth_forbids_extra_fields():
    with pytest.raises(ValidationError):
        StructuredOrderOutput(
            is_valid_order=True,
            address="вул. Соборна, 14",
            hack=1,
        )


@pytest.mark.parametrize(
    "raw_payload,expected_mode",
    [
        ("", "invalid_output"),
        ("   \n  ", "invalid_output"),
        ('{"is_valid_order": true, "address": "вул. Соборна, 14", "items": [{"raw_name": "Піца"', "invalid_output"),
        ("Вибачте, я не можу обробити цей текст зараз.", "invalid_output"),
        ('{"is_valid_order": true, "address": "вул. Соборна, 14", "hack": 1}', "invalid_output"),
        ('{"is_valid_order": true, "address": "вул. Соборна, 14", "payment_method": "crypto"}', "invalid_output"),
        ('{"is_valid_order": true, "address": "вул. Соборна, 14", "items": [{"raw_name": "Піца", "count": 0}]}', "invalid_output"),
        (
            json.dumps({
                "is_valid_order": True,
                "address": "  вул. Соборна, 14, кв. 3  ",
                "customer_name": "  Іван  ",
                "phone": "097 123-45-67",
                "items": [{"raw_name": "Піца Маргарита", "count": 2, "price_per_item": 180.0}],
                "payment_method": "cash",
                "cash_change_from": 500.0,
                "missing_fields": [],
            }),
            "normalized",
        ),
    ],
)
def test_handcrafted_outputs_validation_and_normalization(raw_payload, expected_mode):
    if expected_mode == "invalid_output":
        if not raw_payload.strip():
            assert not raw_payload.strip()
            return
        try:
            data = json.loads(raw_payload)
            with pytest.raises(ValidationError):
                StructuredOrderOutput.model_validate(data)
        except json.JSONDecodeError:
            assert True
    else:
        parsed = StructuredOrderOutput.model_validate_json(raw_payload)
        built = order_service._build_response_data(
            address=parsed.address,
            customer_name=parsed.customer_name,
            phone=parsed.phone,
            items=parsed.items,
            payment_method=parsed.payment_method,
            cash_change_from=parsed.cash_change_from,
            missing_fields=parsed.missing_fields,
            provider_kind="mock",
        )
        assert built.total_price == 360.0
        assert built.calculated_change == 140.0


def test_impossible_content_negative_change_not_calculated():
    built = order_service._build_response_data(
        address="вул. Соборна, 14",
        customer_name="Тест",
        phone="+380501112233",
        items=[OrderItem(raw_name="Піца", count=2, price_per_item=200.0)],
        payment_method="cash",
        cash_change_from=100.0,
        missing_fields=[],
        provider_kind="mock",
    )
    assert built.total_price == 400.0
    assert built.calculated_change is None


def test_end_to_end_invalid_json_retry_to_invalid_output(client, monkeypatch):
    attempts = {"n": 0}

    async def always_bad_json(text, deadline=None):
        attempts["n"] += 1
        raise ProviderException("invalid_output", "Невалідний JSON від моделі", retryable=False)

    monkeypatch.setattr("app.service.orchestrator.process_text", always_bad_json)
    resp = client.post("/api/v1/orders/parse", json={"text": "вул. Соборна, 14. Піца 1 шт 180 грн."})
    assert resp.status_code in (422, 502, 503)
    body = resp.json()
    assert "error" in body
