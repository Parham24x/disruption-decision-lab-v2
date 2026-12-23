"""Parameterized recovery-plan generation with time- & deadline-aware solver.

Plans are parameterized by vehicle, path, quantities, split fractions, and
departure offsets. A solver (OR-Tools CP-SAT, then PuLP/CBC, then greedy
enumeration fallback) solves a VRPTW-style assignment minimizing estimated
path cost plus soft deadline tardiness under travel-time uncertainty.
"""

from collections import defaultdict
from statistics import NormalDist

from disruption_lab.gate import DEFAULT_MAX_SERVICE_SHORTFALL_PROB
from disruption_lab.models import (
    DisruptionType,
    Edge,
    NetworkState,
    Node,
    ProbabilisticSignal,
    RecoveryPlan,
    ShipmentAssignment,
)

BACKUP_VEHICLE_ID = "BACKUP"
UNCERTAINTY_Z = 0.84  # ~80th percentile travel buffer for planning


def solver_backend() -> str:
    try:
        import ortools  # noqa: F401

        return "ortools"
    except Exception:
        pass
    try:
        import pulp  # noqa: F401

        return "pulp"
    except Exception:
        return "enumeration"


def _paths(network: NetworkState, source_id: str, target_id: str) -> list[list[Edge]]:
    """Simple paths of length 1 or 2 from source to target."""
    paths: list[list[Edge]] = []
    for edge in network.edges:
        if edge.source == source_id and edge.target == target_id:
            paths.append([edge])
    for first in network.edges:
        if first.source != source_id or first.target == target_id:
            continue
        for second in network.edges:
            if second.source == first.target and second.target == target_id:
                paths.append([first, second])
    return paths


def _direct_edge(network: NetworkState, source_id: str, target_id: str) -> Edge | None:
    for edge in network.edges:
        if edge.source == source_id and edge.target == target_id:
            return edge
    return None


def _backup_capacity(network: NetworkState) -> float:
    return max((v.capacity_units for v in network.vehicles), default=0.0)


def _sources_with_inventory(network: NetworkState) -> list[Node]:
    return [n for n in network.nodes if n.inventory_units > 0]


def _broken_vehicle_ids(
    signal: ProbabilisticSignal | None,
    network: NetworkState,
) -> set[str]:
    """Return known vehicle IDs reported as broken down in ``signal``."""
    if signal is None:
        return set()
    known = {v.id for v in network.vehicles}
    broken: set[str] = set()
    p_break = signal.type_probabilities.get(DisruptionType.VEHICLE_BREAKDOWN, 0.0)
    if (
        (signal.top_type is DisruptionType.VEHICLE_BREAKDOWN or p_break >= 0.40)
        and signal.affected_vehicle_id
        and signal.affected_vehicle_id in known
    ):
        broken.add(signal.affected_vehicle_id)
    for sec in signal.secondary_disruptions:
        if (
            sec.disruption_type is DisruptionType.VEHICLE_BREAKDOWN
            and sec.affected_vehicle_id
            and sec.affected_vehicle_id in known
        ):
            broken.add(sec.affected_vehicle_id)
    return broken


def _surge_multiplier(node_id: str, signal: ProbabilisticSignal | None) -> float:
    """Expected demand multiplier for a parsed DEMAND_SURGE signal.

    Matches the scenario generator's boost (0.6 * severity on the affected
    store, 0.1 * severity on other stores) when DEMAND_SURGE is the dominant
    type or carries substantial probability (>= 0.25), plus any explicit
    secondary DEMAND_SURGE event from a compound message.
    """
    if signal is None:
        return 1.0
    boost = 0.0
    p_surge = signal.type_probabilities.get(DisruptionType.DEMAND_SURGE, 0.0)
    if (
        signal.top_type is DisruptionType.DEMAND_SURGE or p_surge >= 0.25
    ) and signal.severity_mean > 0.0:
        if signal.affected_node_id == node_id:
            boost += p_surge * 0.6 * signal.severity_mean
        else:
            boost += p_surge * 0.1 * signal.severity_mean
    for sec in signal.secondary_disruptions:
        if sec.disruption_type is DisruptionType.DEMAND_SURGE and sec.affected_node_id == node_id:
            boost += 0.6 * sec.severity_mean
    return 1.0 + boost


def _effective_demand(
    node: Node,
    network: NetworkState,
    epsilon: float = DEFAULT_MAX_SERVICE_SHORTFALL_PROB,
    signal: ProbabilisticSignal | None = None,
) -> float:
    """Planned quantity per store, including safety factor and surge boost.

    Explicit ``safety_stock_fraction`` wins for the base safety buffer.
    Otherwise derive the safety factor from the policy chance-constraint level
    epsilon and the scenario demand noise (sd ~= 0.15), then scale by any
    active DEMAND_SURGE multiplier from ``signal``.
    """
    if node.kind != "store":
        return node.demand_units
    if network.safety_stock_fraction > 0:
        base = node.demand_units * (1.0 + network.safety_stock_fraction)
    else:
        z = NormalDist().inv_cdf(1.0 - min(max(epsilon, 1e-6), 0.5))
        base = node.demand_units * max(1.0, 1.0 + 0.15 * z)
    return base * _surge_multiplier(node.id, signal)


def _check_plan(
    network: NetworkState,
    assignments: list[ShipmentAssignment],
    *,
    allow_blocked_edge: bool = False,
    signal: ProbabilisticSignal | None = None,
    shortfall_epsilon: float = DEFAULT_MAX_SERVICE_SHORTFALL_PROB,
) -> list[str]:
    reasons: list[str] = []
    per_source: dict[str, float] = defaultdict(float)
    per_target: dict[str, float] = defaultdict(float)
    for a in assignments:
        if a.quantity_units <= 0:
            reasons.append(f"non-positive quantity in assignment for {a.target_node_id}")
        try:
            edge = network.edge_by_id(a.edge_id)
        except KeyError:
            reasons.append(f"unknown edge {a.edge_id}")
            continue
        if edge.source != a.source_node_id or edge.target != a.target_node_id:
            reasons.append(f"edge {a.edge_id} does not match assignment endpoints")
        if edge.blocked and not allow_blocked_edge:
            reasons.append(f"edge {a.edge_id} is blocked")
        if a.quantity_units > edge.capacity_units + 1e-9:
            reasons.append(
                f"edge {a.edge_id} capacity {edge.capacity_units} below quantity {a.quantity_units}"
            )
        if a.vehicle_id != BACKUP_VEHICLE_ID:
            try:
                veh = network.vehicle_by_id(a.vehicle_id)
            except KeyError:
                reasons.append(f"unknown vehicle {a.vehicle_id}")
                continue
            if a.quantity_units > veh.capacity_units + 1e-9:
                reasons.append(
                    f"vehicle {a.vehicle_id} capacity {veh.capacity_units} "
                    f"below quantity {a.quantity_units}"
                )
        else:
            if a.quantity_units > _backup_capacity(network) + 1e-9:
                reasons.append("backup vehicle capacity below quantity")
        per_source[a.source_node_id] += a.quantity_units
        per_target[a.target_node_id] += a.quantity_units
    for node_id, qty in per_source.items():
        try:
            node = network.node_by_id(node_id)
        except KeyError:
            reasons.append(f"unknown source node {node_id}")
            continue
        if node.kind in {"depot", "supplier"} and qty > node.inventory_units + 1e-9:
            reasons.append(f"source {node_id} inventory {node.inventory_units} below planned {qty}")
    for node_id, qty in per_target.items():
        try:
            node = network.node_by_id(node_id)
        except KeyError:
            reasons.append(f"unknown target node {node_id}")
            continue
        max_dem = _effective_demand(node, network, epsilon=shortfall_epsilon, signal=signal)
        if node.demand_units > 0 and qty > max_dem + 1e-9:
            reasons.append(f"target {node_id} demand {max_dem:.1f} below planned {qty:.1f}")
    return reasons


def _est_trip_cost(network: NetworkState, edge: Edge, vehicle_id: str) -> float:
    if vehicle_id == BACKUP_VEHICLE_ID:
        hourly = max((v.cost_per_hour for v in network.vehicles), default=0.0)
    else:
        hourly = network.vehicle_by_id(vehicle_id).cost_per_hour
    return edge.cost_per_trip + hourly * edge.travel_mean_hours


def _est_path_travel_with_buffer(path: list[Edge]) -> float:
    """Estimated path travel time including a conservative uncertainty buffer."""
    mean_t = sum(e.travel_mean_hours for e in path)
    sd_t = (sum(e.travel_sd_hours**2 for e in path)) ** 0.5
    return mean_t + UNCERTAINTY_Z * sd_t


def _est_path_cost(network: NetworkState, path: list[Edge], vehicle_id: str) -> float:
    """Estimate total cost across all legs of a single- or multi-hop path."""
    return sum(_est_trip_cost(network, edge, vehicle_id) for edge in path)


def _est_assignment_score(
    network: NetworkState,
    path: list[Edge],
    vehicle,
    store_id: str,
    demand: float,
) -> float:
    """VRPTW-style time-, deadline-, and uncertainty-aware assignment cost."""
    base_cost = _est_path_cost(network, path, vehicle.id)
    est_travel = _est_path_travel_with_buffer(path)
    load_time = 0.25 + 0.5 * (demand / max(vehicle.capacity_units, 1e-9))
    est_arrival = (
        max(network.current_time_hours, vehicle.available_at_hours) + load_time + est_travel
    )
    deadline = network.node_by_id(store_id).deadline_hours
    tardiness = max(0.0, est_arrival - deadline) if deadline is not None else 0.0
    tardiness_penalty = network.delay_penalty_per_unit_hour * demand * tardiness
    # One objective shared by every backend: base path cost + first-trip
    # tardiness (CP-SAT adds cumulative sequencing tardiness instead).
    return base_cost + tardiness_penalty


def _solve_greedy(
    network: NetworkState,
    stores: list[str],
    demands: dict[str, float],
    path_by_store: dict[str, list[Edge]],
    vehicles: list,
    feasible: dict[tuple[str, str], bool],
) -> dict[str, str] | None:
    # Per-trip capacity semantics (same as checker/simulator): a vehicle may
    # run several trips sequentially, so feasibility is per store
    # (demand <= vehicle capacity), not a cumulative one-shot limit.
    assignment: dict[str, str] = {}
    # Earliest-deadline-first order for time-window awareness.
    ordered_stores = sorted(
        stores,
        key=lambda s: (
            network.node_by_id(s).deadline_hours
            if network.node_by_id(s).deadline_hours is not None
            else float("inf"),
            -demands[s],
        ),
    )
    for store in ordered_stores:
        candidates = [v for v in vehicles if feasible[v.id, store]]
        if not candidates:
            return None
        path = path_by_store[store]
        best = min(
            candidates,
            key=lambda v: _est_assignment_score(network, path, v, store, demands[store]),
        )
        assignment[store] = best.id
    return assignment


def solve_vehicle_assignment_with_backend(
    network: NetworkState,
    demands: dict[str, float],
    path_by_store: dict[str, list[Edge]],
    excluded_vehicle_ids: set[str] | None = None,
    breakdown_delay_hours: float = 0.0,
) -> tuple[dict[str, str] | None, str]:
    """Assign each store to one vehicle minimizing cost + deadline tardiness.

    Tries OR-Tools CP-SAT, then PuLP/CBC, then earliest-deadline greedy fallback.
    When ``excluded_vehicle_ids`` is given, healthy vehicles are tried first;
    only if no healthy-only assignment is feasible does the solver fall back to
    all vehicles with ``breakdown_delay_hours`` added to broken-vehicle
    availability so it still avoids them whenever possible.
    Returns ``(assignment_or_none, actual_backend_used)``.
    """
    stores = [s for s, d in demands.items() if d > 0]
    excluded = excluded_vehicle_ids or set()
    healthy = [v for v in network.vehicles if v.capacity_units > 0 and v.id not in excluded]
    if excluded and healthy:
        healthy_feasible = {
            (v.id, s): v.capacity_units >= demands[s] for v in healthy for s in stores
        }
        if all(any(healthy_feasible[v.id, s] for v in healthy) for s in stores):
            vehicles = healthy
        else:
            # Healthy fleet lacks capacity for at least one store: fall back to
            # all vehicles with broken vehicles penalized by breakdown duration.
            vehicles = [
                v.model_copy(
                    update={"available_at_hours": v.available_at_hours + breakdown_delay_hours}
                )
                if v.id in excluded and breakdown_delay_hours > 0
                else v
                for v in network.vehicles
                if v.capacity_units > 0
            ]
    else:
        vehicles = [v for v in network.vehicles if v.capacity_units > 0]
    if not stores or not vehicles:
        return None, "enumeration"
    feasible = {(v.id, s): v.capacity_units >= demands[s] for v in vehicles for s in stores}
    if not all(any(feasible[v.id, s] for v in vehicles) for s in stores):
        return None, "enumeration"

    try:
        result = _solve_ortools(network, demands, path_by_store, vehicles, feasible)
        if result is not None:
            return result, "ortools"
    except ImportError:
        pass
    except Exception:
        pass

    try:
        result = _solve_pulp(network, demands, path_by_store, vehicles, feasible)
        if result is not None:
            return result, "pulp"
    except ImportError:
        pass
    except Exception:
        pass

    result = _solve_greedy(network, stores, demands, path_by_store, vehicles, feasible)
    return result, "enumeration"


def solve_vehicle_assignment(
    network: NetworkState,
    demands: dict[str, float],
    path_by_store: dict[str, list[Edge]],
) -> dict[str, str] | None:
    """Assign each store to one vehicle minimizing time-aware path cost."""
    result, _ = solve_vehicle_assignment_with_backend(network, demands, path_by_store)
    return result


def _solve_ortools(network, demands, path_by_store, vehicles, feasible):
    from ortools.sat.python import cp_model

    scale = 100
    model = cp_model.CpModel()
    x = {}
    tardiness = {}
    base_time = network.current_time_hours
    for v in vehicles:
        for s in demands:
            if demands[s] > 0 and feasible[(v.id, s)]:
                x[v.id, s] = model.NewBoolVar(f"x_{v.id}_{s}")
    for s in demands:
        if demands[s] > 0:
            model.Add(sum(x[v.id, s] for v in vehicles if (v.id, s) in x) == 1)
    for v in vehicles:
        # Per-trip capacity semantics: x only exists when demand <= vehicle
        # capacity for that single trip; vehicles run sequential trips and
        # cumulative time (incl. return legs) is modelled below.
        # Cumulative time-window estimate accounting for return legs.
        ordered_s = sorted(
            [s for s in demands if demands[s] > 0 and (v.id, s) in x],
            key=lambda s: (
                network.node_by_id(s).deadline_hours
                if network.node_by_id(s).deadline_hours is not None
                else float("inf")
            ),
        )
        cum_time_int = int(round(max(base_time, v.available_at_hours) * scale))
        running = model.NewIntVar(0, 10000 * scale, f"t_{v.id}_init")
        model.Add(running == cum_time_int)
        for s in ordered_s:
            path = path_by_store[s]
            leg_t = int(round(_est_path_travel_with_buffer(path) * scale))
            load_t = int(round((0.25 + 0.5 * (demands[s] / max(v.capacity_units, 1e-9))) * scale))
            ret_t = int(round(sum(e.travel_mean_hours for e in path) * scale))
            arr = model.NewIntVar(0, 10000 * scale, f"arr_{v.id}_{s}")
            model.Add(arr == running + load_t + leg_t).OnlyEnforceIf(x[v.id, s])
            model.Add(arr == 0).OnlyEnforceIf(x[v.id, s].Not())
            deadline = network.node_by_id(s).deadline_hours
            if deadline is not None:
                late = model.NewIntVar(0, 10000 * scale, f"late_{v.id}_{s}")
                model.Add(late >= arr - int(round(deadline * scale))).OnlyEnforceIf(x[v.id, s])
                model.Add(late == 0).OnlyEnforceIf(x[v.id, s].Not())
                tardiness[v.id, s] = late
            nxt = model.NewIntVar(0, 10000 * scale, f"t_next_{v.id}_{s}")
            model.Add(nxt == running + load_t + leg_t + ret_t).OnlyEnforceIf(x[v.id, s])
            model.Add(nxt == running).OnlyEnforceIf(x[v.id, s].Not())
            running = nxt

    cost_terms = [
        x[v.id, s] * int(round(_est_path_cost(network, path_by_store[s], v.id) * scale))
        for v in vehicles
        for s in demands
        if (v.id, s) in x
    ]
    late_terms = [
        tardiness[v.id, s] * max(1, int(round(network.delay_penalty_per_unit_hour * demands[s])))
        for (v_id, s) in tardiness
        for v in vehicles
        if v.id == v_id
    ]
    model.Minimize(sum(cost_terms) + sum(late_terms))
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = 5.0
    status = solver.Solve(model)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return None
    return {
        s: next(v.id for v in vehicles if (v.id, s) in x and solver.Value(x[v.id, s]))
        for s in demands
        if demands[s] > 0
    }


def _solve_pulp(network, demands, path_by_store, vehicles, feasible):
    import pulp

    prob = pulp.LpProblem("vehicle_assignment_vrptw", pulp.LpMinimize)
    x = {}
    for v in vehicles:
        for s in demands:
            if demands[s] > 0 and feasible[(v.id, s)]:
                x[v.id, s] = pulp.LpVariable(f"x_{v.id}_{s}", cat="Binary")
    for s in demands:
        if demands[s] > 0:
            prob += pulp.lpSum(x[v.id, s] for v in vehicles if (v.id, s) in x) == 1
    # Per-trip capacity semantics: x exists only when demand <= vehicle
    # capacity for that trip (vehicles run sequential trips, as in the sim).
    prob += pulp.lpSum(
        x[v.id, s] * _est_assignment_score(network, path_by_store[s], v, s, demands[s])
        for v in vehicles
        for s in demands
        if (v.id, s) in x
    )
    prob.solve(pulp.PULP_CBC_CMD(msg=0))
    if pulp.LpStatus[prob.status] != "Optimal":
        return None
    return {
        s: next(v.id for v in vehicles if (v.id, s) in x and x[v.id, s].value() > 0.5)
        for s in demands
        if demands[s] > 0
    }


def _make_plan(
    plan_id: str,
    strategy: str,
    assignments: list[ShipmentAssignment],
    fixed_cost: float,
    network: NetworkState,
    diagnostics: list[str] | None,
    *,
    use_backup: bool = False,
    split_fraction: float | None = None,
    allow_blocked_edge: bool = False,
    node_inferred: bool = False,
    signal: ProbabilisticSignal | None = None,
    shortfall_epsilon: float = DEFAULT_MAX_SERVICE_SHORTFALL_PROB,
) -> RecoveryPlan | None:
    reasons = _check_plan(
        network,
        assignments,
        allow_blocked_edge=allow_blocked_edge,
        signal=signal,
        shortfall_epsilon=shortfall_epsilon,
    )
    if reasons:
        if diagnostics is not None:
            diagnostics.extend(f"{plan_id}: {r}" for r in reasons)
        return None
    return RecoveryPlan(
        plan_id=plan_id,
        strategy=strategy,  # type: ignore[arg-type]
        assignments=assignments,
        use_backup_vehicle=use_backup,
        split_fraction=split_fraction,
        fixed_cost=fixed_cost,
        feasible=True,
        node_inferred=node_inferred,
    )


def _baseline_assignments_for_unaffected(
    network: NetworkState,
    source_id: str,
    unaffected_stores: list[Node],
    vehicles: list,
    path_assignments_fn,
    diagnostics: list[str] | None = None,
    blocked_edge_ids: set[str] | None = None,
    shortfall_epsilon: float = DEFAULT_MAX_SERVICE_SHORTFALL_PROB,
    signal: ProbabilisticSignal | None = None,
) -> list[ShipmentAssignment]:
    """Build baseline delivery assignments for stores not targeted by the disruption."""
    if not unaffected_stores or not vehicles:
        return []
    blocked = blocked_edge_ids or set()
    out: list[ShipmentAssignment] = []
    veh_load: dict[str, float] = {v.id: 0.0 for v in vehicles}
    for idx, store in enumerate(unaffected_stores):
        eff_dem = _effective_demand(store, network, shortfall_epsilon, signal=signal)
        options = _paths(network, source_id, store.id)
        if not options:
            continue
        usable = [
            p for p in options if all(not e.blocked and e.id not in blocked for e in p)
        ] or options
        path = min(usable, key=lambda p: sum(e.cost_per_trip for e in p))
        eligible = [v for v in vehicles if v.capacity_units >= eff_dem]
        if not eligible:
            if diagnostics is not None:
                diagnostics.append(
                    f"baseline_{store.id}: no vehicle capacity >= demand {eff_dem:.1f}"
                )
            continue
        veh = min(
            eligible,
            key=lambda v: (veh_load[v.id], _est_path_cost(network, path, v.id)),
        )
        veh_load[veh.id] += eff_dem
        out.extend(path_assignments_fn(path, veh.id, eff_dem, offset=0.0, priority=3 + idx))
    return out


def generate_plans(
    signal: ProbabilisticSignal,
    network: NetworkState,
    max_plans: int = 24,
    diagnostics: list[str] | None = None,
    shortfall_epsilon: float = DEFAULT_MAX_SERVICE_SHORTFALL_PROB,
) -> list[RecoveryPlan]:
    """Generate parameterized feasible recovery plans.

    If ``signal.affected_node_id`` is missing or unknown, candidate plans still
    cover the full network for human review, but are marked ``node_inferred=True``
    so the Risk Gate never silently auto-approves them (issue #3).
    """
    plans: list[RecoveryPlan] = []
    sources = _sources_with_inventory(network)
    if not sources:
        if diagnostics is not None:
            diagnostics.append("no source node with inventory")
        return plans
    source = sources[0]
    stores = [n for n in network.nodes if n.kind == "store" and n.demand_units > 0]
    if not stores:
        return plans

    affected = signal.affected_node_id
    matched_target = next((n for n in stores if n.id == affected), None)
    node_inferred = matched_target is None
    if node_inferred:
        target = max(stores, key=lambda n: n.demand_units)
        if diagnostics is not None:
            diagnostics.append(
                f"affected node '{affected}' not identified; flagged node_inferred=True "
                f"(fallback target {target.id}) for human review"
            )
    else:
        target = matched_target

    blocked_edges: set[str] = set()
    if signal.affected_edge_id:
        blocked_edges.add(signal.affected_edge_id)

    unaffected_stores = [n for n in stores if n.id != target.id]
    demand = _effective_demand(target, network, shortfall_epsilon, signal=signal)
    node_tag = target.id
    direct = _direct_edge(network, source.id, target.id)
    alt_paths = [
        p
        for p in _paths(network, source.id, target.id)
        if len(p) > 1 and all(e.id not in blocked_edges for e in p)
    ]
    if not alt_paths:
        alt_paths = [p for p in _paths(network, source.id, target.id) if len(p) > 1]
    alt_path = alt_paths[0] if alt_paths else None
    broken_vehicles = _broken_vehicle_ids(signal, network)
    healthy_vehicles = [v for v in network.vehicles if v.id not in broken_vehicles]
    vehicles = healthy_vehicles if healthy_vehicles else network.vehicles
    duration = signal.duration_mean_hours

    def path_assignments(path, vehicle_id, qty, offset=0.0, priority=1):
        out = []
        for leg_i, edge in enumerate(path):
            out.append(
                ShipmentAssignment(
                    vehicle_id=vehicle_id,
                    source_node_id=edge.source,
                    target_node_id=edge.target,
                    edge_id=edge.id,
                    quantity_units=qty,
                    departure_offset_hours=offset if leg_i == 0 else 0.0,
                    priority=priority + leg_i,
                )
            )
        return out

    baseline = _baseline_assignments_for_unaffected(
        network,
        source.id,
        unaffected_stores,
        vehicles,
        path_assignments,
        diagnostics,
        blocked_edge_ids=blocked_edges,
        shortfall_epsilon=shortfall_epsilon,
        signal=signal,
    )

    template_cap = max(0, max_plans - 1) if max_plans > 0 else 0

    def add_template(plan: RecoveryPlan | None) -> None:
        if plan is not None and len(plans) < template_cap:
            plans.append(plan)

    if direct is not None:
        for veh in vehicles:
            if veh.capacity_units >= demand:
                wait_leg = path_assignments([direct], veh.id, demand, offset=round(duration, 3))
                add_template(
                    _make_plan(
                        f"wait_{node_tag}_{veh.id}",
                        "wait",
                        [*wait_leg, *baseline],
                        0.0,
                        network,
                        diagnostics,
                        allow_blocked_edge=True,
                        node_inferred=node_inferred,
                        signal=signal,
                        shortfall_epsilon=shortfall_epsilon,
                    )
                )
        if vehicles and vehicles[0].capacity_units >= demand:
            add_template(
                _make_plan(
                    f"wait_{node_tag}_early",
                    "wait",
                    [
                        *path_assignments(
                            [direct],
                            vehicles[0].id,
                            demand,
                            offset=round(duration / 2, 3),
                        ),
                        *baseline,
                    ],
                    0.0,
                    network,
                    diagnostics,
                    allow_blocked_edge=True,
                    node_inferred=node_inferred,
                    signal=signal,
                    shortfall_epsilon=shortfall_epsilon,
                )
            )

    if alt_path is not None:
        for veh in vehicles:
            if veh.capacity_units >= demand:
                add_template(
                    _make_plan(
                        f"reroute_{node_tag}_{veh.id}",
                        "reroute",
                        [*path_assignments(alt_path, veh.id, demand), *baseline],
                        0.0,
                        network,
                        diagnostics,
                        node_inferred=node_inferred,
                        signal=signal,
                        shortfall_epsilon=shortfall_epsilon,
                    )
                )

    if direct is not None and _backup_capacity(network) >= demand:
        add_template(
            _make_plan(
                f"backup_{node_tag}",
                "backup_vehicle",
                [*path_assignments([direct], BACKUP_VEHICLE_ID, demand), *baseline],
                network.backup_vehicle_cost,
                network,
                diagnostics,
                use_backup=True,
                node_inferred=node_inferred,
                signal=signal,
                shortfall_epsilon=shortfall_epsilon,
            )
        )

    if direct is not None and len(vehicles) >= 2:
        v1, v2 = vehicles[0], vehicles[1]
        for frac in (0.25, 0.5, 0.75):
            q1, q2 = demand * frac, demand * (1 - frac)
            if q1 <= v1.capacity_units and q2 <= v2.capacity_units:
                add_template(
                    _make_plan(
                        f"split_{node_tag}_{frac:.2f}",
                        "split_shipment",
                        [
                            *path_assignments([direct], v1.id, q1, priority=1),
                            *path_assignments([direct], v2.id, q2, priority=2),
                            *baseline,
                        ],
                        0.0,
                        network,
                        diagnostics,
                        split_fraction=frac,
                        node_inferred=node_inferred,
                        signal=signal,
                        shortfall_epsilon=shortfall_epsilon,
                    )
                )

    if direct is not None and alt_path is not None and len(vehicles) >= 2:
        v1, v2 = vehicles[0], vehicles[1]
        for frac in (0.25, 0.5, 0.75):
            q1, q2 = demand * frac, demand * (1 - frac)
            if q1 <= v1.capacity_units and q2 <= v2.capacity_units:
                add_template(
                    _make_plan(
                        f"combined_{node_tag}_{frac:.2f}",
                        "combined",
                        [
                            *path_assignments([direct], v1.id, q1, priority=1),
                            *path_assignments(alt_path, v2.id, q2, priority=2),
                            *baseline,
                        ],
                        0.0,
                        network,
                        diagnostics,
                        split_fraction=frac,
                        node_inferred=node_inferred,
                        signal=signal,
                        shortfall_epsilon=shortfall_epsilon,
                    )
                )

    if direct is not None and alt_path is not None and vehicles:
        frac = 0.5
        q1, q2 = demand * frac, demand * (1 - frac)
        if q1 <= _backup_capacity(network) and q2 <= vehicles[0].capacity_units:
            add_template(
                _make_plan(
                    f"combined_backup_{node_tag}_{frac:.2f}",
                    "combined",
                    [
                        *path_assignments([direct], BACKUP_VEHICLE_ID, q1, priority=1),
                        *path_assignments(alt_path, vehicles[0].id, q2, priority=2),
                        *baseline,
                    ],
                    network.backup_vehicle_cost,
                    network,
                    diagnostics,
                    use_backup=True,
                    split_fraction=frac,
                    node_inferred=node_inferred,
                    signal=signal,
                    shortfall_epsilon=shortfall_epsilon,
                )
            )

    demands = {
        n.id: _effective_demand(n, network, shortfall_epsilon, signal=signal) for n in stores
    }
    path_by_store: dict[str, list[Edge]] = {}
    for store in stores:
        options = _paths(network, source.id, store.id)
        if not options:
            path_by_store = {}
            break
        usable = [
            p for p in options if all(not e.blocked and e.id not in blocked_edges for e in p)
        ] or options
        path_by_store[store.id] = min(usable, key=lambda p: sum(e.cost_per_trip for e in p))
    if path_by_store:
        solved, actual_backend = solve_vehicle_assignment_with_backend(
            network,
            demands,
            path_by_store,
            excluded_vehicle_ids=broken_vehicles,
            breakdown_delay_hours=duration * max(signal.severity_mean, 0.5),
        )
        if solved is not None:
            assigns: list[ShipmentAssignment] = []
            for store_id, vehicle_id in solved.items():
                assigns.extend(
                    path_assignments(path_by_store[store_id], vehicle_id, demands[store_id])
                )
            solver_plan = _make_plan(
                f"solver_{actual_backend}",
                "reroute",
                assigns,
                0.0,
                network,
                diagnostics,
                node_inferred=node_inferred,
                signal=signal,
                shortfall_epsilon=shortfall_epsilon,
            )
            if solver_plan is not None and len(plans) < max_plans:
                plans.append(solver_plan)

    return plans[:max_plans]
