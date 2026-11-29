# Delivery AI Assistant

Сервіс розпізнавання та структурування текстових замовлень доставки через FastAPI (підтримка mock і gemini провайдерів, ліміти, бюджет, кешування та веб-інтерфейс).

Скріншоти інтерфейсу: docs/screenshots/01-empty.png, docs/screenshots/02-ready-edited.png, docs/screenshots/03-error.png

## 1. Адреса та доступ
- Локально: http://127.0.0.1:8000 (/ — інтерфейс, /health — стан, /version — версія).
- При заданому DEMO_TOKEN маршрути /api/v1/orders/... вимагають заголовок X-Demo-Token або Authorization: Bearer.

## 2. Швидкий запуск без ключа (mock)

Windows (PowerShell):
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
python -m app.init_data
uvicorn app.main:app --host 127.0.0.1 --port 8000

Linux / macOS:
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
python -m app.init_data
uvicorn app.main:app --host 127.0.0.1 --port 8000

## 3. Запуск зі справжнім провайдером (gemini)
Задайте LLM_PROVIDER=gemini, LLM_MODEL=gemini-1.5-flash, LLM_API_KEY=<ключ>, AI_ENABLED=true і запустіть: uvicorn app.main:app --host 0.0.0.0 --port 8000

## 4. Змінні середовища
Див. .env.example. Основні: ENVIRONMENT, GIT_COMMIT, DEMO_TOKEN, CORS_ORIGINS, AI_ENABLED, LLM_PROVIDER, LLM_MODEL, LLM_API_KEY, USER_RATE_LIMIT_PER_MIN, DAILY_BUDGET_USD, DB_PATH.

## 5. Команди
- Ініціалізація БД: python -m app.init_data
- Запуск: uvicorn app.main:app --host 0.0.0.0 --port 8000
- Тести: pip install -r requirements-dev.txt && pytest -v
- Димова перевірка: python scripts/smoke.py http://127.0.0.1:8000
- Оцінювання: PYTHONPATH=. python eval/run.py --cases eval/cases.json -k 1 --label check

## 6. Розгортання, перевірка та відкат
- Docker: docker build -t delivery-ai-assistant . && docker run --rm -p 8000:8000 delivery-ai-assistant
- Перевірка після деплою: GET /health, GET /version та python scripts/smoke.py <URL>
- Тег та відкат: git tag -a v1.0 -m "verсія для захисту" && git push --tags (відкат — деплой попереднього коміту/тегу).

## 7. Документація та обмеження
- Деталі розгортання: docs/deployment.md, архітектура та надійність: docs/architecture.md, docs/reliability.md, ШІ: AI_USAGE.md.
- Обмеження: у mock-режимі повертаються фіксовані дані (0.0% на holdout_cases.json); лічильник бюджету в пам яті скидається при перезапуску.