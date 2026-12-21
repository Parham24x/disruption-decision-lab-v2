"""Pareto and risk-gate tests (Phase 6)."""

from disruption_lab.gate import conformal_confidence_threshold, evaluate_gate
from disruption_lab.models import (
    DisruptionType,
    GateOutcome,
    PlanEvaluation,
    ProbabilisticSignal,
    RecoveryPlan,
)
from disruption_lab.pareto import mark_pareto


def _ev(plan_id, cost, cvar=2.0, tail=0.1, service=0.92, unmet=0.0):
    return PlanEvaluation(
        plan_id=plan_id,
        reps=100,
        mean_cost=cost,
        cost_ci_low=cost - 5,
        cost_ci_high=cost + 5,
        mean_weighted_delay_hours=1.0,
        p95_delay_hours=max(0.0, cvar - 0.5),
        cvar95_delay_hours=cvar,
        service_level=service,
        tail_risk_probability=tail,
        unmet_demand_units=unmet,
    )


def _plan(plan_id, fixed=0.0, feasible=True):
    return RecoveryPlan(
        plan_id=plan_id,
        strategy="wait",
        assignments=[],
        fixed_cost=fixed,
        feasible=feasible,
        infeasibility_reasons=[] if feasible else ["test infeasible"],
    )


def _signal(confidence=0.9):
    return ProbabilisticSignal(
        type_probabilities={
            DisruptionType.ROUTE_BLOCKAGE: 0.9,
            DisruptionType.UNKNOWN: 0.1,
        },
        affected_node_id="B",
        severity_mean=0.8,
        severity_sd=0.1,
        duration_mean_hours=6.0,
        duration_sd_hours=1.0,
        confidence=confidence,
        source="rules",
        raw_text="test",
    )


def test_pareto_marks_dominated_plan():
    good = _ev("good", cost=100, cvar=1.0, tail=0.05, service=0.99)
    bad = _ev("bad", cost=200, cvar=4.0, tail=0.4, service=0.85, unmet=5.0)
    marked = {e.plan_id: e.pareto_optimal for e in mark_pareto([good, bad])}
    assert marked["good"] is True
    assert marked["bad"] is False


def test_gate_selects_safe_plan_b_over_cheaper_unsafe_plan_a():
    """Deterministic regression: the v1 flaw (cheapest unsafe plan) is fixed."""
    plan_a = _plan("A")
    plan_b = _plan("B")
    ev_a = _ev("A", cost=300, cvar=4.0, tail=0.40, service=0.95)
    ev_b = _ev("B", cost=360, cvar=2.0, tail=0.10, service=0.92)
    evaluations = mark_pareto([ev_a, ev_b])
    decision = evaluate_gate(_signal(), [plan_a, plan_b], evaluations)
    assert decision.selected_plan_id == "B"
    assert decision.outcome is GateOutcome.AUTO_APPROVE
    assert set(decision.evaluated_plan_ids) == {"A", "B"}


def test_gate_escalates_on_low_confidence():
    plan_b = _plan("B")
    ev_b = _ev("B", cost=360, cvar=2.0, tail=0.10, service=0.92)
    decision = evaluate_gate(_signal(confidence=0.3), [plan_b], mark_pareto([ev_b]))
    assert decision.outcome is GateOutcome.HUMAN_REVIEW
    assert decision.selected_plan_id == "B"
    assert any("confidence" in r for r in decision.reasons)


def test_gate_blocks_when_no_feasible_plan():
    decision = evaluate_gate(_signal(), [], [])
    assert decision.outcome is GateOutcome.BLOCK
    assert decision.selected_plan_id is None


def test_gate_blocks_when_all_plans_severely_unsafe():
    plan = _plan("risky")
    ev = _ev("risky", cost=100, cvar=9.0, tail=0.95, service=0.2)
    decision = evaluate_gate(_signal(), [plan], [ev])
    assert decision.outcome is GateOutcome.BLOCK
    assert decision.selected_plan_id is None


def test_gate_human_review_least_bad_when_none_pass():
    plan = _plan("weak")
    ev = _ev("weak", cost=100, cvar=3.0, tail=0.30, service=0.70)
    decision = evaluate_gate(_signal(), [plan], [ev])
    assert decision.outcome is GateOutcome.HUMAN_REVIEW
    assert decision.selected_plan_id == "weak"
    assert decision.reasons  # human-readable reasons with numbers


def test_gate_ignores_infeasible_plans():
    bad = _plan("bad", feasible=False)
    good = _plan("good")
    ev_good = _ev("good", cost=200)
    decision = evaluate_gate(_signal(), [bad, good], [ev_good])
    assert decision.selected_plan_id == "good"
    assert "bad" not in decision.evaluated_plan_ids


def test_conformal_threshold_fallback_and_calibrated():
    thr, calibrated = conformal_confidence_threshold(None)
    assert thr == 0.55 and calibrated is False
    scores = [0.05 * i for i in range(1, 101)]  # up to ~5, clipped by caller data in practice
    thr2, calibrated2 = conformal_confidence_threshold(scores, alpha=0.1)
    assert calibrated2 is True
    assert 0.0 <= thr2 <= 1.0
