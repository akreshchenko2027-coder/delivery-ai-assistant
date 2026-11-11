import json
import os
from datetime import datetime
from app.settings import settings

BUDGET_FILE = "budget_tracker.json"

def check_and_update_budget(cost_usd: float = 0.0):
    today = datetime.now().strftime("%Y-%m-%d")
    data = {"date": today, "spent_usd": 0.0}

    if os.path.exists(BUDGET_FILE):
        try:
            with open(BUDGET_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            pass

    if data.get("date") != today:
        data = {"date": today, "spent_usd": 0.0}

    if data["spent_usd"] + cost_usd > settings.BUDGET_DAILY_USD:
        raise ValueError(f"Daily budget exceeded limit of ${settings.BUDGET_DAILY_USD:.2f}")

    data["spent_usd"] += cost_usd
    with open(BUDGET_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f)