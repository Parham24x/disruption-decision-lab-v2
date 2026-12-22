"""Parameterized recovery-plan generation.

Plans are parameterized by vehicle, path, quantities, split fractions and
departure offsets — not four fixed labels. A solver (OR-Tools CP-SAT, then
PuLP/CBC, then greedy enumeration fallback) assigns stores to vehicles for
at least one optimized plan; enumeration generates the strategy templates.
"""

from collections import defaultdict

from disruption_lab.models import (
    Edge,
    NetworkState,
    Node,
    ProbabilisticSignal,
    RecoveryPlan,
    ShipmentAssignment,
)

BACKUP_VEHICLE_ID = "BACKUP"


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


def _vehicle_capacity(network: NetworkState, vehicle_id: str) -> float:
    if vehicle_id == BACKUP_VEHICLE_ID:
        return _backup_capacity(network)
    return network.vehicle_by_id(vehicle_id).capacity_units


def _sources_with_inventory(network: NetworkState) -> list[Node]:
    return [n for n in network.nodes if n.inventory_units > 0]


def _check_plan(
    network: NetworkState,
    assignments: list[ShipmentAssignment],
    *,
    allow_blocked_edge: bool = False,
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
        # Intermediate hub/store legs are transshipment, not inventory draws.
        if node.kind in {"depot", "supplier"} and qty > node.inventory_units + 1e-9:
            reasons.append(
                f"source {node_id} inventory {node.inventory_units} below planned {qty}"
            )
    for node_id, qty in per_target.items():
        try:
            dem = network.node_by_id(node_id).demand_units
        except KeyError:
            reasons.append(f"unknown target node {node_id}")
            continue
        if dem > 0 and qty > dem + 1e-9:
            reasons.append(f"target {node_id} demand {dem} below planned {qty}")
    return reasons


def _est_trip_cost(network: NetworkState, edge: Edge, vehicle_id: str) -> float:
    if vehicle_id == BACKUP_VEHICLE_ID:
        hourly = max((v.cost_per_hour for v in network.vehicles), default=0.0)
    else:
        hourly = network.vehicle_by_id(vehicle_id).cost_per_hour
    return edge.cost_per_trip + hourly * edge.travel_mean_hours


def _est_path_cost(network: NetworkState, path: list[Edge], vehicle_id: str) -> float:
    """Estimate total cost across all legs of a single- or multi-hop path."""
    return sum(_est_trip_cost(network, edge, vehicle_id) for edge in path)


def _solve_greedy(
    network: NetworkState,
    stores: list[str],
    demands: dict[str, float],
    path_by_store: dict[str, list[Edge]],
    vehicles: list,
    feasible: dict[tuple[str, str], bool],
) -> dict[str, str] | None:
    remaining = {v.id: v.capacity_units for v in vehicles}
    assignment: dict[str, str] = {}
    for store in stores:
        candidates = [
            v
            for v in vehicles
            if feasible[v.id, store] and remaining[v.id] >= demands[store]
        ]
        if not candidates:
            return None
        path = path_by_store[store]
        best = min(candidates, key=lambda v: _est_path_cost(network, path, v.id))
        assignment[store] = best.id
        remaining[best.id] -= demands[store]
    return assignment


def solve_vehicle_assignment_with_backend(
    network: NetworkState,
    demands: dict[str, float],
    path_by_store: dict[str, list[Edge]],
) -> tuple[dict[str, str] | None, str]:
    """Assign each store to one vehicle minimising total path cost.

    Tries OR-Tools CP-SAT, then PuLP/CBC, then greedy enumeration.
    Returns ``(assignment_or_none, actual_backend_used)``.
    """
    stores = [s for s, d in demands.items() if d > 0]
    vehicles = [v for v in network.vehicles if v.capacity_units > 0]
    if not stores or not vehicles:
        return None, "enumeration"
    feasible = {
        (v.id, s): v.capacity_units >= demands[s]
        for v in vehicles
        for s in stores
    }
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
    """Assign each store to one vehicle minimising estimated path cost."""
    result, _ = solve_vehicle_assignment_with_backend(network, demands, path_by_store)
    return result


def _solve_ortools(network, demands, path_by_store, vehicles, feasible):
    from ortools.sat.python import cp_model

    scale = 1000
    model = cp_model.CpModel()
    x = {}
    for v in vehicles:
        for s in demands:
            if demands[s] > 0 and feasible[(v.id, s)]:
                x[v.id, s] = model.NewBoolVar(f"x_{v.id}_{s}")
    for s in demands:
        if demands[s] > 0:
            model.Add(sum(x[v.id, s] for v in vehicles if (v.id, s) in x) == 1)
    for v in vehicles:
        model.Add(
            sum(x[v.id, s] * int(round(demands[s] * scale)) for s in demands if (v.id, s) in x)
            <= int(round(v.capacity_units * scale))
        )
    objective = sum(
        x[v.id, s] * int(round(_est_path_cost(network, path_by_store[s], v.id) * scale))
        for v in vehicles
        for s in demands
        if (v.id, s) in x
    )
    model.Minimize(objective)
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

    prob = pulp.LpProblem("vehicle_assignment", pulp.LpMinimize)
    x = {}
    for v in vehicles:
        for s in demands:
            if demands[s] > 0 and feasible[(v.id, s)]:
                x[v.id, s] = pulp.LpVariable(f"x_{v.id}_{s}", cat="Binary")
    for s in demands:
        if demands[s] > 0:
            prob += pulp.lpSum(x[v.id, s] for v in vehicles if (v.id, s) in x) == 1
    for v in vehicles:
        prob += (
            pulp.lpSum(x[v.id, s] * demands[s] for s in demands if (v.id, s) in x)
            <= v.capacity_units
        )
    prob += pulp.lpSum(
        x[v.id, s] * _est_path_cost(network, path_by_store[s], v.id)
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
) -> RecoveryPlan | None:
    reasons = _check_plan(network, assignments, allow_blocked_edge=allow_blocked_edge)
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
    )


def _baseline_assignments_for_unaffected(
    network: NetworkState,
    source_id: str,
    unaffected_stores: list[Node],
    vehicles: list,
    path_assignments_fn,
    diagnostics: list[str] | None = None,
) -> list[ShipmentAssignment]:
    """Build baseline delivery assignments for stores not targeted by the disruption.

    Ensures template/heuristic plans cover the full network consistently with
    the solver plan so benchmark comparisons remain fair.
    """
    if not unaffected_stores or not vehicles:
        return []
    out: list[ShipmentAssignment] = []
    # Assign unaffected stores on their cheapest usable path, round-robin over
    # vehicles that have enough capacity for the store demand.
    veh_load: dict[str, float] = {v.id: 0.0 for v in vehicles}
    for idx, store in enumerate(unaffected_stores):
        options = _paths(network, source_id, store.id)
        if not options:
            continue
        usable = [p for p in options if all(not e.blocked for e in p)] or options
        path = min(usable, key=lambda p: sum(e.cost_per_trip for e in p))
        eligible = [v for v in vehicles if v.capacity_units >= store.demand_units]
        if not eligible:
            if diagnostics is not None:
                diagnostics.append(
                    f"baseline_{store.id}: no vehicle capacity >= demand {store.demand_units}"
                )
            continue
        # Prefer least-loaded eligible vehicle for realistic fleet balance.
        veh = min(eligible, key=lambda v: (veh_load[v.id], _est_path_cost(network, path, v.id)))
        veh_load[veh.id] += store.demand_units
        out.extend(
            path_assignments_fn(path, veh.id, store.demand_units, offset=0.0, priority=3 + idx)
        )
    return out


def generate_plans(
    signal: ProbabilisticSignal,
    network: NetworkState,
    max_plans: int = 24,
    diagnostics: list[str] | None = None,
) -> list[RecoveryPlan]:
    """Generate parameterized feasible recovery plans.

    Every template plan covers the full network by pairing its recovery action
    for the disrupted store with baseline deliveries for unaffected stores,
    keeping comparisons against the solver plan fair. Infeasible candidates are
    filtered out; when ``diagnostics`` is supplied, every rejection reason is
    appended to it.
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
    target = next((n for n in stores if n.id == affected), None) or max(
        stores, key=lambda n: n.demand_units
    )
    unaffected_stores = [n for n in stores if n.id != target.id]
    demand = target.demand_units
    node_tag = target.id
    direct = _direct_edge(network, source.id, target.id)
    alt_paths = [p for p in _paths(network, source.id, target.id) if len(p) > 1]
    alt_path = alt_paths[0] if alt_paths else None
    vehicles = network.vehicles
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
        network, source.id, unaffected_stores, vehicles, path_assignments, diagnostics
    )

    # Reserve 1 slot so the solver plan is never dropped by max_plans.
    template_cap = max(0, max_plans - 1) if max_plans > 0 else 0

    def add_template(plan: RecoveryPlan | None) -> None:
        if plan is not None and len(plans) < template_cap:
            plans.append(plan)

    # Wait plans on the direct edge, departing after expected clearance.
    if direct is not None:
        for veh in vehicles:
            if veh.capacity_units >= demand:
                wait_leg = path_assignments([direct], veh.id, demand, offset=round(duration, 3))
                add_template(_make_plan(
                    f"wait_{node_tag}_{veh.id}",
                    "wait",
                    [*wait_leg, *baseline],
                    0.0, network, diagnostics, allow_blocked_edge=True,
                ))
            elif diagnostics is not None:
                diagnostics.append(
                    f"wait_{node_tag}_{veh.id}: vehicle {veh.id} capacity "
                    f"{veh.capacity_units} below demand {demand}"
                )
        if vehicles and vehicles[0].capacity_units >= demand:
            add_template(_make_plan(
                f"wait_{node_tag}_early",
                "wait",
                [
                    *path_assignments(
                        [direct], vehicles[0].id, demand, offset=round(duration / 2, 3)
                    ),
                    *baseline,
                ],
                0.0, network, diagnostics, allow_blocked_edge=True,
            ))

    # Reroute plans through the alternate path, per vehicle.
    if alt_path is not None:
        for veh in vehicles:
            if veh.capacity_units >= demand:
                add_template(_make_plan(
                    f"reroute_{node_tag}_{veh.id}",
                    "reroute",
                    [*path_assignments(alt_path, veh.id, demand), *baseline],
                    0.0, network, diagnostics,
                ))
            elif diagnostics is not None:
                diagnostics.append(
                    f"reroute_{node_tag}_{veh.id}: vehicle {veh.id} capacity "
                    f"{veh.capacity_units} below demand {demand}"
                )

    # Backup-vehicle plan on the direct edge.
    if direct is not None:
        if _backup_capacity(network) >= demand:
            add_template(_make_plan(
                f"backup_{node_tag}",
                "backup_vehicle",
                [*path_assignments([direct], BACKUP_VEHICLE_ID, demand), *baseline],
                network.backup_vehicle_cost, network, diagnostics, use_backup=True,
            ))
        elif diagnostics is not None:
            diagnostics.append(
                f"backup_{node_tag}: backup vehicle capacity "
                f"{_backup_capacity(network)} below demand {demand}"
            )

    # Split plans on the direct edge across the first two vehicles.
    if direct is not None and len(vehicles) >= 2:
        v1, v2 = vehicles[0], vehicles[1]
        for frac in (0.25, 0.5, 0.75):
            q1, q2 = demand * frac, demand * (1 - frac)
            if q1 <= v1.capacity_units and q2 <= v2.capacity_units:
                add_template(_make_plan(
                    f"split_{node_tag}_{frac:.2f}",
                    "split_shipment",
                    [
                        *path_assignments([direct], v1.id, q1, priority=1),
                        *path_assignments([direct], v2.id, q2, priority=2),
                        *baseline,
                    ],
                    0.0, network, diagnostics, split_fraction=frac,
                ))

    # Combined plans: part direct, part via alternate path.
    if direct is not None and alt_path is not None and len(vehicles) >= 2:
        v1, v2 = vehicles[0], vehicles[1]
        for frac in (0.25, 0.5, 0.75):
            q1, q2 = demand * frac, demand * (1 - frac)
            if q1 <= v1.capacity_units and q2 <= v2.capacity_units:
                add_template(_make_plan(
                    f"combined_{node_tag}_{frac:.2f}",
                    "combined",
                    [
                        *path_assignments([direct], v1.id, q1, priority=1),
                        *path_assignments(alt_path, v2.id, q2, priority=2),
                        *baseline,
                    ],
                    0.0, network, diagnostics, split_fraction=frac,
                ))

    # Combined backup + split: part by backup direct, part rerouted.
    if direct is not None and alt_path is not None and vehicles:
        frac = 0.5
        q1, q2 = demand * frac, demand * (1 - frac)
        if q1 <= _backup_capacity(network) and q2 <= vehicles[0].capacity_units:
            add_template(_make_plan(
                f"combined_backup_{node_tag}_{frac:.2f}",
                "combined",
                [
                    *path_assignments([direct], BACKUP_VEHICLE_ID, q1, priority=1),
                    *path_assignments(alt_path, vehicles[0].id, q2, priority=2),
                    *baseline,
                ],
                network.backup_vehicle_cost, network, diagnostics,
                use_backup=True, split_fraction=frac,
            ))

    # Solver-optimized plan covering all stores on their cheapest paths.
    demands = {n.id: n.demand_units for n in stores}
    path_by_store: dict[str, list[Edge]] = {}
    for store in stores:
        options = _paths(network, source.id, store.id)
        if not options:
            path_by_store = {}
            break
        # Prefer paths whose edges are all unblocked; cheapest otherwise.
        usable = [p for p in options if all(not e.blocked for e in p)] or options
        path_by_store[store.id] = min(
            usable, key=lambda p: sum(e.cost_per_trip for e in p)
        )
    if path_by_store:
        solved, actual_backend = solve_vehicle_assignment_with_backend(
            network, demands, path_by_store
        )
        if solved is not None:
            assigns: list[ShipmentAssignment] = []
            for store_id, vehicle_id in solved.items():
                assigns.extend(
                    path_assignments(path_by_store[store_id], vehicle_id, demands[store_id])
                )
            solver_plan = _make_plan(
                f"solver_{actual_backend}", "reroute", assigns, 0.0, network, diagnostics
            )
            if solver_plan is not None and len(plans) < max_plans:
                plans.append(solver_plan)
        elif diagnostics is not None:
            diagnostics.append(
                "solver: no feasible vehicle assignment (insufficient capacity)"
            )

    return plans[:max_plans]
