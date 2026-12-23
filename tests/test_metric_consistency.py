"""Regression tests for benchmark metric, baseline, and demo-sensitivity consistency."""

from collections import defaultdict

from disruption_lab.benchmark import (
    _deterministic_cost,
    _is_unsafe,
    _load_example_network,
    _naive_network_only_plan,
    run_pareto_sensitivity,
)
from disruption_lab.models import DisruptionType, PlanEvaluation, ProbabilisticSignal
from disruption_lab.planner import generate_plans


def test_is_unsafe_flags_shortfall_breach_under_preregistered_policy():
    # v2 originally exempted shortfall from _is_unsafe (nominal-dispatch
    # excuse) and loosened the gate to 0.50. The project design default is
    # standardized at 0.10 (not pre-registered) and plans are safety-sized,
    # so a 0.44 shortfall probability IS an operational breach.
    ev = PlanEvaluation(
        plan_id="oracle_like",
        reps=100,
        mean_cost=640.0,
        cost_ci_low=600.0,
        cost_ci_high=680.0,
        mean_weighted_delay_hours=0.3,
        p95_delay_hours=1.1,
        cvar95_delay_hours=1.6,
        service_level=0.94,
        service_level_shortfall_prob=0.44,
        tail_risk_probability=0.01,
        unmet_demand_units=8.0,
    )
    assert _is_unsafe(ev)
    safe_ev = ev.model_copy(update={"service_level_shortfall_prob": 0.05})
    assert not _is_unsafe(safe_ev)


def test_is_unsafe_flags_real_operational_tail_risk():
    ev = PlanEvaluation(
        plan_id="risky",
        reps=100,
        mean_cost=900.0,
        cost_ci_low=850.0,
        cost_ci_high=950.0,
        mean_weighted_delay_hours=3.0,
        p95_delay_hours=6.0,
        cvar95_delay_hours=6.8,
        service_level=0.93,
        service_level_shortfall_prob=0.45,
        tail_risk_probability=0.30,
        unmet_demand_units=9.0,
    )
    assert _is_unsafe(ev)


def test_naive_baseline_respects_single_trip_vehicle_capacity():
    net = _load_example_network()
    plan = _naive_network_only_plan(net)
    assert plan is not None
    load_by_veh: dict[str, float] = defaultdict(float)
    for a in plan.assignments:
        load_by_veh[a.vehicle_id] += a.quantity_units
    for v in net.vehicles:
        assert load_by_veh[v.id] <= v.capacity_units + 1e-9


def test_deterministic_cost_penalizes_long_wait_past_deadline():
    net = _load_example_network()
    sig = ProbabilisticSignal(
        type_probabilities={DisruptionType.ROUTE_BLOCKAGE: 1.0},
        affected_node_id="B",
        severity_mean=0.85,
        severity_sd=0.05,
        duration_mean_hours=12.0,
        duration_sd_hours=1.0,
        confidence=1.0,
        source="oracle",
    )
    plans = generate_plans(sig, net)
    wait_p = next(p for p in plans if p.plan_id == "wait_B_V1")
    reroute_p = next(p for p in plans if p.plan_id == "reroute_B_V2")
    assert _deterministic_cost(wait_p, net) > _deterministic_cost(reroute_p, net)


def test_sensitivity_matches_canonical_demo(tmp_path):
    res = run_pareto_sensitivity(reps=60, seed=42, out_dir=tmp_path)
    assert res["selected_plan_id"] == res["default_weights_winner"]["selected_plan"]
    assert (tmp_path / "pareto_sensitivity.csv").exists()
    assert (tmp_path / "pareto_sensitivity.md").exists()
    assert (tmp_path / "pareto_sensitivity.png").exists()
    assert (tmp_path / "pareto_front.png").exists()
    assert (tmp_path / "pareto_front.svg").exists()
