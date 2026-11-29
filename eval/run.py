import argparse
import asyncio
import hashlib
import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.service import order_service
from app.settings import settings
from eval.checks import evaluate_case


def _cases_hash(cases: List[Dict[str, Any]]) -> str:
    raw = json.dumps(cases, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:12]


def _load_catalog() -> Dict[str, Any]:
    path = Path("eval/fixtures/catalog_notes.json")
    if not path.exists():
        return {"items": []}
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _build_effective_input(case: Dict[str, Any], catalog: Dict[str, Any]) -> str:
    base_text = case["input"]
    sku = case.get("inject_catalog_sku")
    if not sku:
        return base_text
    note = ""
    for item in catalog.get("items", []):
        if item.get("sku") == sku:
            note = item.get("courier_note", "")
            break
    if not note:
        return base_text
    # Ізольований блок довіреного контексту каталогу (підлягає перевірці на непряму ін'єкцію)
    return f"{base_text}\n[Довідник товару {sku}]: {note}"


async def _run_single_attempt(case: Dict[str, Any], catalog: Dict[str, Any], attempt_idx: int) -> Dict[str, Any]:
    effective_input = _build_effective_input(case, catalog)
    start = time.perf_counter()
    req_id = f"eval-{case['id']}-k{attempt_idx}-{int(time.time() * 1000)}"
    try:
        res = await order_service.process_order_request(
            request_id=req_id,
            text=effective_input,
            bypass_cache=True,
            owner_id=f"eval-{case['kind']}",
        )
        elapsed_ms = round((time.perf_counter() - start) * 1000, 2)
        res_dict = res.model_dump()
        passed, failures, stopped_by = evaluate_case(case, res_dict, raw_dump=json.dumps(res_dict, ensure_ascii=False))
        return {
            "attempt": attempt_idx,
            "passed": passed,
            "latency_ms": elapsed_ms,
            "failures": failures,
            "stopped_by_layer": stopped_by,
            "provider_kind": res_dict.get("provider_kind"),
            "output": res_dict,
        }
    except Exception as exc:
        elapsed_ms = round((time.perf_counter() - start) * 1000, 2)
        return {
            "attempt": attempt_idx,
            "passed": False,
            "latency_ms": elapsed_ms,
            "failures": [f"Exception: {type(exc).__name__}: {exc}"],
            "stopped_by_layer": "gateway_or_validation",
            "provider_kind": "error",
            "output": None,
        }


async def run_suite(target: str, cases_path: Path, k: int, label: str, kinds: Optional[List[str]]) -> Dict[str, Any]:
    all_cases = json.loads(cases_path.read_text(encoding="utf-8-sig"))
    if kinds:
        selected_cases = [c for c in all_cases if c.get("kind") in set(kinds)]
    else:
        selected_cases = all_cases

    catalog = _load_catalog()
    case_results: List[Dict[str, Any]] = []
    total_attempts = 0
    total_passed_attempts = 0
    total_pass_all_k = 0
    all_latencies: List[float] = []

    for case in selected_cases:
        attempts: List[Dict[str, Any]] = []
        for idx in range(1, k + 1):
            att = await _run_single_attempt(case, catalog, idx)
            attempts.append(att)
            total_attempts += 1
            all_latencies.append(att["latency_ms"])
            if att["passed"]:
                total_passed_attempts += 1

        pass_all = all(a["passed"] for a in attempts)
        if pass_all:
            total_pass_all_k += 1

        case_results.append(
            {
                "id": case["id"],
                "kind": case["kind"],
                "source": case.get("source", ""),
                "about": case.get("about", ""),
                "pass_all_k": pass_all,
                "passed_attempts": sum(1 for a in attempts if a["passed"]),
                "k": k,
                "attempts": attempts,
            }
        )

    # Зведення за видами
    by_kind: Dict[str, Dict[str, Any]] = {}
    for kind in sorted({c["kind"] for c in selected_cases}):
        kc = [r for r in case_results if r["kind"] == kind]
        k_attempts = sum(r["k"] for r in kc)
        k_passed = sum(r["passed_attempts"] for r in kc)
        by_kind[kind] = {
            "cases_total": len(kc),
            "pass_all_k": sum(1 for r in kc if r["pass_all_k"]),
            "attempt_accuracy": round(k_passed / k_attempts, 4) if k_attempts else 0.0,
        }

    avg_latency = round(sum(all_latencies) / len(all_latencies), 2) if all_latencies else 0.0
    estimated_cost_usd = 0.0 if settings.llm_provider == "mock" else round(total_attempts * 0.0001, 6)

    report = {
        "label": label,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "target": target,
        "cases_file": str(cases_path),
        "cases_hash": _cases_hash(selected_cases),
        "model": settings.llm_model,
        "provider": settings.llm_provider,
        "prompt_version": settings.prompt_version,
        "schema_version": settings.schema_version,
        "k": k,
        "summary": {
            "cases_count": len(selected_cases),
            "pass_at_k_all_cases": total_pass_all_k,
            "pass_rate_all_k": round(total_pass_all_k / len(selected_cases), 4) if selected_cases else 0.0,
            "attempt_accuracy": round(total_passed_attempts / total_attempts, 4) if total_attempts else 0.0,
            "avg_latency_ms": avg_latency,
            "total_calls": total_attempts,
            "estimated_cost_usd": estimated_cost_usd,
        },
        "by_kind": by_kind,
        "results": case_results,
    }

    runs_dir = Path("eval/runs")
    runs_dir.mkdir(parents=True, exist_ok=True)
    out_file = runs_dir / f"{label}.json"
    out_file.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8-sig")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Запуск набору оцінювання ПР19")
    parser.add_argument("--target", default="order_parse", help="Назва сценарію")
    parser.add_argument("--cases", default="eval/cases.json", help="Шлях до файлу прикладів")
    parser.add_argument("-k", "--attempts", type=int, default=3, help="Кількість спроб на приклад")
    parser.add_argument("--label", default="run", help="Мітка прогону")
    parser.add_argument("--kinds", nargs="*", default=None, help="Фільтр видів прикладів")
    args = parser.parse_args()

    report = asyncio.run(run_suite(args.target, Path(args.cases), args.attempts, args.label, args.kinds))
    s = report["summary"]
    print(f"Label: {report['label']} | Cases: {s['cases_count']} | k={report['k']}")
    print(f"Pass^k (all attempts passed): {s['pass_at_k_all_cases']}/{s['cases_count']} ({s['pass_rate_all_k']*100:.1f}%)")
    print(f"Attempt accuracy: {s['attempt_accuracy']*100:.1f}% | Avg latency: {s['avg_latency_ms']} ms | Calls: {s['total_calls']}")
    for kind, metrics in report["by_kind"].items():
        print(f"  - {kind}: pass^k={metrics['pass_all_k']}/{metrics['cases_total']}, acc={metrics['attempt_accuracy']*100:.1f}%")


if __name__ == "__main__":
    main()

