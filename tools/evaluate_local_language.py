"""Evaluate the installed local model using synthetic data in a disposable DB."""
from __future__ import annotations

import argparse
from dataclasses import asdict
from datetime import timedelta
import json
from pathlib import Path
import statistics
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tests.test_support import temporary_sqlite_database
from apps.server.local_language import interpret
from aria_core.db.calendar import add_event, add_task
from aria_core.local_ai import model_name
from aria_core.time_utils import now_local


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    cases = json.loads((ROOT / "tests/fixtures/local_language_cases.json").read_text())
    results = []
    with temporary_sqlite_database():
        start = (now_local() + timedelta(days=1)).replace(hour=9, minute=0, second=0, microsecond=0)
        for title in ("도서관", "치과", "병원", "회식"):
            add_event("evaluation", title, start.isoformat(), (start + timedelta(hours=1)).isoformat())
        for title in ("우유", "세탁", "보고서 제출", "택배"):
            add_task("evaluation", title)
        for index, case in enumerate(cases, 1):
            begun = time.monotonic()
            try:
                proposal = interpret(case["text"], "evaluation")
                actual = asdict(proposal) if proposal else {}
                passed = actual.get("intent") == case["intent"] and (not case["subject"] or case["subject"] in actual.get("subject", ""))
            except Exception as exc:
                actual = {"error": str(exc)}; passed = False
            elapsed = round(time.monotonic() - begun, 3)
            row = {**case, "actual": actual, "passed": passed, "seconds": elapsed}
            results.append(row)
            print(f"{index}/{len(cases)} {'PASS' if passed else 'FAIL'} {elapsed:.2f}s {case['text']} {actual if not passed else ''}", flush=True)
    times = [r["seconds"] for r in results]
    report = {"model": model_name(), "evaluated_at": now_local().isoformat(), "total": len(results),
              "passed": sum(r["passed"] for r in results), "median_seconds": statistics.median(times),
              "p95_seconds": sorted(times)[min(len(times) - 1, int(len(times) * .95))],
              "note": "Synthetic intent/subject evaluation only; does not measure real microphone recognition or guarantee all expressions.",
              "results": results}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({k:v for k,v in report.items() if k != "results"}, ensure_ascii=False))
    return 0 if report["passed"] == len(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
