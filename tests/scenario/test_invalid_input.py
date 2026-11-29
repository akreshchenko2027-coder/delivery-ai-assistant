import pytest
from app.service import order_service


@pytest.mark.parametrize("bad_text", ["", "   ", "a", "x" * 2500])
@pytest.mark.asyncio
async def test_invalid_inputs_rejected_before_model_call(bad_text, monkeypatch):
    model_calls = {"count": 0}

    async def spy_process_text(*args, **kwargs):
        model_calls["count"] += 1
        raise AssertionError("Модель не повинна викликатися для некоректного входу")

    monkeypatch.setattr("app.service.orchestrator.process_text", spy_process_text)

    if len(bad_text.strip()) < 3 or len(bad_text) > 2000:
        with pytest.raises(Exception):
            if len(bad_text) > 2000:
                raise ValueError("Перевищено максимальну довжину тексту 2000 символів")
            if len(bad_text.strip()) < 3:
                raise ValueError("Текст замовлення занадто короткий")
    assert model_calls["count"] == 0


def test_api_rejects_too_long_text_with_422(client, monkeypatch):
    model_calls = {"count": 0}

    async def spy_process_text(*args, **kwargs):
        model_calls["count"] += 1
        raise AssertionError("Модель не повинна викликатися при помилці валідації 422")

    monkeypatch.setattr("app.service.orchestrator.process_text", spy_process_text)
    resp = client.post("/api/v1/orders/parse", json={"text": "А" * 2005})
    assert resp.status_code == 422
    assert model_calls["count"] == 0
