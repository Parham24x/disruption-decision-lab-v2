"""Replanning after a new event, preserving executed assignments."""

from collections import defaultdict
from dataclasses import dataclass

from disruption_lab.gate import evaluate_gate
from disruption_lab.models import (
    GateDecision,
    GateOutcome,
    NetworkState,
    PlanEvaluation,
    ProbabilisticSignal,
    RecoveryPlan,
    ShipmentAssignment,
)
from disruption_lab.pareto import mark_pareto
from disruption_lab.parser import parse_message
from disruption_lab.planner import generate_plans
from disruption_lab.scenarios import generate_scenarios
from disruption_lab.simulation import evaluate_plans


@dataclass
class ReplanOutcome:
    preserved_assignments: list[ShipmentAssignment]
    remaining_demand: dict[str, float]
    signal: ProbabilisticSignal
    plans: list[RecoveryPlan]
    evaluations: list[PlanEvaluation]
    gate: GateDecision
    changes: list[str]


def replan(
    executed_assignments: list[ShipmentAssignment],
    new_message: str,
    updated_network: NetworkState,
    reps: int = 300,
    seed: int = 42,
) -> ReplanOutcome:
    """Regenerate plans for remaining demand after a new event message.

    Already-executed assignments are preserved verbatim; only the remaining
    demand is replanned and re-gated.
    """
    changes: list[str] = []
    delivered: dict[str, float] = defaultdict(float)
    drawn: dict[str, float] = defaultdict(float)
    for a in executed_assignments:
        delivered[a.target_node_id] += a.quantity_units
        drawn[a.source_node_id] += a.quantity_units
    changes.append(f"preserved {len(executed_assignments)} executed assignments")

    remaining: dict[str, float] = {}
    temp = updated_network.model_copy(deep=True)
    for node in temp.nodes:
        if node.kind == "store":
            left = max(0.0, node.demand_units - delivered.get(node.id, 0.0))
            remaining[node.id] = left
            node.demand_units = left
            if delivered.get(node.id, 0.0) > 0:
                changes.append(
                    f"remaining demand at {node.id} reduced to {left:.1f} units"
                )
        if node.id in drawn and node.kind in {"depot", "supplier"}:
            node.inventory_units = max(0.0, node.inventory_units - drawn[node.id])
            changes.append(
                f"inventory at {node.id} reduced by {drawn[node.id]:.1f} executed units"
            )

    signal = parse_message(new_message)
    changes.append(
        f"new signal top type={signal.top_type.value} "
        f"duration_mean={signal.duration_mean_hours:.2f}h confidence={signal.confidence:.2f}"
    )
    plans = generate_plans(signal, temp)
    if plans:
        scenarios = generate_scenarios(signal, temp, reps, seed)
        evaluations = mark_pareto(evaluate_plans(plans, scenarios, temp))
        gate = evaluate_gate(signal, plans, evaluations)
    else:
        evaluations = []
        gate = GateDecision(
            outcome=GateOutcome.BLOCK,
            selected_plan_id=None,
            reasons=["no feasible plan for remaining demand after replanning"],
            risk_budget={},
            evaluated_plan_ids=[],
        )
    changes.append(
        f"generated {len(plans)} plans for remaining demand; "
        f"gate outcome={gate.outcome.value} selected={gate.selected_plan_id}"
    )
    return ReplanOutcome(
        preserved_assignments=list(executed_assignments),
        remaining_demand=remaining,
        signal=signal,
        plans=plans,
        evaluations=evaluations,
        gate=gate,
        changes=changes,
    )
