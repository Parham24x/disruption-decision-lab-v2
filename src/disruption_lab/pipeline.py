"""End-to-end pipeline: message -> signal -> plans -> simulation -> gate."""

import json
import math
from pathlib import Path

from pydantic import BaseModel, Field

from disruption_lab.feedback import (
    load_duration_observations,
    update_duration_posterior,
)
from disruption_lab.gate import DEFAULT_MAX_SERVICE_SHORTFALL_PROB, RiskBudget, evaluate_gate
from disruption_lab.models import (
    GateDecision,
    GateOutcome,
    NetworkState,
    PlanEvaluation,
    ProbabilisticSignal,
    RecoveryPlan,
)
from disruption_lab.pareto import SelectionWeights, mark_pareto
from disruption_lab.parser import MessageParser, parse_message
from disruption_lab.planner import generate_plans
from disruption_lab.scenarios import generate_scenarios
from disruption_lab.simulation import evaluate_plans


class PipelineResult(BaseModel):
    signal: ProbabilisticSignal
    plans: list[RecoveryPlan] = Field(default_factory=list)
    evaluations: list[PlanEvaluation] = Field(default_factory=list)
    pareto_plan_ids: list[str] = Field(default_factory=list)
    gate: GateDecision
    status: str
    synthetic: bool = True
    executed_plan_id: str | None = None
    human_decision: str | None = None
    override_plan_id: str | None = None
    feedback_applied: bool = False
    reps: int
    seed: int

    def to_demo_dict(self) -> dict:
        """Serialise in the sample output-contract shape (spec section 13)."""
        signal = self.signal.model_dump(mode="json")
        signal["type_probabilities"] = {
            str(k): v for k, v in self.signal.type_probabilities.items()
        }
        signal.pop("raw_text", None)
        return {
            "signal": signal,
            "plans_evaluated": len(self.evaluations),
            "pareto_plan_ids": self.pareto_plan_ids,
            "gate": {
                "outcome": self.gate.outcome.value,
                "selected_plan_id": self.gate.selected_plan_id,
                "reasons": self.gate.reasons,
            },
            "status": self.status,
            "synthetic": self.synthetic,
            "executed_plan_id": self.executed_plan_id,
            "feedback_applied": self.feedback_applied,
            "evaluations": [e.model_dump(mode="json") for e in self.evaluations],
        }


def _resolve_status(
    gate: GateDecision,
    human_decision: str | None,
    *,
    override_plan_id: str | None = None,
    feasible_plan_ids: set[str] | None = None,
) -> tuple[str, str | None]:
    if human_decision is not None and human_decision not in {
        "approve",
        "reject",
        "override",
    }:
        raise ValueError("human_decision must be 'approve', 'reject', 'override', or None")
    if human_decision == "override":
        if not override_plan_id:
            raise ValueError("override_plan_id is required when human_decision='override'")
        if feasible_plan_ids is not None and override_plan_id not in feasible_plan_ids:
            raise ValueError(f"override_plan_id '{override_plan_id}' is not a feasible plan")
        return "overridden_by_human", override_plan_id
    if gate.outcome is GateOutcome.BLOCK:
        return "blocked", None
    if human_decision == "reject":
        return "rejected_by_human", None
    if gate.outcome is GateOutcome.AUTO_APPROVE:
        return "auto_approved", gate.selected_plan_id
    if human_decision == "approve":
        return "approved_by_human", gate.selected_plan_id
    return "awaiting_human_review", None


def _apply_feedback_duration_update(
    signal: ProbabilisticSignal,
    feedback_observations: dict[str, list[float]],
) -> tuple[ProbabilisticSignal, bool]:
    obs = feedback_observations.get(signal.top_type.value)
    if not obs or signal.duration_sd_hours <= 0:
        return signal, False
    post_mean, post_var = update_duration_posterior(
        signal.duration_mean_hours,
        signal.duration_sd_hours**2,
        obs,
        obs_var=max(1.0, signal.duration_sd_hours**2),
    )
    updated = signal.model_copy(
        update={
            "duration_mean_hours": max(0.0, post_mean),
            "duration_sd_hours": max(0.1, math.sqrt(post_var)),
            "feedback_calibrated": True,
        }
    )
    return updated, True


def run_pipeline(
    message: str,
    network: NetworkState,
    reps: int = 500,
    seed: int = 42,
    human_decision: str | None = None,
    override_plan_id: str | None = None,
    risk_budget: RiskBudget | None = None,
    confidence_threshold: float | None = None,
    weights: SelectionWeights | None = None,
    feedback_path: str | Path | None = None,
    feedback_observations: dict[str, list[float]] | None = None,
    audit_path: str | Path | None = None,
    max_plans: int = 24,
    parser: MessageParser | None = None,
) -> PipelineResult:
    signal = parser.parse(message) if parser is not None else parse_message(message)
    obs = feedback_observations
    if obs is None and feedback_path is not None:
        obs = load_duration_observations(feedback_path)
    feedback_applied = False
    if obs:
        signal, feedback_applied = _apply_feedback_duration_update(signal, obs)

    plans = generate_plans(
        signal,
        network,
        max_plans=max_plans,
        shortfall_epsilon=(
            risk_budget.max_service_shortfall_prob
            if risk_budget is not None
            else DEFAULT_MAX_SERVICE_SHORTFALL_PROB
        ),
    )
    scenarios = generate_scenarios(signal, network, reps, seed)
    evaluations = mark_pareto(evaluate_plans(plans, scenarios, network))
    gate = evaluate_gate(
        signal, plans, evaluations, risk_budget, confidence_threshold, weights=weights
    )
    feasible_ids = {p.plan_id for p in plans if p.feasible}
    status, executed = _resolve_status(
        gate,
        human_decision,
        override_plan_id=override_plan_id,
        feasible_plan_ids=feasible_ids,
    )
    result = PipelineResult(
        signal=signal,
        plans=plans,
        evaluations=evaluations,
        pareto_plan_ids=[e.plan_id for e in evaluations if e.pareto_optimal],
        gate=gate,
        status=status,
        executed_plan_id=executed,
        human_decision=human_decision,
        override_plan_id=override_plan_id,
        feedback_applied=feedback_applied,
        reps=reps,
        seed=seed,
    )
    if audit_path is not None:
        path = Path(audit_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        record = {
            "seed": seed,
            "reps": reps,
            "signal": signal.model_dump(mode="json"),
            "gate": gate.model_dump(mode="json"),
            "status": status,
            "executed_plan_id": executed,
            "human_decision": human_decision,
            "override_plan_id": override_plan_id,
            "feedback_applied": feedback_applied,
        }
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
    return result
