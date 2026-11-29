import argparse
import os
import sys
import httpx


def main() -> int:
    parser = argparse.ArgumentParser(description="Димова перевірка розгорнутого застосунку")
    parser.add_argument("base_url", help="Базова URL-адреса, наприклад http://127.0.0.1:8000")
    parser.add_argument("--timeout", type=float, default=15.0, help="Таймаут запиту в секундах")
    args = parser.parse_args()

    base = args.base_url.rstrip("/")
    token = os.environ.get("SMOKE_DEMO_TOKEN", "").strip()

    headers = {}
    if token:
        headers["X-Demo-Token"] = token

    with httpx.Client(timeout=args.timeout) as client:
        r_health = client.get(f"{base}/health")
        assert r_health.status_code == 200, f"/health статус {r_health.status_code}"
        h_data = r_health.json()
        assert h_data.get("status") in ("ok", "degraded"), f"Неочікуваний статус /health: {h_data}"

        r_ver = client.get(f"{base}/version")
        assert r_ver.status_code == 200, f"/version статус {r_ver.status_code}"
        v_data = r_ver.json()
        for key in ("commit", "model", "prompt_version"):
            assert key in v_data, f"Відсутнє поле {key} у /version"

        if token:
            r_unauth = client.post(
                f"{base}/api/v1/orders/parse",
                json={"text": "Привезіть 1 піцу на Соборну 10, тел 0971234567"},
            )
            assert r_unauth.status_code == 401, f"Очікували 401 без токена, отримали {r_unauth.status_code}"

        r_parse = client.post(
            f"{base}/api/v1/orders/parse",
            headers=headers,
            json={"text": "Привезіть 2 піци маргарити на Соборну 12, кв 45. Тел 0971234567, готівка з 500 грн."},
        )
        assert r_parse.status_code == 200, f"/api/v1/orders/parse статус {r_parse.status_code}: {r_parse.text}"
        p_data = r_parse.json()
        assert p_data.get("request_id") and p_data.get("data"), "Некоректна структура відповіді parse"

        r_bad = client.post(
            f"{base}/api/v1/orders/parse",
            headers=headers,
            json={"text": "   "},
        )
        assert r_bad.status_code == 422, f"Очікували 422 на некоректному вході, отримали {r_bad.status_code}"

    print("Димова перевірка успішна.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except AssertionError as exc:
        print(f"ПОМИЛКА димової перевірки: {exc}", file=sys.stderr)
        sys.exit(1)
    except httpx.HTTPError as exc:
        print(f"МЕРЕЖЕВА ПОМИЛКА димової перевірки: {exc}", file=sys.stderr)
        sys.exit(2)
