"""Targeted unit tests for logic fixes on fix/logic-pareto-workflow."""

from unittest.mock import patch

from disruption_lab.gate import RiskBudget, evaluate_gate
from disruption_lab.models import (
    DisruptionType,
    Edge,
    GateOutcome,
    NetworkState,
    Node,
    PlanEvaluation,
    ProbabilisticSignal,
    RecoveryPlan,
    ShipmentAssignment,
    Vehicle,
)
from disruption_lab.parser import normalize_text, parse_message
from disruption_lab.planner import (
    _est_path_cost,
    generate_plans,
    solve_vehicle_assignment_with_backend,
)
from disruption_lab.scenarios import ScenarioDraw
from disruption_lab.simulation import TAIL_DELAY_THRESHOLD_HOURS, simulate_plan_scenario


def _sample_network(current_time_hours: float = 0.0) -> NetworkState:
    return NetworkState(
        nodes=[
            Node(id="D", kind="depot", inventory_units=300, demand_units=0, dock_capacity=2),
            Node(id="A", kind="store", demand_units=40, deadline_hours=12, dock_capacity=1),
            Node(id="B", kind="store", demand_units=50, deadline_hours=10, dock_capacity=1),
            Node(id="C", kind="store", demand_units=30, deadline_hours=14, dock_capacity=1),
            Node(id="H", kind="hub", demand_units=0, dock_capacity=2),
        ],
        edges=[
            Edge(
                id="D-A",
                source="D",
                target="A",
                travel_mean_hours=2.0,
                travel_sd_hours=0.4,
                cost_per_trip=40,
                capacity_units=100,
            ),
            Edge(
                id="D-B",
                source="D",
                target="B",
                travel_mean_hours=2.5,
                travel_sd_hours=0.5,
                cost_per_trip=50,
                capacity_units=100,
            ),
            Edge(
                id="D-C",
                source="D",
                target="C",
                travel_mean_hours=3.0,
                travel_sd_hours=0.6,
                cost_per_trip=55,
                capacity_units=100,
            ),
            Edge(
                id="D-H",
                source="D",
                target="H",
                travel_mean_hours=1.0,
                travel_sd_hours=0.2,
                cost_per_trip=25,
                capacity_units=100,
            ),
            Edge(
                id="H-B",
                source="H",
                target="B",
                travel_mean_hours=2.0,
                travel_sd_hours=0.4,
                cost_per_trip=45,
                capacity_units=100,
            ),
        ],
        vehicles=[
            Vehicle(
                id="V1", home_node_id="D", capacity_units=60, available_at_hours=0, cost_per_hour=12
            ),
            Vehicle(
                id="V2", home_node_id="D", capacity_units=80, available_at_hours=0, cost_per_hour=15
            ),
        ],
        current_time_hours=current_time_hours,
        backup_vehicle_cost=180,
        split_handling_cost=35,
        delay_penalty_per_unit_hour=2.0,
    )


def _signal(node: str = "B", confidence: float = 0.85) -> ProbabilisticSignal:
    return ProbabilisticSignal(
        type_probabilities={DisruptionType.ROUTE_BLOCKAGE: 0.85, DisruptionType.UNKNOWN: 0.15},
        affected_node_id=node,
        severity_mean=0.8,
        severity_sd=0.1,
        duration_mean_hours=6.0,
        duration_sd_hours=1.0,
        confidence=confidence,
        source="rules",
        raw_text="test",
    )


def _ev(
    plan_id: str,
    cost: float,
    cvar: float = 2.0,
    tail: float = 0.1,
    service: float = 0.92,
    unmet: float = 0.0,
):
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


# ------------------------------------------------------------------
# Parser fixes
# ------------------------------------------------------------------


def test_parser_negation_persian_and_english():
    fa = parse_message("مسیر فروشگاه ب مسدود نیست")
    en = parse_message("Route to store B is not blocked")
    fa_top = max(fa.type_probabilities.items(), key=lambda kv: kv[1])[0]
    en_top = max(en.type_probabilities.items(), key=lambda kv: kv[1])[0]
    assert fa_top is DisruptionType.NONE
    assert en_top is DisruptionType.NONE


def test_parser_persian_normalization_and_word_boundaries():
    assert normalize_text("سفارش\u200cها و تأخیر كالا") == "سفارش ها و تاخیر کالا"

    # "slow" / "below" must NOT trigger severity "low" (0.25)
    sig_slow = parse_message("Traffic is slow on the highway near store B")
    assert sig_slow.severity_mean != 0.70  # "highway" must not trigger "high"
    assert sig_slow.severity_mean != 0.25  # "slow" must not trigger "low"

    # Persian "کمتر" must NOT trigger severity "کم" (0.25)
    sig_fa = parse_message("تاخیر تامین کننده در کمتر از دو ساعت")
    assert sig_fa.severity_mean == 0.45  # default unknown severity

    # "half an hour" should parse to 0.5h
    sig_half = parse_message("Route B blocked for half an hour")
    assert sig_half.duration_mean_hours == 0.5

    # Bare uppercase node fallback works on original text
    sig_node = parse_message("road closed near B for 2 hours")
    assert sig_node.affected_node_id == "B"


# ------------------------------------------------------------------
# Planner fixes
# ------------------------------------------------------------------


def test_planner_templates_cover_full_network():
    net = _sample_network()
    plans = generate_plans(_signal("B"), net)
    assert plans
    store_ids = {n.id for n in net.nodes if n.kind == "store"}
    for plan in plans:
        covered = {a.target_node_id for a in plan.assignments if a.target_node_id in store_ids}
        assert covered == store_ids, f"plan {plan.plan_id} only covered {covered}"


def test_planner_est_path_cost_sums_all_legs():
    net = _sample_network()
    path = [net.edge_by_id("D-H"), net.edge_by_id("H-B")]
    # V1 hourly cost = 12; D-H: 25 + 12*1.0 = 37; H-B: 45 + 12*2.0 = 69 -> total 106
    assert abs(_est_path_cost(net, path, "V1") - 106.0) < 1e-9


def test_planner_solver_fallback_without_pulp_does_not_crash():
    net = _sample_network()
    demands = {"A": 40.0, "B": 50.0, "C": 30.0}
    paths = {
        "A": [net.edge_by_id("D-A")],
        "B": [net.edge_by_id("D-H"), net.edge_by_id("H-B")],
        "C": [net.edge_by_id("D-C")],
    }
    with (
        patch("disruption_lab.planner._solve_ortools", return_value=None),
        patch("disruption_lab.planner._solve_pulp", side_effect=ModuleNotFoundError("pulp")),
    ):
        assigned, backend = solve_vehicle_assignment_with_backend(net, demands, paths)
    assert assigned is not None
    assert backend == "enumeration"


# ------------------------------------------------------------------
# Gate fixes
# ------------------------------------------------------------------


def test_gate_filters_severe_plan_before_least_bad():
    p_severe = RecoveryPlan(
        plan_id="severe", strategy="wait", assignments=[], fixed_cost=0.0, feasible=True
    )
    p_mild = RecoveryPlan(
        plan_id="mild", strategy="reroute", assignments=[], fixed_cost=0.0, feasible=True
    )
    p_missing = RecoveryPlan(
        plan_id="no_eval", strategy="wait", assignments=[], fixed_cost=0.0, feasible=True
    )

    # severe has lower cost & lower score, but service_level < 0.50
    ev_severe = _ev("severe", cost=100, cvar=1.0, tail=0.20, service=0.30, unmet=50.0)
    ev_mild = _ev("mild", cost=500, cvar=3.0, tail=0.40, service=0.72, unmet=10.0)

    decision = evaluate_gate(
        _signal(),
        [p_severe, p_mild, p_missing],
        [ev_severe, ev_mild],
        risk_budget=RiskBudget(),
    )
    assert decision.outcome is GateOutcome.HUMAN_REVIEW
    assert decision.selected_plan_id == "mild"
    assert "no_eval" not in decision.evaluated_plan_ids


# ------------------------------------------------------------------
# Simulation fixes
# ------------------------------------------------------------------


def test_simulation_vehicle_breakdown_affects_only_one_vehicle():
    net = _sample_network()
    plan = RecoveryPlan(
        plan_id="two_veh",
        strategy="reroute",
        assignments=[
            ShipmentAssignment(
                vehicle_id="V1",
                source_node_id="D",
                target_node_id="A",
                edge_id="D-A",
                quantity_units=40,
                departure_offset_hours=0.0,
            ),
            ShipmentAssignment(
                vehicle_id="V2",
                source_node_id="D",
                target_node_id="C",
                edge_id="D-C",
                quantity_units=30,
                departure_offset_hours=0.0,
            ),
        ],
        fixed_cost=0.0,
        feasible=True,
    )
    scenario_bd = ScenarioDraw(
        rep_index=0,
        shared_factor=0.0,
        disruption_type=DisruptionType.VEHICLE_BREAKDOWN,
        affected_node_id="A",
        severity=1.0,
        duration_hours=6.0,
        travel_multipliers={},
        demand_multipliers={},
        service_multiplier=1.0,
    )
    scenario_ok = ScenarioDraw(
        rep_index=0,
        shared_factor=0.0,
        disruption_type=DisruptionType.NONE,
        affected_node_id="A",
        severity=0.0,
        duration_hours=0.0,
        travel_multipliers={},
        demand_multipliers={},
        service_multiplier=1.0,
    )
    res_bd = simulate_plan_scenario(plan, scenario_bd, net)
    res_ok = simulate_plan_scenario(plan, scenario_ok, net)
    # Only V1 gets +3.0h breakdown delay -> cost delta is strictly less than if both broke down.
    v1_delta = net.vehicle_by_id("V1").cost_per_hour * 3.0
    both_delta = (
        net.vehicle_by_id("V1").cost_per_hour + net.vehicle_by_id("V2").cost_per_hour
    ) * 3.0
    assert (res_bd.cost - res_ok.cost) >= v1_delta - 1e-6
    assert (res_bd.cost - res_ok.cost) < both_delta - 1e-6


def test_simulation_zero_delivered_reports_nonzero_delay():
    net = _sample_network()
    empty_plan = RecoveryPlan(
        plan_id="empty", strategy="wait", assignments=[], fixed_cost=0.0, feasible=True
    )
    scenario = ScenarioDraw(
        rep_index=0,
        shared_factor=0.0,
        disruption_type=DisruptionType.ROUTE_BLOCKAGE,
        affected_node_id="B",
        severity=0.8,
        duration_hours=8.0,
        travel_multipliers={},
        demand_multipliers={},
        service_multiplier=1.0,
    )
    res = simulate_plan_scenario(empty_plan, scenario, net)
    assert res.delivered_units == 0.0
    assert res.weighted_delay_hours >= max(TAIL_DELAY_THRESHOLD_HOURS + 1.0, 8.0)
