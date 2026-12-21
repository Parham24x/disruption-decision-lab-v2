"""Benchmark smoke test with a tiny scenario count (Phase 8)."""

import csv
import json

from disruption_lab.benchmark import ARM_NAMES, run_benchmark


def test_benchmark_smoke_tiny(tmp_path):
    result = run_benchmark(scenarios=6, reps=20, seed=7, out_dir=tmp_path)
    assert {row["arm"] for row in result["arms"]} == set(ARM_NAMES)
    for name in [
        "benchmark_summary.csv",
        "benchmark_scenarios.csv",
        "benchmark.json",
        "benchmark.md",
        "benchmark_cost_service.png",
        "benchmark_risk_escalation.png",
        "parser_calibration.png",
    ]:
        assert (tmp_path / name).exists(), name
    payload = json.loads((tmp_path / "benchmark.json").read_text(encoding="utf-8"))
    assert payload["protocol"]["synthetic"] is True
    assert payload["protocol"]["live_model_used"] is False
    assert payload["protocol"]["scenarios"] == 6
    rows = list(csv.DictReader((tmp_path / "benchmark_scenarios.csv").open(encoding="utf-8")))
    assert len(rows) == 6
