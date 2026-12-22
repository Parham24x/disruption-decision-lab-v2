"""Domain-model validation tests (parser tests are added in Phase 2)."""

import csv
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from disruption_lab.models import (
    DisruptionType,
    NetworkState,
    Node,
    ProbabilisticSignal,
    RecoveryPlan,
)
from disruption_lab.parser import parse_message

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def _signal(**overrides):
    base = {
        "type_probabilities": {
            DisruptionType.ROUTE_BLOCKAGE: 0.7,
            DisruptionType.UNKNOWN: 0.3,
        },
        "affected_node_id": "B",
        "severity_mean": 0.8,
        "severity_sd": 0.1,
        "duration_mean_hours": 6.0,
        "duration_sd_hours": 1.5,
        "confidence": 0.7,
        "source": "rules",
        "raw_text": "test",
    }
    base.update(overrides)
    return ProbabilisticSignal(**base)


def test_probabilities_must_sum_to_one():
    with pytest.raises(ValidationError):
        _signal(type_probabilities={DisruptionType.ROUTE_BLOCKAGE: 0.5})


def test_negative_probability_rejected():
    with pytest.raises(ValidationError):
        _signal(
            type_probabilities={
                DisruptionType.ROUTE_BLOCKAGE: 1.2,
                DisruptionType.UNKNOWN: -0.2,
            }
        )


def test_unknown_dominant_cannot_be_confident():
    with pytest.raises(ValidationError):
        _signal(
            type_probabilities={DisruptionType.UNKNOWN: 0.9, DisruptionType.NONE: 0.1},
            confidence=0.9,
        )


def test_severity_and_confidence_ranges():
    with pytest.raises(ValidationError):
        _signal(severity_mean=1.5)
    with pytest.raises(ValidationError):
        _signal(confidence=-0.1)


def test_negative_duration_rejected():
    with pytest.raises(ValidationError):
        _signal(duration_mean_hours=-1.0)


def test_example_network_is_valid():
    data = json.loads((EXAMPLES / "network.json").read_text(encoding="utf-8"))
    network = NetworkState.model_validate(data)
    kinds = {n.kind for n in network.nodes}
    assert "depot" in kinds
    assert len([n for n in network.nodes if n.kind == "store"]) == 3
    assert len(network.vehicles) == 2


def test_network_rejects_duplicate_node_ids():
    data = json.loads((EXAMPLES / "network.json").read_text(encoding="utf-8"))
    data["nodes"].append(dict(data["nodes"][0]))
    with pytest.raises(ValidationError):
        NetworkState.model_validate(data)


def test_network_rejects_unknown_edge_endpoint():
    data = json.loads((EXAMPLES / "network.json").read_text(encoding="utf-8"))
    data["edges"][0]["target"] = "ZZZ"
    with pytest.raises(ValidationError):
        NetworkState.model_validate(data)


def test_network_requires_depot():
    node = Node(id="A", kind="store", demand_units=1)
    with pytest.raises(ValidationError):
        NetworkState(
            nodes=[node],
            edges=[],
            vehicles=[],
            backup_vehicle_cost=10,
            split_handling_cost=5,
            delay_penalty_per_unit_hour=1,
        )


def test_split_plan_requires_fraction():
    with pytest.raises(ValidationError):
        RecoveryPlan(
            plan_id="split_B",
            strategy="split_shipment",
            assignments=[],
            fixed_cost=10,
        )


def test_infeasible_plan_requires_reasons():
    with pytest.raises(ValidationError):
        RecoveryPlan(
            plan_id="bad",
            strategy="wait",
            assignments=[],
            fixed_cost=0,
            feasible=False,
        )


# ---------------------------------------------------------------------------
# Parser tests (Phase 2)
# ---------------------------------------------------------------------------


def test_parser_persian_route_blockage_sample():
    text = (EXAMPLES / "message_fa.txt").read_text(encoding="utf-8")
    signal = parse_message(text)
    assert signal.top_type is DisruptionType.ROUTE_BLOCKAGE
    assert signal.affected_node_id == "B"
    assert signal.duration_mean_hours == pytest.approx(6.0, abs=0.6)
    assert signal.severity_mean >= 0.8
    assert abs(sum(signal.type_probabilities.values()) - 1.0) < 1e-6


def test_parser_english_route_blockage_sample():
    text = (EXAMPLES / "message_en.txt").read_text(encoding="utf-8")
    signal = parse_message(text)
    assert signal.top_type is DisruptionType.ROUTE_BLOCKAGE
    assert signal.affected_node_id == "B"
    assert signal.duration_mean_hours == pytest.approx(6.0, abs=0.6)
    assert signal.severity_mean >= 0.8


def test_parser_ambiguous_message_spreads_mass_and_lowers_confidence():
    clear = parse_message((EXAMPLES / "message_fa.txt").read_text(encoding="utf-8"))
    ambiguous = parse_message("مشکلی در مسیر فروشگاه ب پیش آمده است.")
    assert max(ambiguous.type_probabilities.values()) < 0.72
    assert ambiguous.confidence < clear.confidence


def test_parser_persian_digits_and_word_numbers():
    sig = parse_message("مسیر فروشگاه الف ۳ ساعت مسدود است.")
    assert sig.affected_node_id == "A"
    assert sig.duration_mean_hours == pytest.approx(3.0)
    sig2 = parse_message("The route to store C is blocked for twelve hours.")
    assert sig2.affected_node_id == "C"
    assert sig2.duration_mean_hours == pytest.approx(12.0)


def test_parser_minutes_and_days():
    assert parse_message(
        "The route to store A is blocked for 90 minutes."
    ).duration_mean_hours == pytest.approx(1.5)
    assert parse_message("مسیر فروشگاه ج دو روز مسدود است.").duration_mean_hours == pytest.approx(
        48.0
    )


def test_parser_no_disruption_message():
    sig = parse_message("در مسیر فروشگاه ب هیچ مشکلی نیست و همه چیز عادی است.")
    assert sig.top_type is DisruptionType.NONE


def test_parser_unknown_message_not_confident():
    sig = parse_message("A problem happened but details are not clear.")
    assert sig.top_type is DisruptionType.UNKNOWN
    assert sig.confidence <= 0.55


def test_parser_dataset_shape():
    path = Path(__file__).resolve().parents[1] / "data" / "parser_messages_fa_en.csv"
    rows = list(csv.DictReader(path.open(encoding="utf-8")))
    assert len(rows) >= 120
    assert sum(r["language"] == "fa" for r in rows) >= 60
    assert sum(r["language"] == "en" for r in rows) >= 60
    assert {r["true_type"] for r in rows} == {
        "route_blockage",
        "vehicle_breakdown",
        "demand_surge",
        "supplier_delay",
        "none",
        "unknown",
    }
    assert {r["split"] for r in rows} <= {"train", "validation", "test"}
