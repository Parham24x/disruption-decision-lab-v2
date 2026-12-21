"""Stochastic discrete-event plan evaluation with SimPy.

Cost model (no double-counted delay term):
    total = fixed_plan_cost
          + split_handling_cost (when the plan splits a shipment)
          + transport_cost
          + vehicle_time_cost
          + delay_penalty_per_unit_hour * sum(quantity_i * delay_i)
          + unmet_demand_penalty
where unmet_demand_penalty = UNMET_PENALTY_MULTIPLIER *
delay_penalty_per_unit_hour * unmet_units.
"""

from collections import defaultdict
from dataclasses import dataclass

import numpy as np
import simpy

from disruption_lab.models import (
    DisruptionType,
    NetworkState,
    PlanEvaluation,
    RecoveryPlan,
)
from disruption_lab.planner import BACKUP_VEHICLE_ID
from disruption_lab.scenarios import ScenarioDraw

UNMET_PENALTY_MULTIPLIER = 10.0
TAIL_DELAY_THRESHOLD_HOURS = 5.0


@dataclass(frozen=True)
class RepResult:
    cost: float
    weighted_delay_hours: float
    service_level: float
    unmet_demand_units: float
    delivered_units: float


def _hourly_cost(network: NetworkState, vehicle_id: str) -> float:
    if vehicle_id == BACKUP_VEHICLE_ID:
        return max((v.cost_per_hour for v in network.vehicles), default=0.0)
    return network.vehicle_by_id(vehicle_id).cost_per_hour


def _capacity(network: NetworkState, vehicle_id: str) -> float:
    if vehicle_id == BACKUP_VEHICLE_ID:
        return max((v.capacity_units for v in network.vehicles), default=1.0)
    return network.vehicle_by_id(vehicle_id).capacity_units


def simulate_plan_scenario(
    plan: RecoveryPlan,
    scenario: ScenarioDraw,
    network: NetworkState,
) -> RepResult:
    """Run one SimPy replication of ``plan`` under one scenario draw."""
    env = simpy.Environment()
    depot_id = network.depot().id
    affected_direct_edges = {
        e.id
        for e in network.edges
        if e.source == depot_id and e.target == scenario.affected_node_id
    }
    docks = {
        n.id: simpy.Resource(env, capacity=max(1, n.dock_capacity))
        for n in network.nodes
    }

    arrival_records: list[tuple[str, float, float]] = []  # target, qty, arrival_abs
    busy_time: dict[str, float] = defaultdict(float)
    transport_cost = 0.0

    by_vehicle: dict[str, list] = defaultdict(list)
    for assignment in plan.assignments:
        by_vehicle[assignment.vehicle_id].append(assignment)
    for assigns in by_vehicle.values():
        assigns.sort(key=lambda a: (a.priority, a.departure_offset_hours))

    # Only a single affected vehicle breaks down during VEHICLE_BREAKDOWN.
    broken_vehicle_id: str | None = None
    if scenario.disruption_type is DisruptionType.VEHICLE_BREAKDOWN and by_vehicle:
        broken_vehicle_id = sorted(by_vehicle.keys())[0]

    def vehicle_process(vehicle_id: str, assigns: list):
        nonlocal transport_cost
        first = True
        for a in assigns:
            edge = network.edge_by_id(a.edge_id)
            start_at = network.current_time_hours + a.departure_offset_hours
            now_abs = network.current_time_hours + env.now
            if now_abs < start_at:
                yield env.timeout(start_at - now_abs)
            if (
                scenario.disruption_type is DisruptionType.SUPPLIER_DELAY
                and first
                and edge.source == depot_id
            ):
                yield env.timeout(scenario.duration_hours * scenario.severity)
            cap = max(_capacity(network, vehicle_id), 1e-9)
            load_time = (0.25 + 0.5 * (a.quantity_units / cap)) * scenario.service_multiplier
            with docks[a.source_node_id].request() as req:
                yield req
                yield env.timeout(load_time)
            busy_time[vehicle_id] += load_time
            travel = edge.travel_mean_hours * scenario.travel_multipliers.get(edge.id, 1.0)
            if (
                scenario.disruption_type is DisruptionType.ROUTE_BLOCKAGE
                and a.edge_id in affected_direct_edges
            ):
                # Blockage clears at network.current_time_hours + scenario.duration_hours.
                now_abs = network.current_time_hours + env.now
                clearance_abs = network.current_time_hours + scenario.duration_hours
                remaining = max(0.0, clearance_abs - now_abs)
                travel += remaining
            if (
                scenario.disruption_type is DisruptionType.VEHICLE_BREAKDOWN
                and first
                and vehicle_id == broken_vehicle_id
            ):
                travel += scenario.duration_hours * scenario.severity * 0.5
            yield env.timeout(travel)
            busy_time[vehicle_id] += travel
            transport_cost += edge.cost_per_trip
            arrival_abs = network.current_time_hours + env.now
            arrival_records.append((a.target_node_id, a.quantity_units, arrival_abs))
            first = False

    for vehicle_id, assigns in by_vehicle.items():
        env.process(vehicle_process(vehicle_id, assigns))
    env.run()

    scenario_demand = {
        n.id: n.demand_units * scenario.demand_multipliers.get(n.id, 1.0)
        for n in network.nodes
        if n.kind == "store"
    }
    delivered_by_target: dict[str, float] = defaultdict(float)
    weighted_delay_sum = 0.0
    delivered_total = 0.0
    for target_id, qty, arrival_abs in arrival_records:
        remaining_demand = max(
            0.0,
            scenario_demand.get(target_id, 0.0) - delivered_by_target[target_id],
        )
        effective_qty = min(qty, remaining_demand)
        delivered_by_target[target_id] += effective_qty
        delivered_total += effective_qty
        deadline = network.node_by_id(target_id).deadline_hours
        delay = max(0.0, arrival_abs - deadline) if deadline is not None else 0.0
        weighted_delay_sum += effective_qty * delay

    total_demand = sum(scenario_demand.values())
    unmet = max(0.0, total_demand - delivered_total)
    if delivered_total > 0:
        weighted_delay = weighted_delay_sum / delivered_total
    elif total_demand > 0:
        # Total delivery failure must not report 0.0 delay (which masks tail risk).
        weighted_delay = max(TAIL_DELAY_THRESHOLD_HOURS + 1.0, scenario.duration_hours)
    else:
        weighted_delay = 0.0
    service = delivered_total / total_demand if total_demand > 0 else 1.0

    vehicle_time_cost = sum(
        _hourly_cost(network, vid) * hours for vid, hours in busy_time.items()
    )
    split_cost = network.split_handling_cost if plan.split_fraction is not None else 0.0
    unmet_penalty = (
        UNMET_PENALTY_MULTIPLIER * network.delay_penalty_per_unit_hour * unmet
    )
    total_cost = (
        plan.fixed_cost
        + split_cost
        + transport_cost
        + vehicle_time_cost
        + network.delay_penalty_per_unit_hour * weighted_delay_sum
        + unmet_penalty
    )
    return RepResult(
        cost=float(total_cost),
        weighted_delay_hours=float(weighted_delay),
        service_level=float(service),
        unmet_demand_units=float(unmet),
        delivered_units=float(delivered_total),
    )


def _mean_ci95(values: np.ndarray) -> tuple[float, float, float]:
    mean = float(values.mean()) if len(values) else 0.0
    if len(values) < 2:
        return mean, mean, mean
    sem = float(values.std(ddof=1) / np.sqrt(len(values)))
    return mean, mean - 1.96 * sem, mean + 1.96 * sem


def evaluate_plans(
    plans: list[RecoveryPlan],
    scenarios: list[ScenarioDraw],
    network: NetworkState,
) -> list[PlanEvaluation]:
    """Evaluate every plan on the same scenario draws (common random numbers)."""
    if not scenarios:
        raise ValueError("scenarios must not be empty")
    evaluations: list[PlanEvaluation] = []
    for plan in plans:
        if not plan.feasible:
            continue
        reps = [simulate_plan_scenario(plan, s, network) for s in scenarios]
        costs = np.array([r.cost for r in reps], dtype=float)
        delays = np.array([r.weighted_delay_hours for r in reps], dtype=float)
        mean_cost, ci_low, ci_high = _mean_ci95(costs)
        p95 = float(np.percentile(delays, 95)) if len(delays) else 0.0
        tail = delays[delays >= p95] if len(delays) else np.array([0.0])
        cvar95 = float(tail.mean()) if len(tail) else 0.0
        evaluations.append(
            PlanEvaluation(
                plan_id=plan.plan_id,
                reps=len(reps),
                mean_cost=mean_cost,
                cost_ci_low=ci_low,
                cost_ci_high=ci_high,
                mean_weighted_delay_hours=float(delays.mean()) if len(delays) else 0.0,
                p95_delay_hours=p95,
                cvar95_delay_hours=cvar95,
                service_level=float(np.mean([r.service_level for r in reps])),
                tail_risk_probability=float(
                    np.mean(delays > TAIL_DELAY_THRESHOLD_HOURS)
                ),
                unmet_demand_units=float(np.mean([r.unmet_demand_units for r in reps])),
            )
        )
    return evaluations
