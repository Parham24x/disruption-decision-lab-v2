"""Risk-controlled deterministic gate (spec section 9.2).

The gate evaluates *all* feasible plans against hard chance/risk
constraints. Only plans that already pass may be ranked by the documented
selection score; the score never overrides the risk budget.
"""

from collections.abc import Sequence

from pydantic import BaseModel, Field

from disruption_lab.calibration import conformal_threshold
from disruption_lab.models import (
    GateDecision,
    GateOutcome,
    PlanEvaluation,
    ProbabilisticSignal,
    RecoveryPlan,
)
from disruption_lab.pareto import selection_score


class RiskBudget(BaseModel):
    min_confidence: float = Field(default=0.55, ge=0.0, le=1.0)
    max_tail_risk: float = Field(default=0.25, ge=0.0, le=1.0)
    min_service_level: float = Field(default=0.80, ge=0.0, le=1.0)
    max_cvar95_delay_hours: float = Field(default=5.0, ge=0.0)
    max_fixed_cost: float = Field(default=600.0, ge=0.0)
    max_unmet_demand_units: float = Field(default=0.0, ge=0.0)


DEFAULT_RISK_BUDGET = RiskBudget()


def _violations(
    plan: RecoveryPlan, ev: PlanEvaluation, budget: RiskBudget
) -> list[str]:
    out: list[str] = []
    if ev.tail_risk_probability > budget.max_tail_risk:
        out.append(
            f"tail risk {ev.tail_risk_probability:.2f} exceeds budget "
            f"{budget.max_tail_risk:.2f}"
        )
    if ev.service_level < budget.min_service_level:
        out.append(
            f"service level {ev.service_level:.2f} below minimum "
            f"{budget.min_service_level:.2f}"
        )
    if ev.cvar95_delay_hours > budget.max_cvar95_delay_hours:
        out.append(
            f"CVaR95 delay {ev.cvar95_delay_hours:.2f}h exceeds budget "
            f"{budget.max_cvar95_delay_hours:.2f}h"
        )
    if plan.fixed_cost > budget.max_fixed_cost:
        out.append(
            f"fixed cost {plan.fixed_cost:.1f} exceeds budget {budget.max_fixed_cost:.1f}"
        )
    if ev.unmet_demand_units > budget.max_unmet_demand_units:
        out.append(
            f"unmet demand {ev.unmet_demand_units:.1f} units exceeds budget "
            f"{budget.max_unmet_demand_units:.1f}"
        )
    return out


def _is_severe(ev: PlanEvaluation) -> bool:
    return ev.service_level < 0.5 or ev.tail_risk_probability > 0.9


def evaluate_gate(
    signal: ProbabilisticSignal,
    plans: list[RecoveryPlan],
    evaluations: list[PlanEvaluation],
    risk_budget: RiskBudget | None = None,
    confidence_threshold: float | None = None,
) -> GateDecision:
    budget = risk_budget or DEFAULT_RISK_BUDGET
    threshold = budget.min_confidence if confidence_threshold is None else confidence_threshold
    feasible = [p for p in plans if p.feasible]
    budget_dict = budget.model_dump()

    if not feasible:
        return GateDecision(
            outcome=GateOutcome.BLOCK,
            selected_plan_id=None,
            reasons=["no feasible plan exists; execution is blocked"],
            risk_budget=budget_dict,
            evaluated_plan_ids=[],
        )

    eval_by_id = {e.plan_id: e for e in evaluations}
    scored: list[tuple[RecoveryPlan, PlanEvaluation, list[str]]] = []
    for plan in feasible:
        ev = eval_by_id.get(plan.plan_id)
        if ev is None:
            continue
        scored.append((plan, ev, _violations(plan, ev, budget)))

    evaluated_ids = [p.plan_id for p, _, _ in scored]

    if not scored:
        return GateDecision(
            outcome=GateOutcome.BLOCK,
            selected_plan_id=None,
            reasons=["no feasible plan has a simulation evaluation; execution is blocked"],
            risk_budget=budget_dict,
            evaluated_plan_ids=evaluated_ids,
        )

    passing = [(p, e) for p, e, v in scored if not v]
    if passing:
        pareto_passing = [(p, e) for p, e in passing if e.pareto_optimal]
        candidates = pareto_passing or passing
        selected_plan, selected_ev = min(candidates, key=lambda pe: selection_score(pe[1]))
        score = selection_score(selected_ev)
        reasons = [
            f"selected plan {selected_plan.plan_id} passes all risk constraints "
            f"(tail risk {selected_ev.tail_risk_probability:.2f} <= {budget.max_tail_risk:.2f}, "
            f"service {selected_ev.service_level:.2f} >= {budget.min_service_level:.2f}, "
            f"CVaR95 {selected_ev.cvar95_delay_hours:.2f}h <= "
            f"{budget.max_cvar95_delay_hours:.2f}h)",
            f"selection score {score:.1f} is the lowest among passing "
            f"{'Pareto ' if pareto_passing else ''}plans",
        ]
        if signal.confidence >= threshold:
            reasons.append(
                f"parser confidence {signal.confidence:.2f} >= threshold {threshold:.2f}"
            )
            return GateDecision(
                outcome=GateOutcome.AUTO_APPROVE,
                selected_plan_id=selected_plan.plan_id,
                reasons=reasons,
                risk_budget=budget_dict,
                evaluated_plan_ids=evaluated_ids,
            )
        reasons.append(
            f"parser confidence {signal.confidence:.2f} below threshold "
            f"{threshold:.2f}; human approval required before execution"
        )
        return GateDecision(
            outcome=GateOutcome.HUMAN_REVIEW,
            selected_plan_id=selected_plan.plan_id,
            reasons=reasons,
            risk_budget=budget_dict,
            evaluated_plan_ids=evaluated_ids,
        )

    # No plan passed the hard constraints: exclude severely unsafe plans
    # before selecting the least-bad candidate for human review.
    non_severe = [pev for pev in scored if not _is_severe(pev[1])]
    if not non_severe:
        return GateDecision(
            outcome=GateOutcome.BLOCK,
            selected_plan_id=None,
            reasons=[
                "every feasible plan violates a severe safety constraint "
                "(service level < 0.50 or tail risk > 0.90); execution is blocked"
            ],
            risk_budget=budget_dict,
            evaluated_plan_ids=evaluated_ids,
        )

    least_bad_plan, least_bad_ev, least_bad_violations = min(
        non_severe, key=lambda pev: selection_score(pev[1])
    )
    reasons = [
        "no plan passes all risk constraints",
        f"least-bad feasible plan is {least_bad_plan.plan_id} "
        f"(score {selection_score(least_bad_ev):.1f})",
        *least_bad_violations,
        "human approval required before execution",
    ]
    return GateDecision(
        outcome=GateOutcome.HUMAN_REVIEW,
        selected_plan_id=least_bad_plan.plan_id,
        reasons=reasons,
        risk_budget=budget_dict,
        evaluated_plan_ids=evaluated_ids,
    )


def conformal_confidence_threshold(
    nonconformity_scores: Sequence[float] | None,
    alpha: float = 0.1,
    default_threshold: float = 0.55,
) -> tuple[float, bool]:
    """Calibrate the confidence cutoff from validation nonconformity scores.

    Scores are ``1 - p(true type)`` on validation messages. The cutoff is
    ``1 - conformal_quantile(scores, alpha)``. Returns ``(default, False)``
    when no validation scores exist (uncalibrated). No formal conformal
    guarantee is claimed without exchangeability; see docs/methods.md.
    """
    if not nonconformity_scores:
        return default_threshold, False
    quantile = conformal_threshold(list(nonconformity_scores), alpha)
    cutoff = min(1.0, max(0.0, 1.0 - quantile))
    return cutoff, True
