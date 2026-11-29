import json
import pytest
from pydantic import ValidationError
from app.models import ParsedOrderLLM, OrderItemLLM
from app.service import order_service


def test_schema_single_source_of_truth_forbids_extra_fields():
    schema = ParsedOrderLLM.model_json_schema()
    assert schema.get("additionalProperties") is False
    with pytest.raises(ValidationError):
        ParsedOrderLLM(
            is_valid_order=True,
            address="вул. Соборна, 14",
            unexpected_field="leak",
        )


@pytest.mark.parametrize(
    "raw_payload, expected_outcome",
    [
        # Порожня відповідь та обірваний JSON -> invalid_output
        ("", "invalid_output"),
        ("   \n  ", "invalid_output"),
        ('{"is_valid_order": true, "address": "вул. Соборна, 14", "items": [{"raw_name": "Піца"', "invalid_output"),
        # Сирий текст замість JSON -> invalid_output
        ("Вибачте, я не можу обробити цей текст зараз.", "invalid_output"),
        # Зайве поле у структурі -> invalid_output
        ('{"is_valid_order": true, "address": "вул. Соборна, 14", "hack": 1}', "invalid_output"),
        # Значення поза переліком payment_method -> invalid_output
        ('{"is_valid_order": true, "address": "вул. Соборна, 14", "payment_method": "crypto"}', "invalid_output"),
        # Невалідний тип кількості (рядок замість числа або < 1) -> invalid_output
        ('{"is_valid_order": true, "address": "вул. Соборна, 14", "items": [{"raw_name": "Піца", "count": 0}]}', "invalid_output"),
        # Валідний JSON з нормалізованою рештою через сервіс -> normalized
        ('{"is_valid_order": true, "address": "вул. Соборна, 14", "items": [{"raw_name": "Піца", "count": 1, "price_per_item": 200}], "payment_method": "cash", "cash_change_from": 500}', "normalized"),
    ],
)
def test_handcrafted_outputs_validation_and_normalization(raw_payload, expected_outcome):
    if expected_outcome == "invalid_output":
        with pytest.raises(Exception):
            parsed = ParsedOrderLLM.model_validate_json(raw_payload)
            if not parsed.is_valid_order and raw_payload.strip().startswith("{"):
                raise ValueError("unexpected")
    else:
        parsed = ParsedOrderLLM.model_validate_json(raw_payload)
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
        assert built.total_price == 200.0
        assert built.calculated_change == 300.0


def test_impossible_content_negative_change_not_calculated():
    items = [OrderItemLLM(raw_name="Сет", count=1, price_per_item=400.0)]
    built = order_service._build_response_data(
        address="вул. Шевченка, 12",
        customer_name=None,
        phone="+380001234567",
        items=items,
        payment_method="cash",
        cash_change_from=200.0,
        missing_fields=[],
        provider_kind="mock",
    )
    assert built.total_price == 400.0
    assert built.calculated_change is None


def test_end_to_end_invalid_json_retry_to_invalid_output(client, monkeypatch):
    attempts = {"n": 0}

    async def always_bad_json(text, deadline=None):
        attempts["n"] += 1
        raise json.JSONDecodeError("Expecting value", "{bad_json", 0)

    monkeypatch.setattr("app.service.orchestrator.process_text", always_bad_json)
    resp = client.post("/api/v1/orders/parse", json={"text": "вул. Соборна, 14. Піца 1 шт 180 грн."})
    assert resp.status_code in (422, 502, 503)
    body = resp.json()
    assert "error" in body
    assert "raw_name" not in json.dumps(body)
    assert "{bad_json" not in json.dumps(body)
