"""Append-only feedback learning (JSONL) and duration posterior updates."""

import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

HumanDecision = Literal["approve", "reject", "override"]


class FeedbackRecord(BaseModel):
    seq: int | None = None
    record_kind: Literal["decision", "parser_outcome"] = "decision"
    human_decision: HumanDecision | None = None
    selected_plan_id: str | None = None
    executed_plan_id: str | None = None
    observed_duration_hours: float | None = Field(default=None, ge=0.0)
    observed_delay_hours: float | None = Field(default=None, ge=0.0)
    observed_cost: float | None = None
    parser_true_type: str | None = None
    parser_predicted_type: str | None = None
    notes: str = ""


def _count_lines(path: Path) -> int:
    if not path.exists():
        return 0
    with path.open(encoding="utf-8") as fh:
        return sum(1 for line in fh if line.strip())


def append_feedback(path: str | Path, record: FeedbackRecord) -> FeedbackRecord:
    """Append one record; history is never overwritten."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    stored = record.model_copy(update={"seq": _count_lines(path) + 1})
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(stored.model_dump(mode="json"), ensure_ascii=False) + "\n")
    return stored


def load_feedback(path: str | Path) -> list[FeedbackRecord]:
    path = Path(path)
    if not path.exists():
        return []
    records = []
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            if line.strip():
                records.append(FeedbackRecord.model_validate_json(line))
    return records


def record_parser_outcome(
    path: str | Path,
    *,
    true_type: str,
    predicted_type: str,
    observed_duration_hours: float | None = None,
) -> FeedbackRecord:
    return append_feedback(
        path,
        FeedbackRecord(
            record_kind="parser_outcome",
            parser_true_type=true_type,
            parser_predicted_type=predicted_type,
            observed_duration_hours=observed_duration_hours,
        ),
    )


def update_duration_posterior(
    prior_mean: float, prior_var: float, observations: list[float]
) -> tuple[float, float]:
    """Normal-Normal update with known observation variance (= prior_var).

    Posterior precision adds one prior-precision unit per observation, so the
    posterior mean is the precision-weighted average of prior and data.
    """
    if prior_var <= 0:
        raise ValueError("prior_var must be positive")
    if not observations:
        return float(prior_mean), float(prior_var)
    prior_precision = 1.0 / prior_var
    post_precision = prior_precision + len(observations) / prior_var
    post_mean = (
        prior_mean * prior_precision + sum(observations) / prior_var
    ) / post_precision
    return float(post_mean), float(1.0 / post_precision)
