"""Planner tests (Phase 4)."""

import json
from pathlib import Path

from disruption_lab import planner
from disruption_lab.models import DisruptionType, NetworkState, ProbabilisticSignal
from disruption_lab.parser import parse_message

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def _network() -> NetworkState:
    data = json.loads((EXAMPLES / "network.json").read_text(encoding="utf-8"))
    return NetworkState.model_validate(data)


def _signal() -> ProbabilisticSignal:
    text = (EXAMPLES / "message_fa.txt").read_text(encoding="utf-8")
    return parse_message(text)


def test_planner_generates_parameterized_strategies():
    plans = planner.generate_plans(_signal(), _network())
    strategies = {p.strategy for p in plans}
    assert {"wait", "reroute", "backup_vehicle", "split_shipment", "combined"} <= strategies
    assert len(plans) >= 6
    assert all(p.feasible for p in plans)


def test_planner_split_fractions_parameterized():
    plans = planner.generate_plans(_signal(), _network())
    fracs = {p.split_fraction for p in plans if p.split_fraction is not None}
    assert {0.25, 0.5, 0.75} <= fracs


def test_planner_respects_capacity_with_diagnostics():
    network = _network()
    for vehicle in network.vehicles:
        vehicle.capacity_units = 10.0
    diagnostics: list[str] = []
    plans = planner.generate_plans(_signal(), network, diagnostics=diagnostics)
    assert plans == []
    assert diagnostics  # reasons recorded, not silently dropped
    assert any("capacity" in d for d in diagnostics)


def test_planner_respects_blocked_edges():
    network = _network()
    for edge in network.edges:
        if edge.id == "D-B":
            edge.blocked = True
    plans = planner.generate_plans(_signal(), network)
    assert plans, "expected reroute/wait plans to remain feasible"
    for plan in plans:
        if plan.strategy != "wait":
            assert all(a.edge_id != "D-B" for a in plan.assignments)
    assert any(p.strategy == "reroute" for p in plans)
    wait_plans = [p for p in plans if p.strategy == "wait"]
    assert wait_plans
    assert all(
        a.departure_offset_hours > 0 if a.target_node_id == "B" else a.departure_offset_hours >= 0.0
        for p in wait_plans
        for a in p.assignments
    )


def test_solver_backend_available_and_used():
    assert planner.solver_backend() in {"ortools", "pulp", "enumeration"}
    plans = planner.generate_plans(_signal(), _network())
    assert any(p.plan_id.startswith("solver_") for p in plans)


def test_no_negative_quantities_and_quantities_match_demand():
    signal = _signal()
    network = _network()
    plans = planner.generate_plans(signal, network)
    # Quantities are safety-sized (derived from the policy epsilon), so they
    # match the planned quantity, not the nominal demand.
    demand_b = planner._effective_demand(network.node_by_id("B"), network)
    for plan in plans:
        assert all(a.quantity_units > 0 for a in plan.assignments)
        delivered_b = sum(a.quantity_units for a in plan.assignments if a.target_node_id == "B")
        if plan.plan_id.startswith("solver_"):
            assert abs(delivered_b - demand_b) < 1e-6
        elif any(a.target_node_id == "B" for a in plan.assignments):
            assert abs(delivered_b - demand_b) < 1e-6


def test_signal_type_enum_used():
    # Sanity anchor for the parser->planner contract.
    assert _signal().top_type is DisruptionType.ROUTE_BLOCKAGE
