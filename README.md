# Delivery AI Assistant

AI-асистент диспетчера кур'єрської доставки для автоматичного парсингу, валідації та обробки замовлень із неструктурованого тексту.

---

## 🛠 Технологічний стек
* **Мова розробки:** Python 3.14+
* **Фреймворк:** FastAPI (REST API)
* **LLM Integration:** OpenAI-compatible API (Google Gemini 1.5 Flash), custom LLM Gateway (Mock, Real, Recorded modes)
* **Валідація даних:** Pydantic v2 (Schema, Domain Rules, Anti-hallucination checks)
* **База даних:** SQLite (збереження логів та результатів замовлень)
* **Тестування:** Pytest, Asyncio

---

## 🚀 Основні можливості (PR15: Main AI Scenario)
1. **LLM Gateway:** Мульти-провайдерний режим роботи (`mock` для швидких тестів, `real` для API Gemini, `recorded` для відтворення та запису сесій).
2. **3-Layer Validation Pipeline:**
   - **Layer 1 (Schema Validation):** Строгий парсинг Pydantic (`extra="forbid"`).
   - **Layer 2 (Domain Rules):** Перевірка наявності обов'язкових полів (наприклад, обов'язкова адреса для валідного замовлення).
   - **Layer 3 (Content Verification):** Перевірка телефонів та суттєвих даних на відсутність галюцинацій моделей.
3. **Automatic Retry Mechanism:** Автоматичний повторний запит до LLM у разі помилки валідації на першій спробі.
4. **Budgeting & Telemetry:** Контроль щоденного ліміту витрат на API та структуроване логування.

---

## 🚦 Інструкція із запуску

### 1. Налаштування віртуального середовища
```powershell
# Створення та активація venv
python -m venv .venv
.venv\Scripts\activate

# Встановлення залежностей
pip install -r requirements.txt