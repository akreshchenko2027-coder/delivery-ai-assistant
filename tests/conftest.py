import json
from pathlib import Path
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.storage import storage
from app.cache import order_cache
from app.reliability import (
    main_breaker,
    fallback_breaker,
    geo_breaker,
    rate_limiter,
    budget_tracker,
)
from app.settings import settings


@pytest.fixture(autouse=True)
def clean_state(tmp_path, monkeypatch):
    db_path = tmp_path / "test_orders.db"
    monkeypatch.setattr(storage, "db_path", str(db_path))
    storage.init_db()

    order_cache.clear()
    rate_limiter._events.clear()
    budget_tracker._spent_usd = 0.0
    budget_tracker._day = ""

    for breaker in (main_breaker, fallback_breaker, geo_breaker):
        breaker.state = "closed"
        breaker.failure_count = 0
        breaker.success_count = 0
        breaker.opened_at = None

    monkeypatch.setattr(settings, "ai_enabled", True)
    monkeypatch.setattr(settings, "mock_failure_kind", None)
    monkeypatch.setattr(settings, "user_rate_limit_per_min", 60)
    monkeypatch.setattr(settings, "daily_budget_usd", 10.0)
    yield
    order_cache.clear()


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture
def catalog_fixture():
    path = Path("eval/fixtures/catalog_notes.json")
    return json.loads(path.read_text(encoding="utf-8"))
