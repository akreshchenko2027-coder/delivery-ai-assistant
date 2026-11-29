import argparse
import json
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description="Порівняння двох прогонів оцінювання")
    parser.add_argument("run_a", type=Path, help="Базовий прогін JSON")
    parser.add_argument("run_b", type=Path, help="Новий прогін JSON")
    args = parser.parse_args()

    a = json.loads(args.run_a.read_text(encoding="utf-8-sig"))
    b = json.loads(args.run_b.read_text(encoding="utf-8-sig"))

    sa, sb = a["summary"], b["summary"]
    print(f"Порівняння: {a['label']} -> {b['label']}")
    print(f"Pass^k rate: {sa['pass_rate_all_k']*100:.1f}% -> {sb['pass_rate_all_k']*100:.1f}%")
    print(f"Attempt acc: {sa['attempt_accuracy']*100:.1f}% -> {sb['attempt_accuracy']*100:.1f}%")
    print(f"Avg latency: {sa['avg_latency_ms']} ms -> {sb['avg_latency_ms']} ms")

    map_a = {r["id"]: r for r in a.get("results", [])}
    map_b = {r["id"]: r for r in b.get("results", [])}

    regressions = []
    improvements = []
    for cid, rb in map_b.items():
        ra = map_a.get(cid)
        if not ra:
            continue
        if ra["pass_all_k"] and not rb["pass_all_k"]:
            regressions.append(cid)
        elif not ra["pass_all_k"] and rb["pass_all_k"]:
            improvements.append(cid)

    print(f"Регресії ({len(regressions)}): {regressions}")
    print(f"Поліпшення ({len(improvements)}): {improvements}")


if __name__ == "__main__":
    main()
