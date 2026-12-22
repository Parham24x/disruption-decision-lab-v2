"""Pipeline, CLI, replanning and feedback tests (Phases 7/9)."""

import json
from pathlib import Path

import pytest

from disruption_lab import cli
from disruption_lab.feedback import (
    FeedbackRecord,
    append_feedback,
    load_feedback,
    update_duration_posterior,
)
from disruption_lab.models import GateOutcome, NetworkState
from disruption_lab.pipeline import run_pipeline
from disruption_lab.planner import generate_plans
from disruption_lab.replanning import replan

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"


def _network() -> NetworkState:
    data = json.loads((EXAMPLES / "network.json").read_text(encoding="utf-8"))
    return NetworkState.model_validate(data)


def test_pipeline_demo_invariants():
    message = (EXAMPLES / "message_fa.txt").read_text(encoding="utf-8")
    result = run_pipeline(message, _network(), reps=60, seed=42)
    demo = result.to_demo_dict()
    assert abs(sum(result.signal.type_probabilities.values()) - 1.0) < 1e-6
    assert result.signal.affected_node_id == "B"
    assert result.signal.duration_mean_hours == pytest.approx(6.0, abs=0.6)
    assert demo["plans_evaluated"] >= 3
    feasible_ids = {p.plan_id for p in result.plans if p.feasible}
    assert set(result.gate.evaluated_plan_ids) == feasible_ids
    if result.gate.outcome is GateOutcome.HUMAN_REVIEW:
        assert result.executed_plan_id is None
        assert result.status == "awaiting_human_review"
    assert demo["synthetic"] is True


def test_pipeline_audit_record_written(tmp_path):
    audit = tmp_path / "audit.jsonl"
    message = (EXAMPLES / "message_en.txt").read_text(encoding="utf-8")
    run_pipeline(message, _network(), reps=20, seed=1, audit_path=audit)
    lines = audit.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 1
    record = json.loads(lines[0])
    assert record["gate"]["outcome"] in {"auto_approve", "human_review", "block"}


def test_pipeline_human_approve_executes_selected():
    message = (EXAMPLES / "message_fa.txt").read_text(encoding="utf-8")
    result = run_pipeline(message, _network(), reps=30, seed=2, human_decision="approve")
    if result.gate.selected_plan_id is not None:
        assert result.executed_plan_id == result.gate.selected_plan_id
    assert result.executed_plan_id is None or result.status in {
        "auto_approved",
        "approved_by_human",
    }


def test_cli_demo_returns_valid_json(capsys):
    rc = cli.main(
        [
            "demo",
            "--message-file",
            str(EXAMPLES / "message_fa.txt"),
            "--network",
            str(EXAMPLES / "network.json"),
            "--reps",
            "30",
            "--seed",
            "42",
        ]
    )
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["signal"]["affected_node_id"] == "B"
    assert payload["status"]


def test_cli_parser_eval_reports_fa_en(capsys):
    rc = cli.main(["parser-eval"])
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["fa"]["n"] == 60
    assert payload["en"]["n"] == 60
    assert 0.0 <= payload["fa"]["accuracy"] <= 1.0


def test_replanning_preserves_executed_assignments():
    network = _network()
    message = (EXAMPLES / "message_fa.txt").read_text(encoding="utf-8")
    from disruption_lab.parser import parse_message

    signal = parse_message(message)
    plans = generate_plans(signal, network)
    reroute = next(p for p in plans if p.strategy == "reroute")
    outcome = replan(reroute.assignments, message, network, reps=30, seed=3)
    assert outcome.preserved_assignments == reroute.assignments
    assert outcome.remaining_demand["B"] == 0.0
    assert any("preserved" in c for c in outcome.changes)


def test_feedback_append_never_overwrites(tmp_path):
    path = tmp_path / "feedback.jsonl"
    append_feedback(path, FeedbackRecord(human_decision="approve", selected_plan_id="A"))
    append_feedback(path, FeedbackRecord(human_decision="reject", selected_plan_id="B"))
    records = load_feedback(path)
    assert [r.seq for r in records] == [1, 2]
    assert [r.human_decision for r in records] == ["approve", "reject"]
    assert len(path.read_text(encoding="utf-8").strip().splitlines()) == 2


def test_duration_posterior_update_narrows_variance():
    mean, var = update_duration_posterior(6.0, 4.0, [8.0, 7.0, 9.0])
    assert var < 4.0
    assert 6.0 < mean < 8.0
    same_mean, same_var = update_duration_posterior(6.0, 4.0, [])
    assert (same_mean, same_var) == (6.0, 4.0)
