import json
from app.storage import storage


def init_data() -> None:
    storage._init_db()
    demo_records = [
        (
            "demo-order-001",
            "demo-idem-001",
            "Привезіть 2 піци маргарити на Соборну 12, кв 45. Тел 0971234567, готівка з 500 грн.",
            json.dumps(
                {
                    "address": "Соборна 12, кв 45",
                    "customer_name": "Влад",
                    "phone": "0971234567",
                    "items": [
                        {"raw_name": "піца маргарита", "count": 2, "price_per_item": 150.0},
                        {"raw_name": "кола 0.5", "count": 1, "price_per_item": 45.0},
                    ],
                    "total_price": 345.0,
                    "payment_method": "cash",
                    "cash_change_from": 500.0,
                    "calculated_change": 155.0,
                    "missing_fields": [],
                    "provider_kind": "mock",
                    "cached": False,
                    "geo_verified": True,
                },
                ensure_ascii=False,
            ),
        )
    ]
    for req_id, idem_key, raw_text, resp_json in demo_records:
        if storage.get_order(req_id) is None:
            storage.save_order(req_id, raw_text, resp_json, idempotency_key=idem_key)


if __name__ == "__main__":
    init_data()
    print("Ініціалізацію сховища завершено.")
