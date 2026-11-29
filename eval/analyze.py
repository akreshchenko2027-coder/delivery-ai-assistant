import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import asyncio
import json
import random
import statistics
import time
from collections import Counter, defaultdict
from pathlib import Path

from fastapi.testclient import TestClient
from app.main import app
from app.settings import settings
from app.cache import order_cache
from app.reliability import main_breaker, fallback_breaker, geo_breaker, user_rate_limiter, budget_tracker


def percentile(values: list[float], q: float) -> float:
    if not values:
        return 0.0
    if len(values) == 1:
        return round(values[0], 2)
    qs = statistics.quantiles(values, n=20)
    idx = min(len(qs) - 1, max(0, int(q * 20) - 1))
    return round(qs[idx], 2)


def run_benchmark(use_cache: bool, seed: int = 42) -> dict:
    rng = random.Random(seed)
    order_cache.clear()
    user_rate_limiter.reset()
    budget_tracker.reset()
    main_breaker.state = "closed"
    main_breaker.failures.clear()

    settings.cache_enabled = use_cache
    settings.llm_provider = "mock"
    settings.mock_delay_ms = 25
    settings.mock_failure_rate = 0.2
    settings.llm_max_retries = 1
    settings.llm_retry_base_delay_s = 0.02

    base_prompts = [
        "2 піци маргарити на Соборну 12, кв 45, тел 0971234567, готівка з 500",
        "Бургер класичний 1 шт та кола 0.5 на Небесної Сотні 4, картка",
        "Суші сет Філадельфія на Київську 18, тел 0671112233",
        "Хачапурі по-аджарськи 2 шт на Перемоги 7, оплата готівкою",
    ]
    stream = [rng.choice(base_prompts) for _ in range(16)]

    client = TestClient(app)
    t0 = time.monotonic()
    ok_count = 0
    cache_hits = 0
    for text in stream:
        r = client.post("/api/v1/orders/parse", json={"text": text})
        if r.status_code == 200:
            ok_count += 1
            if r.json()["data"].get("cached"):
                cache_hits += 1
    elapsed_ms = round((time.monotonic() - t0) * 1000, 2)
    return {
        "use_cache": use_cache,
        "total_requests": len(stream),
        "succeeded": ok_count,
        "cache_hits": cache_hits,
        "elapsed_ms": elapsed_ms,
    }


def analyze_logs(log_file: Path) -> dict:
    if not log_file.exists():
        return {}

    stage_durations = defaultdict(list)
    failures_by_kind = Counter()
    provider_kinds = Counter()
    llm_attempts_by_req = defaultdict(list)
    total_cost = 0.0
    cache_hits = 0
    cache_misses = 0

    for line in log_file.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        rec = json.loads(line)
        stage = rec.get("stage", "unknown")
        dur = rec.get("duration_ms")
        if isinstance(dur, (int, float)):
            stage_durations[stage].append(float(dur))

        if rec.get("status") == "error" and rec.get("kind"):
            failures_by_kind[rec["kind"]] += 1

        if stage == "llm_call":
            rid = rec.get("request_id")
            llm_attempts_by_req[rid].append(rec)
            if isinstance(rec.get("cost_usd"), (int, float)):
                total_cost += float(rec["cost_usd"])
            if rec.get("status") == "ok" and rec.get("provider_kind"):
                provider_kinds[rec["provider_kind"]] += 1

        if rec.get("event") == "order_cache_hit":
            cache_hits += 1
            provider_kinds["cache"] += 1
        elif rec.get("event") == "orchestration_started":
            cache_misses += 1

    rescued_by_retry = 0
    wasted_retry_cost = 0.0
    for rid, events in llm_attempts_by_req.items():
        had_fail = any(e.get("status") == "error" for e in events)
        had_ok = any(e.get("status") == "ok" for e in events)
        if had_fail and had_ok:
            rescued_by_retry += 1
        elif had_fail and not had_ok:
            wasted_retry_cost += sum(float(e.get("cost_usd") or 0.0) for e in events)

    stage_stats = {
        st: {
            "count": len(vals),
            "p50_ms": percentile(vals, 0.50),
            "p95_ms": percentile(vals, 0.95),
        }
        for st, vals in stage_durations.items()
    }

    return {
        "stage_latency": stage_stats,
        "failures_by_kind": dict(failures_by_kind),
        "provider_kind_distribution": dict(provider_kinds),
        "rescued_by_retry": rescued_by_retry,
        "wasted_retry_cost_usd": round(wasted_retry_cost, 6),
        "cache_hits": cache_hits,
        "cache_misses": cache_misses,
        "total_cost_usd": round(total_cost, 6),
    }


if __name__ == "__main__":
    log_path = Path(settings.log_dir) / settings.log_file
    if log_path.exists():
        log_path.write_text("", encoding="utf-8")

    no_cache_res = run_benchmark(use_cache=False, seed=42)
    with_cache_res = run_benchmark(use_cache=True, seed=42)
    report = analyze_logs(log_path)

    print("=== ПОРІВНЯННЯ ПРОГОНУ БЕЗ КЕШУ ТА З КЕШЕМ (seed=42) ===")
    print(json.dumps({"without_cache": no_cache_res, "with_cache": with_cache_res}, ensure_ascii=False, indent=2))
    print("\n=== АНАЛІЗ СТРУКТУРОВАНОГО ЖУРНАЛУ (logs/app.jsonl) ===")
    print(json.dumps(report, ensure_ascii=False, indent=2))

