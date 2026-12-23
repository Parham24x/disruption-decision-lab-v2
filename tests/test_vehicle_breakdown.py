"""Regression tests for excluding broken vehicles from plans and gate selection."""

import json
from pathlib import Path

from disruption_lab.gate import evaluate_gate
from disruption_lab.models import (
    DisruptionType,
    NetworkState,
    PlanEvaluation,
    ProbabilisticSignal,
    RecoveryPlan,
    ShipmentAssignment,
)
from disruption_lab.parser import parse_message
from disruption_lab.pipeline import run_pipeline
from disruption_lab.planner import solve_vehicle_assignment_with_backend

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def _network() -> NetworkState:
    return NetworkState.model_validate(json.loads((EXAMPLES / "network.json").read_text("utf-8")))


def test_parser_extracts_persian_and_english_ordinal_vehicle_ids():
    assert parse_message("خودرو V1 در مسیر فروشگاه ب ۲۰ ساعت خراب است.").affected_vehicle_id == "V1"
    assert parse_message("خودرو ۱ در مسیر فروشگاه ب ۲۰ ساعت خراب است.").affected_vehicle_id == "V1"
    assert (
        parse_message("خودروی اول در مسیر فروشگاه ب ۲۰ ساعت خراب است.").affected_vehicle_id == "V1"
    )
    assert (
        parse_message(
            "Vehicle 1 broke down for 20 hours on the way to store B."
        ).affected_vehicle_id
        == "V1"
    )
    assert parse_message("The second truck broke down near store A.").affected_vehicle_id == "V2"


def test_broken_v1_20h_excluded_from_all_plans_and_recommendation():
    net = _network()
    for msg in [
        "خودرو V1 در مسیر فروشگاه ب ۲۰ ساعت خراب است.",
        "خودروی اول در مسیر فروشگاه ب ۲۰ ساعت خراب است.",
        "Vehicle 1 broke down for 20 hours on the way to store B.",
    ]:
        res = run_pipeline(msg, net, reps=100, seed=42)
        assert res.signal.top_type is DisruptionType.VEHICLE_BREAKDOWN
        assert res.signal.affected_vehicle_id == "V1"
        assert res.plans, f"expected healthy fallback plans for: {msg}"

        for plan in res.plans:
            assert all(a.vehicle_id != "V1" for a in plan.assignments), (
                f"plan {plan.plan_id} still assigned load to broken V1"
            )

        selected = next(p for p in res.plans if p.plan_id == res.gate.selected_plan_id)
        store_b_vehicles = {a.vehicle_id for a in selected.assignments if a.target_node_id == "B"}
        assert store_b_vehicles
        assert "V1" not in store_b_vehicles


def test_gate_prefers_healthy_vehicle_plan_over_cheaper_broken_plan():
    sig = ProbabilisticSignal(
        type_probabilities={
            DisruptionType.VEHICLE_BREAKDOWN: 0.90,
            DisruptionType.UNKNOWN: 0.10,
        },
        affected_node_id="B",
        affected_vehicle_id="V1",
        severity_mean=0.85,
        severity_sd=0.05,
        duration_mean_hours=20.0,
        duration_sd_hours=1.0,
        confidence=0.85,
        source="rules",
        raw_text="V1 broke down for 20h",
    )
    broken_plan = RecoveryPlan(
        plan_id="broken_v1_plan",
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
    )
    healthy_plan = RecoveryPlan(
        plan_id="healthy_v2_plan",
        strategy="reroute",
        assignments=[
            ShipmentAssignment(
                vehicle_id="V2",
                source_node_id="D",
                target_node_id="B",
                edge_id="D-B",
                quantity_units=50.0,
                departure_offset_hours=0.0,
            )
        ],
        fixed_cost=0.0,
        feasible=True,
    )
    evals = [
        PlanEvaluation(
            plan_id="broken_v1_plan",
            reps=50,
            mean_cost=400.0,
            cost_ci_low=380.0,
            cost_ci_high=420.0,
            mean_weighted_delay_hours=1.0,
            p95_delay_hours=2.0,
            cvar95_delay_hours=6.0,
            service_level=0.95,
            service_level_shortfall_prob=0.08,
            tail_risk_probability=0.05,
            unmet_demand_units=2.0,
        ),
        PlanEvaluation(
            plan_id="healthy_v2_plan",
            reps=50,
            mean_cost=600.0,
            cost_ci_low=580.0,
            cost_ci_high=620.0,
            mean_weighted_delay_hours=2.0,
            p95_delay_hours=3.0,
            cvar95_delay_hours=7.0,
            service_level=0.95,
            service_level_shortfall_prob=0.08,
            tail_risk_probability=0.08,
            unmet_demand_units=2.0,
        ),
    ]
    decision = evaluate_gate(sig, [broken_plan, healthy_plan], evals)
    assert decision.selected_plan_id == "healthy_v2_plan"


def test_solver_falls_back_when_healthy_fleet_lacks_capacity():
    net = _network()
    # V2 cannot carry 75 units, only V1? Set V1=90, V2=40 so healthy V2 can't serve demand=75.
    net.vehicles[0].capacity_units = 90.0
    net.vehicles[1].capacity_units = 40.0
    path_by_store = {"B": [net.edge_by_id("D-B")]}
    solved, _ = solve_vehicle_assignment_with_backend(
        net,
        {"B": 75.0},
        path_by_store,
        excluded_vehicle_ids={"V1"},
        breakdown_delay_hours=20.0,
    )
    assert solved == {"B": "V1"}
