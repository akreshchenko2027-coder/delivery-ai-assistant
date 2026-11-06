# API-контракти системи

## 1. GET /health
Endpoint стану системи.

- **Response (200 OK):**
```json
{
  "status": "ok",
  "version": "0.2.0-dev",
  "provider": "mock",
  "model": "gemini-1.5-flash",
  "mode": "mock",
  "storage": "ok",
  "extra": {"index": "not_loaded (planned PR16)"},
  "uptime_s": 12.5
}
## 2. POST /api/v1/orders/parse
Обробка неструктурованого тексту замовлення.

- **Request Body:**
```json
{
  "text": "Привезіть 2 піци маргарити на Соборну 12, кв 45. Тел: 0971234567, готівка з 500 грн"
}
{
  "request_id": "req-a1b2c3d4",
  "status": "success",
  "data": {
    "address": "Соборна 12, кв 45",
    "customer_name": "Влад",
    "phone": "0971234567",
    "items": [
      {"raw_name": "піца маргарита", "count": 2, "price_per_item": 150.0}
    ],
    "total_price": 300.0,
    "payment_method": "cash",
    "cash_change_from": 500.0,
    "calculated_change": 200.0,
    "maps_url": "https://www.google.com/maps/search/?api=1&query=%D0%A1%D0%BE%D0%B1%D0%BE%D1%80%D0%BD%D0%B0+12%2C+%D0%BA%D0%B2+45"
  }
}
- **Єдиний формат помилки (4xx / 5xx):**
```json
{
  "error": {
    "kind": "provider_unavailable",
    "message": "AI провайдер тимчасово недоступний",
    "retryable": true,
    "request_id": "req-a1b2c3d4"
  }
}