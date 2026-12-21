"""Parser calibration metrics and simple post-hoc calibration helpers."""

import math
from collections.abc import Callable, Iterable, Mapping, Sequence

from disruption_lab.models import DisruptionType


def _top_label(probs: Mapping[DisruptionType, float]) -> DisruptionType:
    return max(probs.items(), key=lambda kv: kv[1])[0]


def bin_ece(
    confidences: Sequence[float], correct: Sequence[bool], n_bins: int = 10
) -> float:
    """Expected calibration error for top-label confidence."""
    if not confidences:
        return 0.0
    ece = 0.0
    n = len(confidences)
    for b in range(n_bins):
        lo, hi = b / n_bins, (b + 1) / n_bins
        idx = [
            i
            for i, c in enumerate(confidences)
            if lo <= c < hi or (b == n_bins - 1 and c == 1.0)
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
    """Run a parser over dataset rows and return calibration metrics.

    Rows need ``text``, ``true_type`` and optionally ``true_duration_hours``.
    ``parse_fn`` returns an object with ``type_probabilities`` and
    ``duration_mean_hours`` attributes (a ProbabilisticSignal).
    """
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
    """Split-conformal-style empirical quantile of nonconformity scores.

    Returns the ceil((n+1)(1-alpha))-th smallest score (capped at the max).
    No formal coverage guarantee is claimed unless exchangeability of the
    validation scores with future data holds; see docs/methods.md.
    """
    if not scores:
        raise ValueError("scores must not be empty")
    if not 0.0 < alpha < 1.0:
        raise ValueError("alpha must be in (0, 1)")
    ordered = sorted(scores)
    n = len(ordered)
    rank = math.ceil((n + 1) * (1.0 - alpha))
    idx = min(max(rank, 1), n) - 1
    return float(ordered[idx])


def calibration_report(
    predicted: Sequence[Mapping[DisruptionType, float]],
    true_types: Sequence[DisruptionType],
) -> dict[str, object]:
    """Fit temperature when enough validation data exists; else be honest."""
    metrics = compute_metrics(predicted, true_types)
    if len(true_types) >= 30:
        temp = fit_temperature(predicted, true_types)
        calibrated = [apply_temperature(p, temp) for p in predicted]
        cal = compute_metrics(calibrated, true_types)
        return {
            "status": "temperature_calibrated",
            "temperature": temp,
            "metrics_before": metrics,
            "metrics_after": cal,
        }
    return {"status": "uncalibrated_insufficient_data", "metrics_before": metrics}
