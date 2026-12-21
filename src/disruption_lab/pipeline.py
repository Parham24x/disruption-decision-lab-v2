"""End-to-end pipeline: message -> signal -> plans -> simulation -> gate."""

import json
from pathlib import Path

from pydantic import BaseModel, Field

from disruption_lab.gate import RiskBudget, evaluate_gate
from disruption_lab.models import (
    GateDecision,
    GateOutcome,
    NetworkState,
    PlanEvaluation,
    ProbabilisticSignal,
    RecoveryPlan,
)
from disruption_lab.pareto import mark_pareto
from disruption_lab.parser import parse_message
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
            "evaluations": [e.model_dump(mode="json") for e in self.evaluations],
        }


def _resolve_status(
    gate: GateDecision, human_decision: str | None
) -> tuple[str, str | None]:
    if human_decision is not None and human_decision not in {"approve", "reject"}:
        raise ValueError("human_decision must be 'approve', 'reject', or None")
    if gate.outcome is GateOutcome.BLOCK:
        return "blocked", None
    if human_decision == "reject":
        return "rejected_by_human", None
    if gate.outcome is GateOutcome.AUTO_APPROVE:
        return "auto_approved", gate.selected_plan_id
    # HUMAN_REVIEW
    if human_decision == "approve":
        return "approved_by_human", gate.selected_plan_id
    return "awaiting_human_review", None


def run_pipeline(
    message: str,
    network: NetworkState,
    reps: int = 500,
    seed: int = 42,
    human_decision: str | None = None,
    risk_budget: RiskBudget | None = None,
    confidence_threshold: float | None = None,
    audit_path: str | Path | None = None,
    max_plans: int = 24,
) -> PipelineResult:
    signal = parse_message(message)
    plans = generate_plans(signal, network, max_plans=max_plans)
    scenarios = generate_scenarios(signal, network, reps, seed)
    evaluations = mark_pareto(evaluate_plans(plans, scenarios, network))
    gate = evaluate_gate(signal, plans, evaluations, risk_budget, confidence_threshold)
    status, executed = _resolve_status(gate, human_decision)
    result = PipelineResult(
        signal=signal,
        plans=plans,
        evaluations=evaluations,
        pareto_plan_ids=[e.plan_id for e in evaluations if e.pareto_optimal],
        gate=gate,
        status=status,
        executed_plan_id=executed,
        human_decision=human_decision,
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
        }
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
    return result
