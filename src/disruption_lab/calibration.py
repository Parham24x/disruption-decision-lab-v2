"""Parser calibration metrics and split validation/test temperature scaling."""

import math
from collections.abc import Callable, Iterable, Mapping, Sequence

from disruption_lab.models import DisruptionType


def _top_label(probs: Mapping[DisruptionType, float]) -> DisruptionType:
    return max(probs.items(), key=lambda kv: kv[1])[0]


def bin_ece(confidences: Sequence[float], correct: Sequence[bool], n_bins: int = 10) -> float:
    """Expected calibration error for top-label confidence."""
    if not confidences:
        return 0.0
    ece = 0.0
    n = len(confidences)
    for b in range(n_bins):
        lo, hi = b / n_bins, (b + 1) / n_bins
        idx = [
            i for i, c in enumerate(confidences) if lo <= c < hi or (b == n_bins - 1 and c == 1.0)
        ]
        if not idx:
            continue
        acc = sum(1.0 for i in idx if correct[i]) / len(idx)
        conf = sum(confidences[i] for i in idx) / len(idx)
        ece += (len(idx) / n) * abs(acc - conf)
    return float(ece)


def compute_metrics(
    predicted: Sequence[Mapping[DisruptionType, float]],
    true_types: Sequence[DisruptionType],
    predicted_duration_hours: Sequence[float] | None = None,
    true_duration_hours: Sequence[float | None] | None = None,
) -> dict[str, float]:
    """Accuracy, multiclass Brier score, ECE and duration MAE."""
    if len(predicted) != len(true_types):
        raise ValueError("predicted and true_types must have the same length")
    n = len(true_types)
    if n == 0:
        return {"n": 0, "accuracy": 0.0, "brier": 0.0, "ece": 0.0, "duration_mae": 0.0}
    types = list(DisruptionType)
    correct = [_top_label(p) == t for p, t in zip(predicted, true_types, strict=True)]
    accuracy = sum(correct) / n
    brier = 0.0
    for probs, true in zip(predicted, true_types, strict=True):
        brier += sum((probs.get(t, 0.0) - (1.0 if t is true else 0.0)) ** 2 for t in types)
    brier /= n
    confidences = [max(p.values()) if p else 0.0 for p in predicted]
    ece = bin_ece(confidences, correct)
    duration_mae = 0.0
    if predicted_duration_hours is not None and true_duration_hours is not None:
        errs = [
            abs(float(p) - float(t))
            for p, t in zip(predicted_duration_hours, true_duration_hours, strict=True)
            if t is not None
        ]
        duration_mae = sum(errs) / len(errs) if errs else 0.0
    return {
        "n": n,
        "accuracy": float(accuracy),
        "brier": float(brier),
        "ece": float(ece),
        "duration_mae": float(duration_mae),
    }


def evaluate_messages(
    rows: Iterable[Mapping],
    parse_fn: Callable[[str], object],
) -> dict[str, float]:
    """Run a parser over dataset rows and return calibration metrics."""
    predicted: list[Mapping[DisruptionType, float]] = []
    true_types: list[DisruptionType] = []
    pred_dur: list[float] = []
    true_dur: list[float | None] = []
    for row in rows:
        signal = parse_fn(str(row["text"]))
        predicted.append(signal.type_probabilities)  # type: ignore[attr-defined]
        true_types.append(DisruptionType(str(row["true_type"])))
        pred_dur.append(float(signal.duration_mean_hours))  # type: ignore[attr-defined]
        raw = row.get("true_duration_hours")
        true_dur.append(float(raw) if raw not in (None, "", "nan") else None)
    return compute_metrics(predicted, true_types, pred_dur, true_dur)


def apply_temperature(
    probs: Mapping[DisruptionType, float], temperature: float
) -> dict[DisruptionType, float]:
    if temperature <= 0:
        raise ValueError("temperature must be positive")
    scaled = {t: max(p, 1e-12) ** (1.0 / temperature) for t, p in probs.items()}
    total = sum(scaled.values())
    return {t: v / total for t, v in scaled.items()}


def fit_temperature(
    predicted: Sequence[Mapping[DisruptionType, float]],
    true_types: Sequence[DisruptionType],
) -> float:
    """Grid-search a temperature that minimises multiclass Brier score."""
    best_t, best_brier = 1.0, math.inf
    for cand in [0.5, 0.75, 1.0, 1.25, 1.5, 2.0, 2.5, 3.0]:
        calibrated = [apply_temperature(p, cand) for p in predicted]
        brier = compute_metrics(calibrated, true_types)["brier"]
        if brier < best_brier:
            best_brier, best_t = brier, cand
    return best_t


def conformal_threshold(scores: Sequence[float], alpha: float) -> float:
    """Split-conformal-style empirical quantile of nonconformity scores."""
    if not scores:
        raise ValueError("scores must not be empty")
    if not 0.0 < alpha < 1.0:
        raise ValueError("alpha must be in (0, 1)")
    ordered = sorted(scores)
    n = len(ordered)
    rank = math.ceil((n + 1) * (1.0 - alpha))
    idx = min(max(rank, 1), n) - 1
    return float(ordered[idx])


def _split_fit_test(
    predicted: Sequence[Mapping[DisruptionType, float]],
    true_types: Sequence[DisruptionType],
) -> tuple[
    list[Mapping[DisruptionType, float]],
    list[DisruptionType],
    list[Mapping[DisruptionType, float]],
    list[DisruptionType],
]:
    """Deterministic stratified-like alternating split (60% fit / 40% eval)."""
    fit_p: list[Mapping[DisruptionType, float]] = []
    fit_t: list[DisruptionType] = []
    eval_p: list[Mapping[DisruptionType, float]] = []
    eval_t: list[DisruptionType] = []
    for idx, (p, t) in enumerate(zip(predicted, true_types, strict=True)):
        if idx % 5 in {3, 4}:
            eval_p.append(p)
            eval_t.append(t)
        else:
            fit_p.append(p)
            fit_t.append(t)
    return fit_p, fit_t, eval_p, eval_t


def calibration_report(
    predicted: Sequence[Mapping[DisruptionType, float]],
    true_types: Sequence[DisruptionType],
    *,
    test_predicted: Sequence[Mapping[DisruptionType, float]] | None = None,
    test_true_types: Sequence[DisruptionType] | None = None,
) -> dict[str, object]:
    """Fit temperature on validation data and evaluate strictly on held-out test data.

    When explicit ``test_predicted`` / ``test_true_types`` are omitted and at
    least 30 samples are provided, the function internally performs a
    deterministic 60/40 split so temperature scaling is never evaluated
    in-sample (issue #16).
    """
    if (test_predicted is None) != (test_true_types is None):
        raise ValueError("test_predicted and test_true_types must both be given or omitted")

    if test_predicted is not None and test_true_types is not None:
        fit_p, fit_t = list(predicted), list(true_types)
        eval_p, eval_t = list(test_predicted), list(test_true_types)
        split_mode = "explicit_validation_test_split"
    elif len(true_types) >= 30:
        fit_p, fit_t, eval_p, eval_t = _split_fit_test(predicted, true_types)
        split_mode = "internal_60_40_split"
    else:
        return {
            "status": "uncalibrated_insufficient_data",
            "split_mode": "none",
            "metrics_before": compute_metrics(predicted, true_types),
        }

    fit_metrics = compute_metrics(fit_p, fit_t)
    test_before = compute_metrics(eval_p, eval_t)
    temp = fit_temperature(fit_p, fit_t)
    test_cal = [apply_temperature(p, temp) for p in eval_p]
    test_after = compute_metrics(test_cal, eval_t)
    return {
        "status": "temperature_calibrated",
        "split_mode": split_mode,
        "temperature": temp,
        "fit_n": len(fit_t),
        "test_n": len(eval_t),
        "metrics_fit": fit_metrics,
        "metrics_before": test_before,
        "metrics_after": test_after,
    }
