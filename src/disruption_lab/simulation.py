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
DEFAULT_SERVICE_TARGET = 0.95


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


def _return_travel_time(
    network: NetworkState,
    from_node_id: str,
    to_node_id: str,
    scenario: ScenarioDraw,
) -> float:
    """Estimate deadhead return travel time between two nodes."""
    if from_node_id == to_node_id:
        return 0.0
    # Prefer exact reverse edge, else symmetric forward edge.
    for edge in network.edges:
        if edge.source == from_node_id and edge.target == to_node_id:
            return edge.travel_mean_hours * scenario.travel_multipliers.get(edge.id, 1.0)
    for edge in network.edges:
        if edge.source == to_node_id and edge.target == from_node_id:
            return edge.travel_mean_hours * scenario.travel_multipliers.get(edge.id, 1.0)
    return 1.0


def _blocked_edges_for_scenario(
    network: NetworkState, scenario: ScenarioDraw, depot_id: str
) -> set[str]:
    """Resolve blocked edges: explicit edge ID if given, else direct depot->node."""
    blocked: set[str] = set(scenario.extra_blockage_edges)
    if scenario.affected_edge_id:
        blocked.add(scenario.affected_edge_id)
        return blocked
    for edge in network.edges:
        if edge.source == depot_id and edge.target == scenario.affected_node_id:
            blocked.add(edge.id)
    return blocked


def compute_cvar(samples: np.ndarray, alpha: float = 0.95) -> float:
    """Empirical CVaR at level ``alpha`` (Rockafellar-Uryasev discrete form
    with fractional tail sample, so alpha is honoured for every n)."""
    arr = np.asarray(samples, dtype=float)
    if len(arr) == 0:
        return 0.0
    ordered = np.sort(arr)[::-1]
    tail_mass = (1.0 - alpha) * len(ordered)
    if tail_mass <= 0:
        return float(ordered[0])
    remaining = tail_mass
    acc = 0.0
    for value in ordered:
        take = min(1.0, remaining)
        acc += take * float(value)
        remaining -= take
        if remaining <= 1e-12:
            break
    return float(acc / tail_mass)


def simulate_plan_scenario(
    plan: RecoveryPlan,
    scenario: ScenarioDraw,
    network: NetworkState,
) -> RepResult:
    """Run one SimPy replication of ``plan`` under one scenario draw."""
    env = simpy.Environment()
    depot_id = network.depot().id
    blocked_edges = _blocked_edges_for_scenario(network, scenario, depot_id)
    docks = {n.id: simpy.Resource(env, capacity=max(1, n.dock_capacity)) for n in network.nodes}

    arrival_records: list[tuple[str, float, float]] = []  # target, qty, arrival_abs
    busy_time: dict[str, float] = defaultdict(float)
    transport_cost = 0.0

    by_vehicle: dict[str, list] = defaultdict(list)
    for assignment in plan.assignments:
        by_vehicle[assignment.vehicle_id].append(assignment)
    for assigns in by_vehicle.values():
        assigns.sort(key=lambda a: (a.priority, a.departure_offset_hours))

    # Determine broken vehicle: explicit ID from message/scenario, else unbiased draw.
    broken_vehicle_id: str | None = None
    if scenario.disruption_type is DisruptionType.VEHICLE_BREAKDOWN and by_vehicle:
        active_vehicles = sorted(by_vehicle.keys())
        if scenario.affected_vehicle_id and scenario.affected_vehicle_id in by_vehicle:
            broken_vehicle_id = scenario.affected_vehicle_id
        else:
            broken_vehicle_id = active_vehicles[scenario.rep_index % len(active_vehicles)]

    def vehicle_process(vehicle_id: str, assigns: list):
        nonlocal transport_cost
        # Backup vehicle callout delay and unavailability (issue #10).
        if vehicle_id == BACKUP_VEHICLE_ID:
            if not scenario.backup_available:
                return
            if scenario.backup_delay_hours > 0:
                yield env.timeout(scenario.backup_delay_hours)
                busy_time[vehicle_id] += scenario.backup_delay_hours
            current_loc = depot_id
        else:
            veh = network.vehicle_by_id(vehicle_id)
            if veh.available_at_hours > network.current_time_hours:
                wait_avail = veh.available_at_hours - network.current_time_hours
                yield env.timeout(wait_avail)
            current_loc = veh.home_node_id

        first = True
        for a in assigns:
            edge = network.edge_by_id(a.edge_id)
            # Deadhead return leg if vehicle is not at assignment source (issue #6).
            if current_loc != a.source_node_id:
                ret_time = _return_travel_time(network, current_loc, a.source_node_id, scenario)
                if ret_time > 0:
                    yield env.timeout(ret_time)
                    busy_time[vehicle_id] += ret_time
                current_loc = a.source_node_id

            start_at = network.current_time_hours + a.departure_offset_hours
            now_abs = network.current_time_hours + env.now
            if now_abs < start_at:
                yield env.timeout(start_at - now_abs)
            if (
                scenario.disruption_type is DisruptionType.SUPPLIER_DELAY
                and first
                and (edge.source == depot_id or network.node_by_id(edge.source).kind == "supplier")
            ):
                yield env.timeout(scenario.duration_hours * scenario.severity)

            cap = max(_capacity(network, vehicle_id), 1e-9)
            effective_qty = min(a.quantity_units, cap)
            load_time = (0.25 + 0.5 * (effective_qty / cap)) * scenario.service_multiplier
            with docks[a.source_node_id].request() as req:
                yield req
                yield env.timeout(load_time)
            busy_time[vehicle_id] += load_time

            travel = edge.travel_mean_hours * scenario.travel_multipliers.get(edge.id, 1.0)
            if (
                scenario.disruption_type is DisruptionType.ROUTE_BLOCKAGE
                and a.edge_id in blocked_edges
            ):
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
            # Secondary disruption compounds delay / congestion (issue #9).
            if scenario.secondary_disruption:
                travel *= 1.25
                if first:
                    travel += 0.35 * scenario.severity * min(scenario.duration_hours, 4.0)

            yield env.timeout(travel)
            busy_time[vehicle_id] += travel
            transport_cost += edge.cost_per_trip
            current_loc = a.target_node_id
            arrival_abs = network.current_time_hours + env.now
            arrival_records.append((a.target_node_id, effective_qty, arrival_abs))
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
        _deadlines = [
            n.deadline_hours
            for n in network.nodes
            if n.kind == "store" and n.deadline_hours is not None
        ]
        weighted_delay = max(_deadlines) if _deadlines else 24.0
    else:
        weighted_delay = 0.0
    service = delivered_total / total_demand if total_demand > 0 else 1.0

    vehicle_time_cost = sum(_hourly_cost(network, vid) * hours for vid, hours in busy_time.items())
    split_cost = network.split_handling_cost if plan.split_fraction is not None else 0.0
    unmet_penalty = UNMET_PENALTY_MULTIPLIER * network.delay_penalty_per_unit_hour * unmet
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
    service_target: float = DEFAULT_SERVICE_TARGET,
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
        services = np.array([r.service_level for r in reps], dtype=float)
        mean_cost, ci_low, ci_high = _mean_ci95(costs)
        p95 = float(np.percentile(delays, 95)) if len(delays) else 0.0
        cvar95 = compute_cvar(delays, alpha=0.95)
        shortfall_prob = float(np.mean(services < service_target)) if len(services) else 0.0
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
                service_level=float(services.mean()) if len(services) else 1.0,
                service_level_shortfall_prob=shortfall_prob,
                tail_risk_probability=float(np.mean(delays > TAIL_DELAY_THRESHOLD_HOURS)),
                unmet_demand_units=float(np.mean([r.unmet_demand_units for r in reps])),
            )
        )
    return evaluations
