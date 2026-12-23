"""Risk-controlled deterministic gate (spec section 9.2).

The gate evaluates *all* feasible plans against hard chance/risk constraints,
including explicit escalation rules for unknown disruptions (issue #4) and
missing affected nodes (issue #3).
"""

from collections.abc import Sequence

from pydantic import BaseModel, Field

from disruption_lab.calibration import conformal_threshold
from disruption_lab.models import (
    DisruptionType,
    GateDecision,
    GateOutcome,
    PlanEvaluation,
    ProbabilisticSignal,
    RecoveryPlan,
)
from disruption_lab.pareto import SelectionWeights, selection_score

DEFAULT_MAX_SERVICE_SHORTFALL_PROB = 0.10


class RiskBudget(BaseModel):
    min_confidence: float = Field(default=0.55, ge=0.0, le=1.0)
    max_tail_risk: float = Field(default=0.25, ge=0.0, le=1.0)
    min_service_level: float = Field(default=0.80, ge=0.0, le=1.0)
    # Project design default (not pre-registered): earlier prototypes used 0.05
    # (strict) and v2 temporarily loosened to 0.50 for zero-safety-stock
    # nominal dispatch. Standardized at 0.10 paired with epsilon-derived
    # safety-sized planned quantities in planner._effective_demand. Callers
    # may still pass stricter values (e.g. 0.05) explicitly.
    max_service_shortfall_prob: float = Field(
        default=DEFAULT_MAX_SERVICE_SHORTFALL_PROB, ge=0.0, le=1.0
    )
    max_cvar95_delay_hours: float = Field(default=5.0, ge=0.0)
    max_fixed_cost: float = Field(default=600.0, ge=0.0)
    max_unmet_demand_units: float | None = Field(default=None, ge=0.0)


DEFAULT_RISK_BUDGET = RiskBudget()


def _violations(plan: RecoveryPlan, ev: PlanEvaluation, budget: RiskBudget) -> list[str]:
    out: list[str] = []
    if ev.tail_risk_probability > budget.max_tail_risk:
        out.append(
            f"tail risk {ev.tail_risk_probability:.2f} exceeds budget {budget.max_tail_risk:.2f}"
        )
    if ev.service_level < budget.min_service_level:
        out.append(
            f"service level {ev.service_level:.2f} below minimum {budget.min_service_level:.2f}"
        )
    if ev.service_level_shortfall_prob > budget.max_service_shortfall_prob:
        out.append(
            f"service shortfall prob {ev.service_level_shortfall_prob:.2f} exceeds "
            f"chance-constraint budget {budget.max_service_shortfall_prob:.2f}"
        )
    if ev.cvar95_delay_hours > budget.max_cvar95_delay_hours:
        out.append(
            f"CVaR95 delay {ev.cvar95_delay_hours:.2f}h exceeds budget "
            f"{budget.max_cvar95_delay_hours:.2f}h"
        )
    if plan.fixed_cost > budget.max_fixed_cost:
        out.append(f"fixed cost {plan.fixed_cost:.1f} exceeds budget {budget.max_fixed_cost:.1f}")
    if (
        budget.max_unmet_demand_units is not None
        and ev.unmet_demand_units > budget.max_unmet_demand_units
    ):
        out.append(
            f"unmet demand {ev.unmet_demand_units:.1f} units exceeds budget "
            f"{budget.max_unmet_demand_units:.1f}"
        )
    return out


def _is_severe(ev: PlanEvaluation) -> bool:
    return ev.service_level < 0.5 or ev.tail_risk_probability > 0.9


def _uses_broken_vehicle(plan: RecoveryPlan, signal: ProbabilisticSignal) -> bool:
    broken: set[str] = set()
    p_break = signal.type_probabilities.get(DisruptionType.VEHICLE_BREAKDOWN, 0.0)
    if (
        signal.top_type is DisruptionType.VEHICLE_BREAKDOWN or p_break >= 0.40
    ) and signal.affected_vehicle_id:
        broken.add(signal.affected_vehicle_id)
    for sec in signal.secondary_disruptions:
        if sec.disruption_type is DisruptionType.VEHICLE_BREAKDOWN and sec.affected_vehicle_id:
            broken.add(sec.affected_vehicle_id)
    if not broken:
        return False
    return any(a.vehicle_id in broken for a in plan.assignments)


def evaluate_gate(
    signal: ProbabilisticSignal,
    plans: list[RecoveryPlan],
    evaluations: list[PlanEvaluation],
    risk_budget: RiskBudget | None = None,
    confidence_threshold: float | None = None,
    weights: SelectionWeights | None = None,
) -> GateDecision:
    budget = risk_budget or DEFAULT_RISK_BUDGET
    threshold = budget.min_confidence if confidence_threshold is None else confidence_threshold
    feasible = [p for p in plans if p.feasible]
    budget_dict = {k: float(v) for k, v in budget.model_dump().items() if v is not None}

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

    # Mandatory safety escalations (issues #3 and #4).
    mandatory_review_reasons: list[str] = []
    if signal.top_type is DisruptionType.UNKNOWN or (
        signal.type_probabilities.get(DisruptionType.UNKNOWN, 0.0) >= 0.40
    ):
        mandatory_review_reasons.append(
            "disruption type is unknown; human review required before execution"
        )
    if signal.top_type is not DisruptionType.NONE and (
        signal.affected_node_id is None or any(p.node_inferred for p, _, _ in scored)
    ):
        mandatory_review_reasons.append(
            "affected node could not be identified from message; "
            "human review required instead of guessing"
        )
    if signal.is_compound or signal.secondary_disruptions:
        sec_desc = ", ".join(
            f"{ev.disruption_type.value}"
            + (f"@{ev.affected_node_id}" if ev.affected_node_id else "")
            for ev in signal.secondary_disruptions
        )
        detail = f" ({sec_desc})" if sec_desc else ""
        mandatory_review_reasons.append(
            f"compound/multi-disruption alert detected{detail}; "
            "human review required before execution"
        )

    passing = [(p, e) for p, e, v in scored if not v]
    if passing:
        healthy_passing = [(p, e) for p, e in passing if not _uses_broken_vehicle(p, signal)]
        pool = healthy_passing or passing
        pareto_passing = [(p, e) for p, e in pool if e.pareto_optimal]
        candidates = pareto_passing or pool
        selected_plan, selected_ev = min(candidates, key=lambda pe: selection_score(pe[1], weights))
        score = selection_score(selected_ev, weights)
        reasons = [
            f"selected plan {selected_plan.plan_id} passes all risk constraints "
            f"(tail risk {selected_ev.tail_risk_probability:.2f} <= {budget.max_tail_risk:.2f}, "
            f"service {selected_ev.service_level:.2f} >= {budget.min_service_level:.2f}, "
            f"shortfall {selected_ev.service_level_shortfall_prob:.2f} <= "
            f"{budget.max_service_shortfall_prob:.2f}, "
            f"CVaR95 {selected_ev.cvar95_delay_hours:.2f}h <= "
            f"{budget.max_cvar95_delay_hours:.2f}h)",
            f"selection score {score:.1f} is the lowest among passing "
            f"{'Pareto ' if pareto_passing else ''}plans",
        ]
        if mandatory_review_reasons:
            reasons.extend(mandatory_review_reasons)
            return GateDecision(
                outcome=GateOutcome.HUMAN_REVIEW,
                selected_plan_id=selected_plan.plan_id,
                reasons=reasons,
                risk_budget=budget_dict,
                evaluated_plan_ids=evaluated_ids,
            )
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

    non_severe = [pev for pev in scored if not _is_severe(pev[1])]
    if not non_severe:
        return GateDecision(
            outcome=GateOutcome.BLOCK,
            selected_plan_id=None,
            reasons=[
                "every feasible plan violates a severe safety constraint "
                "(service level < 0.50 or tail risk > 0.90); execution is blocked",
                *mandatory_review_reasons,
            ],
            risk_budget=budget_dict,
            evaluated_plan_ids=evaluated_ids,
        )

    # Prefer plans that avoid known broken vehicles when healthy options exist;
    # then fewest violated constraints first, then lowest selection score.
    healthy_non_severe = [pev for pev in non_severe if not _uses_broken_vehicle(pev[0], signal)]
    review_pool = healthy_non_severe or non_severe
    least_bad_plan, least_bad_ev, least_bad_violations = min(
        review_pool,
        key=lambda pev: (len(pev[2]), selection_score(pev[1], weights)),
    )
    reasons = [
        "no plan passes all risk constraints",
        f"least-bad feasible plan is {least_bad_plan.plan_id} "
        f"(score {selection_score(least_bad_ev, weights):.1f})",
        *least_bad_violations,
        *mandatory_review_reasons,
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
    """Calibrate the confidence cutoff from validation nonconformity scores."""
    if not nonconformity_scores:
        return default_threshold, False
    quantile = conformal_threshold(list(nonconformity_scores), alpha)
    cutoff = min(1.0, max(0.0, 1.0 - quantile))
    return cutoff, True
