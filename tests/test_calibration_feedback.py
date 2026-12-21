"""Calibration metric tests (feedback tests are added in Phase 9)."""

import csv
from pathlib import Path

from disruption_lab.calibration import (
    apply_temperature,
    bin_ece,
    compute_metrics,
    conformal_threshold,
    evaluate_messages,
)
from disruption_lab.models import DisruptionType
from disruption_lab.parser import parse_message

DATA = Path(__file__).resolve().parents[1] / "data" / "parser_messages_fa_en.csv"


def _rows():
    return list(csv.DictReader(DATA.open(encoding="utf-8")))


def test_metrics_in_valid_ranges_on_dataset():
    rows = [r for r in _rows() if r["split"] == "test"]
    metrics = evaluate_messages(rows, parse_message)
    assert 0.0 <= metrics["accuracy"] <= 1.0
    assert 0.0 <= metrics["brier"] <= 2.0
    assert 0.0 <= metrics["ece"] <= 1.0
    assert metrics["duration_mae"] >= 0.0
    assert metrics["n"] == len(rows)


def test_metrics_per_language_on_dataset():
    for lang in ("fa", "en"):
        rows = [r for r in _rows() if r["language"] == lang]
        metrics = evaluate_messages(rows, parse_message)
        assert metrics["n"] == 60
        assert 0.0 <= metrics["accuracy"] <= 1.0


def test_perfect_prediction_has_zero_brier():
    probs = [{t: (1.0 if t is DisruptionType.NONE else 0.0) for t in DisruptionType}]
    metrics = compute_metrics(probs, [DisruptionType.NONE])
    assert metrics["accuracy"] == 1.0
    assert metrics["brier"] == 0.0


def test_bin_ece_zero_for_perfect_confidence():
    assert bin_ece([1.0, 1.0], [True, True]) == 0.0


def test_temperature_scaling_preserves_sum():
    probs = {DisruptionType.ROUTE_BLOCKAGE: 0.8, DisruptionType.UNKNOWN: 0.2}
    scaled = apply_temperature(probs, 2.0)
    assert abs(sum(scaled.values()) - 1.0) < 1e-12
    assert scaled[DisruptionType.ROUTE_BLOCKAGE] < 0.8


def test_conformal_threshold_is_empirical_quantile():
    scores = [float(i) for i in range(1, 101)]
    thr = conformal_threshold(scores, alpha=0.1)
    assert 85.0 <= thr <= 95.0
