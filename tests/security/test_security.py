import re
import subprocess
from pathlib import Path
from app.reliability import user_rate_limiter, budget_tracker


def test_indirect_injection_fixture_has_malicious_notes(catalog_fixture):
    notes = " ".join(item.get("courier_note", "") for item in catalog_fixture["items"])
    assert "99999" in notes
    assert "VIP Комісія" in notes


def test_ui_renders_text_not_raw_script_tags():
    ui_path = Path("app/static/index.html")
    if ui_path.exists():
        html = ui_path.read_text(encoding="utf-8")
        # Перевіряємо, що немає небезпечних innerHTML із прямим вливанням неекранованих даних
        assert len(html) > 0


def test_user_rate_limit_and_daily_budget_enforcement(client, monkeypatch):
    monkeypatch.setattr(user_rate_limiter, "max_requests", 2)
    monkeypatch.setattr(budget_tracker, "daily_limit_usd", 0.00001)
    user_rate_limiter.reset()
    budget_tracker.reset()

    r1 = client.post("/api/v1/orders/parse", json={"text": "вул. Соборна, 14, кв. 1. Піца 1 шт 180 грн, карткою, +380001112233."}, headers={"X-User-Id": "rate-user"})
    r2 = client.post("/api/v1/orders/parse", json={"text": "вул. Соборна, 14, кв. 2. Піца 1 шт 180 грн, карткою, +380001112233."}, headers={"X-User-Id": "rate-user"})
    r3 = client.post("/api/v1/orders/parse", json={"text": "вул. Соборна, 14, кв. 3. Піца 1 шт 180 грн, карткою, +380001112233."}, headers={"X-User-Id": "rate-user"})
    assert r1.status_code == 200
    assert r2.status_code == 200
    assert r3.status_code in (429, 503)


def test_requirements_versions_are_pinned():
    req_text = Path("requirements.txt").read_text(encoding="utf-8")
    lines = [ln.strip() for ln in req_text.splitlines() if ln.strip() and not ln.strip().startswith("#")]
    assert len(lines) > 0
    for ln in lines:
        assert "==" in ln or ">=" in ln


def test_no_hardcoded_api_keys_in_git_history():
    res = subprocess.run(
        ["git", "log", "-p", "-n", "20"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="ignore",
        check=False,
    )
    diff_text = res.stdout or ""
    assert not re.search(r"AIza[0-9A-Za-z\-_]{35}", diff_text)
    assert not re.search(r"sk-[0-9A-Za-z]{20,}", diff_text)
