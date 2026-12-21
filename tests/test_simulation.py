"""Simulation tests (Phase 5)."""

import json
from pathlib import Path

from disruption_lab.models import DisruptionType, NetworkState
from disruption_lab.parser import parse_message
from disruption_lab.planner import generate_plans
from disruption_lab.scenarios import generate_scenarios
from disruption_lab.simulation import evaluate_plans, simulate_plan_scenario

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def _network() -> NetworkState:
    data = json.loads((EXAMPLES / "network.json").read_text(encoding="utf-8"))
    return NetworkState.model_validate(data)


def _plans_and_signal():
    text = (EXAMPLES / "message_fa.txt").read_text(encoding="utf-8")
    signal = parse_message(text)
    return generate_plans(signal, _network()), signal


def test_zero_disruption_lower_delay_than_severe():
    network = _network()
    plans, signal = _plans_and_signal()
    plan = next(p for p in plans if p.plan_id.startswith("wait_B"))
    none_signal = signal.model_copy(
        update={
            "type_probabilities": {DisruptionType.NONE: 1.0},
            "duration_mean_hours": 0.0,
            "duration_sd_hours": 0.0,
        }
    )
    none_scenarios = generate_scenarios(none_signal, network, 60, 1)
    none_eval = evaluate_plans([plan], none_scenarios, network)[0]
    severe_eval = evaluate_plans([plan], generate_scenarios(signal, network, 60, 1), network)[0]
    assert none_eval.mean_weighted_delay_hours < severe_eval.mean_weighted_delay_hours


def test_common_random_numbers_reused_across_plans():
    network = _network()
    plans, signal = _plans_and_signal()
    scenarios = generate_scenarios(signal, network, reps=40, seed=9)
    subset = plans[:4]
    first = evaluate_plans(subset, scenarios, network)
    second = evaluate_plans(subset, scenarios, network)
    assert [e.mean_cost for e in first] == [e.mean_cost for e in second]
    assert [e.plan_id for e in first] == [p.plan_id for p in subset]


def test_evaluation_statistics_are_sane():
    network = _network()
    plans, signal = _plans_and_signal()
    scenarios = generate_scenarios(signal, network, reps=80, seed=4)
    evaluations = evaluate_plans(plans, scenarios, network)
    assert len(evaluations) == len(plans)
    for ev in evaluations:
        assert ev.reps == 80
        assert ev.cost_ci_low <= ev.mean_cost <= ev.cost_ci_high
        assert 0.0 <= ev.service_level <= 1.0
        assert 0.0 <= ev.tail_risk_probability <= 1.0
        assert ev.cvar95_delay_hours >= ev.p95_delay_hours - 1e-9
        assert ev.unmet_demand_units >= 0.0


def test_single_scenario_simulation_runs():
    network = _network()
    plans, signal = _plans_and_signal()
    scenario = generate_scenarios(signal, network, reps=1, seed=0)[0]
    result = simulate_plan_scenario(plans[0], scenario, network)
    assert result.cost >= 0.0
    assert result.delivered_units >= 0.0
