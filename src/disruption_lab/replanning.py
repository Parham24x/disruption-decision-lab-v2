"""Replanning after a new event, tracking completed vs. in-transit shipments."""

from collections import defaultdict
from dataclasses import dataclass, field

from disruption_lab.gate import DEFAULT_MAX_SERVICE_SHORTFALL_PROB, RiskBudget, evaluate_gate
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
    gate: GateDecision | None
    changes: list[str]
    status: str = "planned"
    completed_assignments: list[ShipmentAssignment] = field(default_factory=list)
    in_transit_assignments: list[ShipmentAssignment] = field(default_factory=list)
    in_transit_demand: dict[str, float] = field(default_factory=dict)


def _vehicle_cap(network: NetworkState, vehicle_id: str) -> float:
    if vehicle_id == "BACKUP":
        return max((v.capacity_units for v in network.vehicles), default=1.0)
    try:
        return network.vehicle_by_id(vehicle_id).capacity_units
    except KeyError:
        return 1.0


def _estimated_arrivals(
    assignments: list[ShipmentAssignment], network: NetworkState
) -> dict[int, float]:
    """Sequential per-vehicle arrival estimates (same timeline family as
    the simulator's deterministic mode): each leg starts only after the
    vehicle's previous leg, its departure offset, loading and travel."""
    by_vehicle: dict[str, list[ShipmentAssignment]] = defaultdict(list)
    for a in assignments:
        by_vehicle[a.vehicle_id].append(a)
    arrivals: dict[int, float] = {}
    for vehicle_id, assigns in by_vehicle.items():
        t = network.current_time_hours
        cap = max(_vehicle_cap(network, vehicle_id), 1e-9)
        for a in sorted(assigns, key=lambda x: (x.priority, x.departure_offset_hours)):
            edge = network.edge_by_id(a.edge_id)
            load_t = 0.25 + 0.5 * (min(a.quantity_units, cap) / cap)
            t = (
                max(t, network.current_time_hours + a.departure_offset_hours)
                + load_t
                + edge.travel_mean_hours
            )
            arrivals[id(a)] = t
    return arrivals


def _estimated_arrival(
    assignment: ShipmentAssignment,
    network: NetworkState,
) -> float:
    return _estimated_arrivals([assignment], network)[id(assignment)]


def replan(
    executed_assignments: list[ShipmentAssignment],
    new_message: str,
    updated_network: NetworkState,
    reps: int = 300,
    seed: int = 42,
    *,
    current_time_hours: float | None = None,
    in_transit_assignments: list[ShipmentAssignment] | None = None,
    risk_budget: RiskBudget | None = None,
    confidence_threshold: float | None = None,
) -> ReplanOutcome:
    """Regenerate plans for remaining demand after a new event message.

    Distinguishes **completed** deliveries from **in-transit** shipments
    (issue #20), automatically updates clock and vehicle availability/location
    states, and accepts a custom ``risk_budget`` (issue #21).
    """
    changes: list[str] = []
    temp = updated_network.model_copy(deep=True)
    eval_time = temp.current_time_hours if current_time_hours is None else current_time_hours

    completed: list[ShipmentAssignment] = []
    in_transit: list[ShipmentAssignment] = list(in_transit_assignments or [])
    explicit_in_transit_ids = {id(a) for a in in_transit}
    arrival_by_id = _estimated_arrivals(list(executed_assignments), updated_network)

    for a in executed_assignments:
        if id(a) in explicit_in_transit_ids:
            continue
        if in_transit_assignments is None and arrival_by_id.get(id(a), float("inf")) > eval_time:
            in_transit.append(a)
        else:
            completed.append(a)

    delivered: dict[str, float] = defaultdict(float)
    committed_in_transit: dict[str, float] = defaultdict(float)
    drawn: dict[str, float] = defaultdict(float)
    veh_busy_until: dict[str, float] = {}
    veh_location: dict[str, str] = {}

    for a in completed:
        delivered[a.target_node_id] += a.quantity_units
        drawn[a.source_node_id] += a.quantity_units
        arr = arrival_by_id.get(id(a), _estimated_arrival(a, updated_network))
        if arr >= veh_busy_until.get(a.vehicle_id, -1.0):
            veh_busy_until[a.vehicle_id] = arr
            veh_location[a.vehicle_id] = a.target_node_id

    for a in in_transit:
        committed_in_transit[a.target_node_id] += a.quantity_units
        drawn[a.source_node_id] += a.quantity_units
        arr = arrival_by_id.get(id(a), _estimated_arrival(a, updated_network))
        if arr >= veh_busy_until.get(a.vehicle_id, -1.0):
            veh_busy_until[a.vehicle_id] = arr
            veh_location[a.vehicle_id] = a.target_node_id

    temp.current_time_hours = eval_time
    for veh in temp.vehicles:
        if veh.id in veh_busy_until:
            veh.available_at_hours = max(veh.available_at_hours, veh_busy_until[veh.id])
            veh.home_node_id = veh_location[veh.id]
            changes.append(
                f"vehicle {veh.id} updated: location={veh.home_node_id}, "
                f"available_at={veh.available_at_hours:.2f}h"
            )

    changes.append(
        f"preserved {len(completed)} completed and {len(in_transit)} in-transit assignments"
    )

    remaining: dict[str, float] = {}
    in_transit_dem: dict[str, float] = {}
    for node in temp.nodes:
        if node.kind == "store":
            done_qty = delivered.get(node.id, 0.0)
            transit_qty = committed_in_transit.get(node.id, 0.0)
            in_transit_dem[node.id] = transit_qty
            # Do NOT count in-transit cargo as delivered, only subtract committed
            # quantity when computing *new* dispatch demand to avoid double shipping.
            unmet_including_transit = max(0.0, node.demand_units - done_qty)
            left = max(0.0, unmet_including_transit - transit_qty)
            remaining[node.id] = left
            node.demand_units = left
            if done_qty > 0 or transit_qty > 0:
                changes.append(
                    f"store {node.id}: delivered={done_qty:.1f}, "
                    f"in_transit={transit_qty:.1f}, new_dispatch_needed={left:.1f}"
                )
        if node.id in drawn and node.kind in {"depot", "supplier"}:
            node.inventory_units = max(0.0, node.inventory_units - drawn[node.id])
            changes.append(
                f"inventory at {node.id} reduced by {drawn[node.id]:.1f} committed units"
            )

    signal = parse_message(new_message)
    changes.append(
        f"new signal top type={signal.top_type.value} "
        f"duration_mean={signal.duration_mean_hours:.2f}h confidence={signal.confidence:.2f}"
    )
    plans = generate_plans(
        signal,
        temp,
        shortfall_epsilon=(
            risk_budget.max_service_shortfall_prob
            if risk_budget is not None
            else DEFAULT_MAX_SERVICE_SHORTFALL_PROB
        ),
    )
    replan_status = "planned"
    if plans:
        scenarios = generate_scenarios(signal, temp, reps, seed)
        evaluations = mark_pareto(evaluate_plans(plans, scenarios, temp))
        gate = evaluate_gate(
            signal,
            plans,
            evaluations,
            risk_budget=risk_budget,
            confidence_threshold=confidence_threshold,
        )
    elif all(v <= 0 for v in remaining.values()):
        evaluations = []
        gate = None
        replan_status = "no_action_needed"
    else:
        evaluations = []
        gate = GateDecision(
            outcome=GateOutcome.BLOCK,
            selected_plan_id=None,
            reasons=["no feasible plan for remaining demand after replanning"],
            risk_budget=(risk_budget.model_dump() if risk_budget else {}),
            evaluated_plan_ids=[],
        )
        replan_status = "blocked"
    changes.append(
        f"generated {len(plans)} plans for remaining demand; "
        f"gate outcome={gate.outcome.value if gate else 'none'} "
        f"selected={gate.selected_plan_id if gate else None} status={replan_status}"
    )
    return ReplanOutcome(
        preserved_assignments=list(executed_assignments),
        remaining_demand=remaining,
        signal=signal,
        plans=plans,
        evaluations=evaluations,
        gate=gate,
        changes=changes,
        status=replan_status,
        completed_assignments=completed,
        in_transit_assignments=in_transit,
        in_transit_demand=in_transit_dem,
    )
