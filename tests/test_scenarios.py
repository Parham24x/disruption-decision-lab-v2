"""Scenario-generation tests (Phase 3)."""

import json
from pathlib import Path

import numpy as np

from disruption_lab.models import DisruptionType, NetworkState, ProbabilisticSignal
from disruption_lab.scenarios import generate_scenarios

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def _network() -> NetworkState:
    data = json.loads((EXAMPLES / "network.json").read_text(encoding="utf-8"))
    return NetworkState.model_validate(data)


def _signal(**overrides) -> ProbabilisticSignal:
    base = {
        "type_probabilities": {
            DisruptionType.ROUTE_BLOCKAGE: 0.82,
            DisruptionType.VEHICLE_BREAKDOWN: 0.05,
            DisruptionType.DEMAND_SURGE: 0.03,
            DisruptionType.SUPPLIER_DELAY: 0.05,
            DisruptionType.NONE: 0.01,
            DisruptionType.UNKNOWN: 0.04,
        },
        "affected_node_id": "B",
        "severity_mean": 0.85,
        "severity_sd": 0.08,
        "duration_mean_hours": 6.0,
        "duration_sd_hours": 1.5,
        "confidence": 0.82,
        "source": "rules",
        "raw_text": "test",
    }
    base.update(overrides)
    return ProbabilisticSignal(**base)


def test_same_seed_reproducible():
    net = _network()
    a = generate_scenarios(_signal(), net, reps=50, seed=7)
    b = generate_scenarios(_signal(), net, reps=50, seed=7)
    assert a == b


def test_different_seed_differs():
    net = _network()
    a = generate_scenarios(_signal(), net, reps=50, seed=7)
    b = generate_scenarios(_signal(), net, reps=50, seed=8)
    assert a != b


def test_larger_duration_sd_increases_variance():
    net = _network()
    small = generate_scenarios(_signal(duration_sd_hours=0.2), net, reps=2000, seed=1)
    large = generate_scenarios(_signal(duration_sd_hours=2.0), net, reps=2000, seed=1)
    var_small = float(np.var([d.duration_hours for d in small], ddof=1))
    var_large = float(np.var([d.duration_hours for d in large], ddof=1))
    assert var_large > var_small


def test_type_probabilities_respected_aproximately():
    net = _network()
    draws = generate_scenarios(_signal(), net, reps=4000, seed=3)
    frac = sum(d.disruption_type is DisruptionType.ROUTE_BLOCKAGE for d in draws) / len(draws)
    assert abs(frac - 0.82) < 0.06


def test_shared_factor_correlates_with_duration():
    net = _network()
    draws = generate_scenarios(_signal(), net, reps=2000, seed=5)
    shared = np.array([d.shared_factor for d in draws])
    durations = np.array([d.duration_hours for d in draws])
    corr = float(np.corrcoef(shared, durations)[0, 1])
    assert corr > 0.3


def test_none_type_has_zero_duration():
    net = _network()
    sig = _signal(
        type_probabilities={DisruptionType.NONE: 1.0},
        duration_mean_hours=5.0,
        duration_sd_hours=1.0,
    )
    draws = generate_scenarios(sig, net, reps=20, seed=2)
    assert all(d.duration_hours == 0.0 for d in draws)
    assert all(d.disruption_type is DisruptionType.NONE for d in draws)


def test_uncertain_signal_changes_draw_distribution():
    net = _network()
    confident = _signal(confidence=0.95)
    uncertain = _signal(
        type_probabilities={
            DisruptionType.ROUTE_BLOCKAGE: 0.34,
            DisruptionType.VEHICLE_BREAKDOWN: 0.33,
            DisruptionType.DEMAND_SURGE: 0.33,
        },
        duration_sd_hours=3.0,
        confidence=0.34,
    )
    a = generate_scenarios(confident, net, reps=500, seed=11)
    b = generate_scenarios(uncertain, net, reps=500, seed=11)
    assert a != b
    types_b = {d.disruption_type for d in b}
    assert len(types_b) >= 3  # probability mass is actually spread into draws
