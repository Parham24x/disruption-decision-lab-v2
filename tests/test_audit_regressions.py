"""Focused regression tests for all Priority 1-5 audit fixes (issues #1-#26)."""

import json
import math
from pathlib import Path

import numpy as np

from disruption_lab.calibration import calibration_report
from disruption_lab.feedback import (
    FeedbackRecord,
    append_feedback,
    load_duration_observations,
)
from disruption_lab.gate import RiskBudget, evaluate_gate
from disruption_lab.models import (
    DisruptionType,
    GateOutcome,
    NetworkState,
    PlanEvaluation,
    ProbabilisticSignal,
    RecoveryPlan,
    ShipmentAssignment,
)
from disruption_lab.pareto import derive_selection_weights, selection_score
from disruption_lab.parser import parse_message
from disruption_lab.pipeline import run_pipeline
from disruption_lab.planner import BACKUP_VEHICLE_ID, generate_plans
from disruption_lab.replanning import replan
from disruption_lab.scenarios import ScenarioDraw, generate_scenarios
from disruption_lab.simulation import compute_cvar, simulate_plan_scenario

REPO_ROOT = Path(__file__).resolve().parents[1]


def _example_network() -> NetworkState:
    return NetworkState.model_validate(
        json.loads((REPO_ROOT / "examples" / "network.json").read_text(encoding="utf-8"))
    )


def _good_eval(plan_id: str, **overrides) -> PlanEvaluation:
    base = dict(
        plan_id=plan_id,
        reps=200,
        mean_cost=400.0,
        cost_ci_low=390.0,
        cost_ci_high=410.0,
        mean_weighted_delay_hours=0.5,
        p95_delay_hours=2.0,
        cvar95_delay_hours=2.5,
        service_level=0.98,
        service_level_shortfall_prob=0.02,
        tail_risk_probability=0.05,
        unmet_demand_units=0.5,
        pareto_optimal=True,
    )
    base.update(overrides)
    return PlanEvaluation(**base)


def _dummy_plan(plan_id: str, node_inferred: bool = False) -> RecoveryPlan:
    return RecoveryPlan(
        plan_id=plan_id,
        strategy="reroute",
        assignments=[
            ShipmentAssignment(
                vehicle_id="V1",
                source_node_id="D",
                target_node_id="B",
                edge_id="D-B",
                quantity_units=50.0,
                departure_offset_hours=0.0,
            )
        ],
        fixed_cost=0.0,
        feasible=True,
        node_inferred=node_inferred,
    )


# --- Issue #1: CVaR95 equals mean when p95 == 0 ---
def test_cvar95_uses_worst_ceil_5pct_samples() -> None:
    # 99 zeros and 1 sample of 10.0 -> p95 is 0.0, worst ceil(0.05 * 100)=5 samples
    # are [0, 0, 0, 0, 10] -> mean = 2.0 (NOT overall mean 0.1!).
    samples = np.array([0.0] * 99 + [10.0])
    cvar = compute_cvar(samples, alpha=0.95)
    assert math.isclose(cvar, 2.0, rel_tol=1e-9)
    assert cvar > samples.mean() * 10


# --- Issue #2: Probabilistic chance constraint allows safe auto-approval ---
def test_chance_constraint_replaces_zero_unmet_rejection() -> None:
    sig = ProbabilisticSignal(
        type_probabilities={
            DisruptionType.ROUTE_BLOCKAGE: 0.85,
            DisruptionType.VEHICLE_BREAKDOWN: 0.03,
            DisruptionType.DEMAND_SURGE: 0.03,
            DisruptionType.SUPPLIER_DELAY: 0.03,
            DisruptionType.NONE: 0.03,
            DisruptionType.UNKNOWN: 0.03,
        },
        affected_node_id="B",
        severity_mean=0.6,
        severity_sd=0.08,
        duration_mean_hours=4.0,
        duration_sd_hours=1.0,
        confidence=0.80,
    )
    plan = _dummy_plan("p_safe")
    # Small stochastic unmet demand (0.5 units), but P(service < 0.95) = 0.02 <= 0.05.
    ev = _good_eval("p_safe", unmet_demand_units=0.5, service_level_shortfall_prob=0.02)
    decision = evaluate_gate(sig, [plan], [ev])
    assert decision.outcome is GateOutcome.AUTO_APPROVE

    # Violating the default chance constraint P(service < 0.95) > 0.50 must escalate.
    ev_bad_default = _good_eval("p_safe", unmet_demand_units=0.5, service_level_shortfall_prob=0.55)
    decision_bad_default = evaluate_gate(sig, [plan], [ev_bad_default])
    assert decision_bad_default.outcome is GateOutcome.HUMAN_REVIEW

    # Violating an explicit strict chance constraint (0.05, e.g. with safety stock) must escalate.
    ev_bad = _good_eval("p_safe", unmet_demand_units=0.5, service_level_shortfall_prob=0.12)
    strict_cc = RiskBudget(max_service_shortfall_prob=0.05)
    decision_bad = evaluate_gate(sig, [plan], [ev_bad], risk_budget=strict_cc)
    assert decision_bad.outcome is GateOutcome.HUMAN_REVIEW

    # Explicit strict zero-unmet override still rejects when caller asks for it.
    strict_budget = RiskBudget(max_unmet_demand_units=0.0)
    decision_strict = evaluate_gate(sig, [plan], [ev], risk_budget=strict_budget)
    assert decision_strict.outcome is GateOutcome.HUMAN_REVIEW


# --- Issue #3: Missing affected node MUST escalate to HUMAN_REVIEW ---
def test_missing_affected_node_escalates_human_review() -> None:
    sig = ProbabilisticSignal(
        type_probabilities={
            DisruptionType.ROUTE_BLOCKAGE: 0.85,
            DisruptionType.VEHICLE_BREAKDOWN: 0.03,
            DisruptionType.DEMAND_SURGE: 0.03,
            DisruptionType.SUPPLIER_DELAY: 0.03,
            DisruptionType.NONE: 0.03,
            DisruptionType.UNKNOWN: 0.03,
        },
        affected_node_id=None,
        severity_mean=0.7,
        severity_sd=0.08,
        duration_mean_hours=4.0,
        duration_sd_hours=1.0,
        confidence=0.82,
    )
    net = _example_network()
    plans = generate_plans(sig, net)
    assert all(p.node_inferred for p in plans)
    evals = [_good_eval(p.plan_id) for p in plans]
    decision = evaluate_gate(sig, plans, evals)
    assert decision.outcome is GateOutcome.HUMAN_REVIEW
    assert any("affected node" in r.lower() for r in decision.reasons)


# --- Issue #4: UNKNOWN disruption MUST escalate to HUMAN_REVIEW ---
def test_unknown_disruption_escalates_human_review() -> None:
    sig = ProbabilisticSignal(
        type_probabilities={
            DisruptionType.ROUTE_BLOCKAGE: 0.10,
            DisruptionType.VEHICLE_BREAKDOWN: 0.10,
            DisruptionType.DEMAND_SURGE: 0.10,
            DisruptionType.SUPPLIER_DELAY: 0.10,
            DisruptionType.NONE: 0.10,
            DisruptionType.UNKNOWN: 0.50,
        },
        affected_node_id="B",
        severity_mean=0.5,
        severity_sd=0.1,
        duration_mean_hours=3.0,
        duration_sd_hours=1.0,
        confidence=0.45,
    )
    plan = _dummy_plan("p_ok")
    ev = _good_eval("p_ok")
    decision = evaluate_gate(sig, [plan], [ev], confidence_threshold=0.1)
    assert decision.outcome is GateOutcome.HUMAN_REVIEW
    assert any("unknown" in r.lower() for r in decision.reasons)


# --- Issues #6, #7, #8, #9, #10: Simulation realism checks ---
def test_return_leg_and_secondary_and_backup_unavailability() -> None:
    net = _example_network()
    plan_multi = RecoveryPlan(
        plan_id="multi_trip",
        strategy="wait",
        assignments=[
            ShipmentAssignment(
                vehicle_id="V1",
                source_node_id="D",
                target_node_id="A",
                edge_id="D-A",
                quantity_units=40.0,
                departure_offset_hours=0.0,
                priority=1,
            ),
            ShipmentAssignment(
                vehicle_id="V1",
                source_node_id="D",
                target_node_id="B",
                edge_id="D-B",
                quantity_units=50.0,
                departure_offset_hours=0.0,
                priority=2,
            ),
        ],
        fixed_cost=0.0,
        feasible=True,
    )
    base_scen = ScenarioDraw(
        rep_index=0,
        disruption_type=DisruptionType.NONE,
        severity=0.0,
        duration_hours=0.0,
        shared_factor=0.0,
        secondary_disruption=False,
    )
    sec_scen = ScenarioDraw(
        rep_index=0,
        disruption_type=DisruptionType.NONE,
        severity=0.8,
        duration_hours=4.0,
        shared_factor=0.0,
        secondary_disruption=True,
    )
    r_base = simulate_plan_scenario(plan_multi, base_scen, net)
    r_sec = simulate_plan_scenario(plan_multi, sec_scen, net)
    # Secondary disruption strictly increases cost/delay.
    assert r_sec.cost > r_base.cost

    # Backup unavailable delivers zero units on backup leg.
    backup_plan = RecoveryPlan(
        plan_id="bk_only",
        strategy="backup_vehicle",
        use_backup_vehicle=True,
        assignments=[
            ShipmentAssignment(
                vehicle_id=BACKUP_VEHICLE_ID,
                source_node_id="D",
                target_node_id="B",
                edge_id="D-B",
                quantity_units=50.0,
                departure_offset_hours=0.0,
            )
        ],
        fixed_cost=180.0,
        feasible=True,
    )
    unavail_scen = ScenarioDraw(
        rep_index=0,
        disruption_type=DisruptionType.NONE,
        severity=0.0,
        duration_hours=0.0,
        shared_factor=0.0,
        backup_available=False,
    )
    r_unavail = simulate_plan_scenario(backup_plan, unavail_scen, net)
    assert r_unavail.delivered_units == 0.0
    assert r_unavail.unmet_demand_units > 0.0


def test_explicit_edge_and_vehicle_extraction() -> None:
    s1 = parse_message("Heavy flooding washed out edge H-B for 4 hours.")
    assert s1.top_type is DisruptionType.ROUTE_BLOCKAGE
    assert s1.affected_edge_id == "H-B"
    assert s1.affected_node_id == "B"

    s2 = parse_message("خودرو V2 در مسیر فروشگاه ب پنچر شده است و حدود 2 ساعت معطل است.")
    assert s2.top_type is DisruptionType.VEHICLE_BREAKDOWN
    assert s2.affected_vehicle_id == "V2"
    assert s2.affected_node_id == "B"


# --- Issues #13, #14: Expanded lexicon & resolution cues ---
def test_expanded_lexicon_and_temporal_resolution() -> None:
    assert parse_message("مسیر فروشگاه ب بسته شده است.").top_type is DisruptionType.ROUTE_BLOCKAGE
    assert parse_message("ماشین پنچر شده است.").top_type is DisruptionType.VEHICLE_BREAKDOWN
    sig_flood = parse_message("Severe flooding on road to store A.")
    assert sig_flood.top_type is DisruptionType.ROUTE_BLOCKAGE

    # Resolved contrast statements must NOT be counted as active blockages.
    s_fa = parse_message("مسیر فروشگاه ب قبلاً بسته بود ولی باز شده است.")
    assert s_fa.top_type is DisruptionType.NONE
    assert s_fa.resolved_cue_detected is True

    s_en = parse_message("The road to store B was blocked earlier, but it has reopened now.")
    assert s_en.top_type is DisruptionType.NONE
    assert s_en.resolved_cue_detected is True


# --- Issue #12: Cost-derived selection weights ---
def test_derive_selection_weights() -> None:
    net = _example_network()
    w = derive_selection_weights(net)
    assert w.w_cvar > 0
    assert w.w_tail == 200.0
    ev = _good_eval("p1")
    assert selection_score(ev, w) > ev.mean_cost


# --- Issue #16: Split calibration report ---
def test_calibration_report_splits_fit_and_eval() -> None:
    probs = [
        {
            DisruptionType.ROUTE_BLOCKAGE: 0.7,
            DisruptionType.VEHICLE_BREAKDOWN: 0.06,
            DisruptionType.DEMAND_SURGE: 0.06,
            DisruptionType.SUPPLIER_DELAY: 0.06,
            DisruptionType.NONE: 0.06,
            DisruptionType.UNKNOWN: 0.06,
        }
        for _ in range(40)
    ]
    labels = [
        DisruptionType.ROUTE_BLOCKAGE if i % 4 != 0 else DisruptionType.VEHICLE_BREAKDOWN
        for i in range(40)
    ]
    report = calibration_report(probs, labels)
    assert report["status"] == "temperature_calibrated"
    assert report["split_mode"] == "internal_60_40_split"
    assert report["fit_n"] + report["test_n"] == 40
    assert "metrics_fit" in report


# --- Issues #20, #21: Replan in-transit & custom risk budget ---
def test_replan_tracks_in_transit_and_accepts_risk_budget() -> None:
    net = _example_network()
    assign = ShipmentAssignment(
        vehicle_id="V1",
        source_node_id="D",
        target_node_id="A",
        edge_id="D-A",
        quantity_units=20.0,
        departure_offset_hours=0.0,
    )
    # At t=0.5h, D-A (2.0h travel) is still in transit (NOT delivered).
    outcome = replan(
        [assign],
        "The route to store B is blocked for 3 hours.",
        net,
        reps=30,
        seed=7,
        current_time_hours=0.5,
        risk_budget=RiskBudget(min_confidence=0.99),
    )
    assert len(outcome.in_transit_assignments) == 1
    assert len(outcome.completed_assignments) == 0
    assert outcome.in_transit_demand["A"] == 20.0
    assert outcome.remaining_demand["A"] == 20.0
    assert outcome.gate.risk_budget["min_confidence"] == 0.99


# --- Issues #22, #23: Feedback duration priors & human override in pipeline ---
def test_pipeline_feedback_and_override(tmp_path: Path) -> None:
    fb_path = tmp_path / "feedback.jsonl"
    append_feedback(
        fb_path,
        FeedbackRecord(
            record_kind="parser_outcome",
            parser_true_type="route_blockage",
            parser_predicted_type="route_blockage",
            observed_duration_hours=10.0,
        ),
    )
    obs = load_duration_observations(fb_path)
    assert obs["route_blockage"] == [10.0]

    net = _example_network()
    msg = "The route to store B is blocked for about six hours and severity is severe."
    res_no_fb = run_pipeline(msg, net, reps=30, seed=42)
    res_fb = run_pipeline(msg, net, reps=30, seed=42, feedback_path=fb_path)
    assert res_fb.feedback_applied is True
    assert res_fb.signal.duration_mean_hours > res_no_fb.signal.duration_mean_hours

    override_id = res_fb.plans[0].plan_id
    res_ovr = run_pipeline(
        msg,
        net,
        reps=30,
        seed=42,
        human_decision="override",
        override_plan_id=override_id,
    )
    assert res_ovr.status == "overridden_by_human"
    assert res_ovr.executed_plan_id == override_id
    assert len(generate_scenarios(res_fb.signal, net, 5, seed=1)) == 5
