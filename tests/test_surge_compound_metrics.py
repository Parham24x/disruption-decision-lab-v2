"""Regression tests for demand surge, compound alerts, threshold consistency,
pluggable parser protocol, and honest conditional safety metrics."""

import json
from pathlib import Path

from disruption_lab.benchmark import run_benchmark
from disruption_lab.gate import (
    DEFAULT_MAX_SERVICE_SHORTFALL_PROB,
    RiskBudget,
    evaluate_gate,
)
from disruption_lab.models import (
    DisruptionType,
    GateOutcome,
    NetworkState,
    ProbabilisticSignal,
)
from disruption_lab.pareto import mark_pareto
from disruption_lab.parser import MessageParser, RuleBasedParser, parse_message
from disruption_lab.pipeline import run_pipeline
from disruption_lab.planner import _effective_demand, generate_plans
from disruption_lab.scenarios import generate_scenarios
from disruption_lab.simulation import evaluate_plans

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def _network() -> NetworkState:
    return NetworkState.model_validate(json.loads((EXAMPLES / "network.json").read_text("utf-8")))


def test_demand_surge_increases_dispatched_quantity():
    net = _network()
    surge_msg = "تقاضا در فروشگاه ب افزایش یافته و وضعیت شدید است و حدود ۳ ساعت ادامه دارد."
    surge_sig = parse_message(surge_msg)
    assert surge_sig.top_type is DisruptionType.DEMAND_SURGE
    assert surge_sig.affected_node_id == "B"

    base_b = _effective_demand(net.node_by_id("B"), net)
    surge_b = _effective_demand(net.node_by_id("B"), net, signal=surge_sig)
    assert surge_b > base_b * 1.10

    plans = generate_plans(surge_sig, net)
    assert plans, "expected feasible plans for demand surge"
    for plan in plans:
        qty_b = sum(a.quantity_units for a in plan.assignments if a.target_node_id == "B")
        assert abs(qty_b - surge_b) < 1e-6


def test_compound_persian_message_splits_clauses_and_escalates():
    msg = "مسیر فروشگاه ب مسدود است و تقاضای فروشگاه ج بالا رفته"
    sig = parse_message(msg)
    assert sig.is_compound is True
    assert sig.top_type is DisruptionType.ROUTE_BLOCKAGE
    assert sig.affected_node_id == "B"
    assert len(sig.secondary_disruptions) == 1
    sec = sig.secondary_disruptions[0]
    assert sec.disruption_type is DisruptionType.DEMAND_SURGE
    assert sec.affected_node_id == "C"
    assert sig.confidence < RiskBudget().min_confidence

    net = _network()
    plans = generate_plans(sig, net)
    scens = generate_scenarios(sig, net, reps=60, seed=42)
    evals = mark_pareto(evaluate_plans(plans, scens, net))
    gate = evaluate_gate(sig, plans, evals)
    assert gate.outcome is GateOutcome.HUMAN_REVIEW
    assert any("compound" in r.lower() for r in gate.reasons)


def test_compound_english_message_also_escalates():
    msg = "The route to store B is blocked and demand at store C surged."
    sig = parse_message(msg)
    assert sig.is_compound is True
    assert sig.top_type is DisruptionType.ROUTE_BLOCKAGE
    assert sig.affected_node_id == "B"
    assert any(
        e.disruption_type is DisruptionType.DEMAND_SURGE and e.affected_node_id == "C"
        for e in sig.secondary_disruptions
    )


def test_single_disruption_with_conjunction_not_flagged_compound():
    msg = (EXAMPLES / "message_fa.txt").read_text(encoding="utf-8")
    sig = parse_message(msg)
    assert sig.is_compound is False
    assert sig.secondary_disruptions == []


def test_default_threshold_constant_and_strict_override():
    assert RiskBudget().max_service_shortfall_prob == DEFAULT_MAX_SERVICE_SHORTFALL_PROB
    assert DEFAULT_MAX_SERVICE_SHORTFALL_PROB == 0.10
    strict = RiskBudget(max_service_shortfall_prob=0.05)
    assert strict.max_service_shortfall_prob == 0.05


def test_pluggable_message_parser_mock_llm_adapter():
    class MockLLMAdapter:
        def parse(self, text: str) -> ProbabilisticSignal:
            return ProbabilisticSignal(
                type_probabilities={
                    DisruptionType.ROUTE_BLOCKAGE: 0.90,
                    DisruptionType.UNKNOWN: 0.10,
                },
                affected_node_id="B",
                severity_mean=0.75,
                severity_sd=0.05,
                duration_mean_hours=4.0,
                duration_sd_hours=0.5,
                confidence=0.88,
                source="mock_llm",
                raw_text=text,
            )

    assert isinstance(RuleBasedParser(), MessageParser)
    adapter = MockLLMAdapter()
    assert isinstance(adapter, MessageParser)

    res = run_pipeline(
        "arbitrary text for mock llm",
        _network(),
        reps=40,
        seed=7,
        parser=adapter,
    )
    assert res.signal.source == "mock_llm"
    assert res.signal.affected_node_id == "B"
    assert res.gate.outcome in {
        GateOutcome.AUTO_APPROVE,
        GateOutcome.HUMAN_REVIEW,
        GateOutcome.BLOCK,
    }


def test_benchmark_reports_conditional_unsafe_and_human_error_sensitivity(tmp_path):
    res = run_benchmark(scenarios=12, reps=30, seed=7, out_dir=tmp_path)
    gate_row = next(r for r in res["arms"] if r["arm"] == "full_system_gate")
    for key in (
        "n_auto_approved",
        "n_escalated",
        "n_unsafe_auto",
        "conditional_unsafe_auto_rate",
        "unsafe_auto_rate",
        "escalation_rate",
    ):
        assert key in gate_row
    assert gate_row["n_auto_approved"] + gate_row["n_escalated"] == gate_row["n_episodes"]
    if gate_row["n_auto_approved"] > 0:
        expected = round(gate_row["n_unsafe_auto"] / gate_row["n_auto_approved"], 4)
        assert gate_row["conditional_unsafe_auto_rate"] == expected

    sens = res["sensitivity"]["human_error_sensitivity"]
    assert [r["assumed_human_error_rate"] for r in sens] == [0.0, 0.05, 0.10]
    assert sens[0]["total_system_unsafe_rate"] <= sens[1]["total_system_unsafe_rate"]
    assert sens[1]["total_system_unsafe_rate"] <= sens[2]["total_system_unsafe_rate"]

    report_md = (tmp_path / "benchmark.md").read_text(encoding="utf-8")
    assert "unsafe|auto" in report_md or "unsafe\\|auto" in report_md
    assert "unmodeled" in report_md.lower()
    assert "human-error sensitivity" in report_md.lower()
