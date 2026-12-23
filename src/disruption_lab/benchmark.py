"""Synthetic benchmark protocol (spec section 14).

Improvements over v1:
- Parser-independent ``heuristic_only`` baseline (issue #17).
- Risk-coverage / selective-prediction curve (issue #18).
- Multi-network scaling & simultaneous-disruption stress test (issue #19).
- Out-of-template Persian/English parser evaluation (issue #15).
- Exact CVaR95 and probabilistic service-level chance constraint (#1, #2).
"""

import csv
import json
import time
from collections import defaultdict
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from disruption_lab.calibration import evaluate_messages  # noqa: E402
from disruption_lab.gate import RiskBudget, evaluate_gate  # noqa: E402
from disruption_lab.models import (  # noqa: E402
    DisruptionType,
    Edge,
    NetworkState,
    Node,
    ProbabilisticSignal,
    RecoveryPlan,
    ShipmentAssignment,
    Vehicle,
)
from disruption_lab.pareto import SelectionWeights, mark_pareto, selection_score  # noqa: E402
from disruption_lab.parser import parse_message  # noqa: E402
from disruption_lab.planner import BACKUP_VEHICLE_ID, _paths, generate_plans  # noqa: E402
from disruption_lab.scenarios import generate_scenarios  # noqa: E402
from disruption_lab.simulation import evaluate_plans  # noqa: E402

_REPO_ROOT = Path(__file__).resolve().parents[2]
_DEFAULT_NETWORK = _REPO_ROOT / "examples" / "network.json"
_DEFAULT_DATA = _REPO_ROOT / "data" / "parser_messages_fa_en.csv"
_DEFAULT_OOD_DATA = _REPO_ROOT / "data" / "parser_messages_ood_fa_en.csv"

ARM_NAMES = [
    "heuristic_only",
    "parser_heuristic",
    "deterministic_opt_only",
    "parser_sim_no_gate",
    "parser_opt_sim_no_gate",
    "full_system_gate",
    "oracle_upper_bound",
]

_TYPE_WEIGHTS = [
    (DisruptionType.ROUTE_BLOCKAGE, 0.35),
    (DisruptionType.VEHICLE_BREAKDOWN, 0.20),
    (DisruptionType.DEMAND_SURGE, 0.15),
    (DisruptionType.SUPPLIER_DELAY, 0.20),
    (DisruptionType.NONE, 0.10),
]
_DURATION_RANGES = {
    DisruptionType.ROUTE_BLOCKAGE: (2.0, 10.0),
    DisruptionType.VEHICLE_BREAKDOWN: (2.0, 8.0),
    DisruptionType.DEMAND_SURGE: (1.0, 6.0),
    DisruptionType.SUPPLIER_DELAY: (4.0, 16.0),
    DisruptionType.NONE: (0.0, 0.0),
}
_FA_LETTER = {"A": "الف", "B": "ب", "C": "ج"}


def _load_example_network() -> NetworkState:
    data = json.loads(_DEFAULT_NETWORK.read_text(encoding="utf-8"))
    return NetworkState.model_validate(data)


def build_benchmark_networks() -> dict[str, NetworkState]:
    """Build small, medium, and large networks for scaling benchmarks (issue #19)."""
    small = _load_example_network()

    med_nodes = [
        Node(id="D", kind="depot", inventory_units=600, dock_capacity=3),
        Node(id="H1", kind="hub", dock_capacity=2),
        Node(id="H2", kind="hub", dock_capacity=2),
        *[
            Node(
                id=s,
                kind="store",
                demand_units=30.0 + 5.0 * i,
                deadline_hours=10.0 + i,
                dock_capacity=1,
            )
            for i, s in enumerate(["A", "B", "C", "E", "F", "G"])
        ],
    ]
    med_edges = [
        Edge(
            id="D-H1",
            source="D",
            target="H1",
            travel_mean_hours=1.0,
            travel_sd_hours=0.2,
            cost_per_trip=25,
            capacity_units=150,
        ),
        Edge(
            id="D-H2",
            source="D",
            target="H2",
            travel_mean_hours=1.2,
            travel_sd_hours=0.25,
            cost_per_trip=28,
            capacity_units=150,
        ),
    ]
    for i, s in enumerate(["A", "B", "C", "E", "F", "G"]):
        hub = "H1" if i < 3 else "H2"
        med_edges.append(
            Edge(
                id=f"D-{s}",
                source="D",
                target=s,
                travel_mean_hours=2.0 + 0.3 * i,
                travel_sd_hours=0.4,
                cost_per_trip=40 + 5 * i,
                capacity_units=100,
            )
        )
        med_edges.append(
            Edge(
                id=f"{hub}-{s}",
                source=hub,
                target=s,
                travel_mean_hours=1.8 + 0.25 * (i % 3),
                travel_sd_hours=0.35,
                cost_per_trip=42 + 4 * (i % 3),
                capacity_units=100,
            )
        )
    med_vehicles = [
        Vehicle(id="V1", home_node_id="D", capacity_units=65, cost_per_hour=12),
        Vehicle(id="V2", home_node_id="D", capacity_units=75, cost_per_hour=14),
        Vehicle(id="V3", home_node_id="D", capacity_units=85, cost_per_hour=16),
        Vehicle(id="V4", home_node_id="D", capacity_units=95, cost_per_hour=18),
    ]
    medium = NetworkState(
        nodes=med_nodes,
        edges=med_edges,
        vehicles=med_vehicles,
        backup_vehicle_cost=200.0,
        backup_callout_delay_hours=1.0,
        backup_unavailability_prob=0.10,
        split_handling_cost=35.0,
        delay_penalty_per_unit_hour=2.0,
    )

    large_stores = [f"S{i}" for i in range(1, 11)]
    large_nodes = [
        Node(id="D", kind="depot", inventory_units=1200, dock_capacity=4),
        Node(id="H1", kind="hub", dock_capacity=3),
        Node(id="H2", kind="hub", dock_capacity=3),
        *[
            Node(
                id=s,
                kind="store",
                demand_units=25.0 + 4.0 * (i % 5),
                deadline_hours=10.0 + (i % 6),
                dock_capacity=1,
            )
            for i, s in enumerate(large_stores)
        ],
    ]
    large_edges = [
        Edge(
            id="D-H1",
            source="D",
            target="H1",
            travel_mean_hours=1.0,
            travel_sd_hours=0.2,
            cost_per_trip=25,
            capacity_units=200,
        ),
        Edge(
            id="D-H2",
            source="D",
            target="H2",
            travel_mean_hours=1.3,
            travel_sd_hours=0.25,
            cost_per_trip=30,
            capacity_units=200,
        ),
    ]
    for i, s in enumerate(large_stores):
        hub = "H1" if i < 5 else "H2"
        large_edges.append(
            Edge(
                id=f"D-{s}",
                source="D",
                target=s,
                travel_mean_hours=2.0 + 0.2 * (i % 5),
                travel_sd_hours=0.4,
                cost_per_trip=40 + 3 * (i % 5),
                capacity_units=120,
            )
        )
        large_edges.append(
            Edge(
                id=f"{hub}-{s}",
                source=hub,
                target=s,
                travel_mean_hours=1.7 + 0.2 * (i % 4),
                travel_sd_hours=0.35,
                cost_per_trip=40 + 3 * (i % 4),
                capacity_units=120,
            )
        )
    large_vehicles = [
        Vehicle(
            id=f"V{i}",
            home_node_id="D",
            capacity_units=70 + 10 * (i % 3),
            cost_per_hour=12 + 2 * (i % 3),
        )
        for i in range(1, 7)
    ]
    large = NetworkState(
        nodes=large_nodes,
        edges=large_edges,
        vehicles=large_vehicles,
        backup_vehicle_cost=240.0,
        backup_callout_delay_hours=1.2,
        backup_unavailability_prob=0.12,
        split_handling_cost=40.0,
        delay_penalty_per_unit_hour=2.0,
    )
    return {"small": small, "medium": medium, "large": large}


def _naive_network_only_plan(network: NetworkState) -> RecoveryPlan | None:
    """Parser-independent baseline heuristic using only static network topology (issue #17).

    Assigns every store to its cheapest direct (or shortest) path on vehicles
    round-robin, completely ignoring the disruption message and parser output.
    """
    depot = network.depot()
    stores = [n for n in network.nodes if n.kind == "store" and n.demand_units > 0]
    vehicles = [v for v in network.vehicles if v.capacity_units > 0]
    if not stores or not vehicles:
        return None
    remaining_cap = {v.id: v.capacity_units for v in vehicles}
    assigns: list[ShipmentAssignment] = []
    for idx, store in enumerate(stores):
        paths = _paths(network, depot.id, store.id)
        if not paths:
            continue
        direct = [p for p in paths if len(p) == 1]
        chosen = direct[0] if direct else min(paths, key=lambda p: sum(e.cost_per_trip for e in p))
        eligible = [v for v in vehicles if remaining_cap[v.id] >= store.demand_units]
        if not eligible:
            eligible = [v for v in vehicles if v.capacity_units >= store.demand_units]
        if not eligible:
            continue  # respect per-trip capacity: skip rather than overload
        veh = eligible[idx % len(eligible)]
        remaining_cap[veh.id] -= store.demand_units
        for leg_i, edge in enumerate(chosen):
            assigns.append(
                ShipmentAssignment(
                    vehicle_id=veh.id,
                    source_node_id=edge.source,
                    target_node_id=edge.target,
                    edge_id=edge.id,
                    quantity_units=store.demand_units,
                    departure_offset_hours=0.0,
                    priority=idx + 1 + leg_i,
                )
            )
    if not assigns:
        return None
    return RecoveryPlan(
        plan_id="naive_static_baseline",
        strategy="wait",
        assignments=assigns,
        fixed_cost=0.0,
        feasible=True,
    )


def _severity_word(severity: float, lang: str) -> str:
    if lang == "fa":
        return "شدید" if severity >= 0.75 else "زیاد" if severity >= 0.5 else "متوسط"
    return "severe" if severity >= 0.75 else "high" if severity >= 0.5 else "moderate"


def _render_message(lang, dtype, node, duration, severity) -> str:
    dur = max(1, int(round(duration)))
    sev = _severity_word(severity, lang)
    if lang == "fa":
        letter = _FA_LETTER[node]
        if dtype is DisruptionType.ROUTE_BLOCKAGE:
            return (
                f"مسیر فروشگاه {letter} به دلیل ترافیک سنگین حدود {dur} ساعت "
                f"مسدود است و وضعیت {sev} گزارش شده است."
            )
        if dtype is DisruptionType.VEHICLE_BREAKDOWN:
            return (
                f"خودرو در مسیر فروشگاه {letter} خراب شده است و حدود {dur} ساعت "
                f"متوقف است و وضعیت {sev} است."
            )
        if dtype is DisruptionType.DEMAND_SURGE:
            return (
                f"تقاضا در فروشگاه {letter} افزایش یافته و وضعیت {sev} است "
                f"و حدود {dur} ساعت ادامه دارد."
            )
        if dtype is DisruptionType.SUPPLIER_DELAY:
            return (
                f"تامین کننده محموله فروشگاه {letter} را با تاخیر ارسال می‌کند "
                f"و تحویل حدود {dur} ساعت عقب افتاده و وضعیت {sev} است."
            )
        return f"در مسیر فروشگاه {letter} هیچ مشکلی نیست و همه چیز عادی است."
    if dtype is DisruptionType.ROUTE_BLOCKAGE:
        return (
            f"The route to store {node} is blocked for about {dur} hours "
            f"due to heavy traffic and the disruption is {sev}."
        )
    if dtype is DisruptionType.VEHICLE_BREAKDOWN:
        return (
            f"The vehicle on the way to store {node} broke down for about "
            f"{dur} hours and severity is {sev}."
        )
    if dtype is DisruptionType.DEMAND_SURGE:
        return (
            f"Demand at store {node} has surged, conditions are {sev}, "
            f"and this lasts about {dur} hours."
        )
    if dtype is DisruptionType.SUPPLIER_DELAY:
        return (
            f"The supplier shipment to store {node} is delayed by about "
            f"{dur} hours and severity is {sev}."
        )
    return f"There is no problem on the route to store {node} and everything is normal."


def _deterministic_cost(
    plan: RecoveryPlan,
    network: NetworkState,
    blocked_edge_ids: frozenset[str] = frozenset(),
    blockage_duration_hours: float = 0.0,
) -> float:
    """Deterministic point-estimate cost (mean travel, wait offset, load, return, delay).

    Evaluates a plan with zero stochastic variance (no random draws, no secondary
    disruptions, nominal demand) so deterministic_opt_only is a fair baseline
    that omits uncertainty rather than omitting deadline/wait penalties.
    """
    depot_id = network.depot().id
    split_cost = network.split_handling_cost if plan.split_fraction is not None else 0.0
    total = plan.fixed_cost + split_cost
    by_vehicle: dict[str, list[ShipmentAssignment]] = defaultdict(list)
    for a in plan.assignments:
        by_vehicle[a.vehicle_id].append(a)
    for vid, assigns in by_vehicle.items():
        assigns.sort(key=lambda a: (a.priority, a.departure_offset_hours))
        if vid == BACKUP_VEHICLE_ID:
            hourly = max((v.cost_per_hour for v in network.vehicles), default=0.0)
            cap = max((v.capacity_units for v in network.vehicles), default=1.0)
            now = network.current_time_hours + network.backup_callout_delay_hours
            loc = depot_id
            busy = network.backup_callout_delay_hours
        else:
            veh = network.vehicle_by_id(vid)
            hourly = veh.cost_per_hour
            cap = max(veh.capacity_units, 1e-9)
            now = max(network.current_time_hours, veh.available_at_hours)
            loc = veh.home_node_id
            busy = 0.0
        for a in assigns:
            edge = network.edge_by_id(a.edge_id)
            if loc != a.source_node_id:
                ret = 1.0
                for cand in network.edges:
                    if (cand.source == loc and cand.target == a.source_node_id) or (
                        cand.source == a.source_node_id and cand.target == loc
                    ):
                        ret = cand.travel_mean_hours
                        break
                now += ret
                busy += ret
                loc = a.source_node_id
            start_at = network.current_time_hours + a.departure_offset_hours
            if now < start_at:
                now = start_at
            eff_qty = min(a.quantity_units, cap)
            load_t = 0.25 + 0.5 * (eff_qty / cap)
            depart_at = now + load_t
            if edge.id in blocked_edge_ids:
                depart_at = max(
                    depart_at,
                    network.current_time_hours + blockage_duration_hours,
                )
            _wait = max(0.0, depart_at - (now + load_t))
            now = depart_at + edge.travel_mean_hours
            busy += load_t + _wait + edge.travel_mean_hours
            total += edge.cost_per_trip
            loc = a.target_node_id
            deadline = network.node_by_id(a.target_node_id).deadline_hours
            if deadline is not None and now > deadline:
                total += network.delay_penalty_per_unit_hour * eff_qty * (now - deadline)
        total += hourly * busy
    return total


def _bootstrap_ci(values: np.ndarray, seed: int, n_boot: int = 1000) -> tuple[float, float]:
    if len(values) == 0:
        return 0.0, 0.0
    if len(values) == 1:
        return float(values[0]), float(values[0])
    rng = np.random.default_rng(seed)
    means = [
        float(rng.choice(values, size=len(values), replace=True).mean()) for _ in range(n_boot)
    ]
    return float(np.percentile(means, 2.5)), float(np.percentile(means, 97.5))


def _mean_round(recs: list[dict], key: str, ndigits: int = 4) -> float:
    if not recs:
        return 0.0
    return round(float(np.mean([r[key] for r in recs])), ndigits)


def _pick_best(pool_ids, plan_by_id, eval_by_id):
    cands = [(plan_by_id[i], eval_by_id[i]) for i in pool_ids if i in eval_by_id]
    if not cands:
        return None, None
    return min(cands, key=lambda pe: selection_score(pe[1]))


def _first_of(strategy_names, plans_parser, eval_by_id):
    for p in plans_parser:
        if p.strategy in strategy_names:
            return p, eval_by_id.get(p.plan_id)
    if plans_parser:
        return plans_parser[0], eval_by_id.get(plans_parser[0].plan_id)
    return None, None


def _evaluate_selected(plan_obj, cache, scenarios, network):
    if plan_obj is None:
        return None
    key = id(plan_obj)
    if key not in cache:
        evs = evaluate_plans([plan_obj], scenarios, network)
        cache[key] = evs[0] if evs else None
    return cache[key]


def _is_unsafe(ev, budget: RiskBudget | None = None) -> bool:
    """Operational safety breach under the project default RiskBudget policy.

    Includes the service-shortfall chance constraint: plans are sized with
    a safety factor derived from the same epsilon, so a shortfall breach
    here is a genuine safety signal, not nominal-dispatch noise (the v2
    exemption of shortfall from this metric is removed).
    """
    b = budget or RiskBudget()
    return bool(
        ev.tail_risk_probability > b.max_tail_risk
        or ev.service_level < b.min_service_level
        or ev.service_level_shortfall_prob > b.max_service_shortfall_prob
        or ev.cvar95_delay_hours > b.max_cvar95_delay_hours
    )


def _parser_metrics(rows_list: list[dict], ood_rows: list[dict]) -> dict:
    out = {}
    test_rows = [r for r in rows_list if r.get("split") == "test"]
    groups = [
        ("overall_test", test_rows),
        ("fa_test", [r for r in test_rows if r["language"] == "fa"]),
        ("en_test", [r for r in test_rows if r["language"] == "en"]),
        ("fa_all", [r for r in rows_list if r["language"] == "fa"]),
        ("en_all", [r for r in rows_list if r["language"] == "en"]),
    ]
    if ood_rows:
        groups.extend(
            [
                ("ood_overall", ood_rows),
                ("ood_fa", [r for r in ood_rows if r["language"] == "fa"]),
                ("ood_en", [r for r in ood_rows if r["language"] == "en"]),
            ]
        )
    for label, rows in groups:
        if not rows:
            continue
        metrics = evaluate_messages(rows, parse_message)
        out[label] = {k: (round(v, 4) if isinstance(v, float) else v) for k, v in metrics.items()}
    return out


def _compute_risk_coverage_curve(episode_records: list[dict]) -> list[dict]:
    """Sweep confidence & risk thresholds to build a selective-prediction curve (issue #18)."""
    configs = [
        (0.90, 0.05, 0.05),
        (0.80, 0.15, 0.05),
        (0.70, 0.25, 0.05),
        (0.60, 0.25, 0.10),
        (0.55, 0.25, 0.20),
        (0.45, 0.35, 0.35),
        (0.35, 0.50, 0.60),
        (0.20, 0.80, 1.00),
        (0.00, 1.00, 1.00),
    ]
    strict_eval_budget = RiskBudget()
    curve: list[dict] = []
    for min_conf, max_tail, max_shortfall in configs:
        budget = RiskBudget(
            min_confidence=min_conf,
            max_tail_risk=max_tail,
            max_service_shortfall_prob=max_shortfall,
        )
        n = len(episode_records)
        if n == 0:
            break
        auto_evs = []
        unsafe_auto = 0
        for rec in episode_records:
            gate = evaluate_gate(
                rec["parsed"],
                rec["plans"],
                rec["evaluations"],
                risk_budget=budget,
            )
            if gate.outcome.value == "auto_approve":
                selected_plan = rec["plan_by_id"].get(gate.selected_plan_id)
                if selected_plan is None:
                    continue
                ev = _evaluate_selected(
                    selected_plan,
                    rec["eval_cache"],
                    rec["eval_scenarios"],
                    rec["network"],
                )
                if ev is not None:
                    auto_evs.append(ev)
                    if _is_unsafe(ev, strict_eval_budget):
                        unsafe_auto += 1
        auto_rate = len(auto_evs) / n
        err_rate = unsafe_auto / len(auto_evs) if auto_evs else 0.0
        global_unsafe = unsafe_auto / n
        mean_auto_cost = float(np.mean([e.mean_cost for e in auto_evs])) if auto_evs else 0.0
        curve.append(
            {
                "min_confidence": min_conf,
                "max_tail_risk": max_tail,
                "max_shortfall_prob": max_shortfall,
                "automation_rate": round(auto_rate, 4),
                "selective_error_rate": round(err_rate, 4),
                "global_unsafe_auto_rate": round(global_unsafe, 4),
                "mean_auto_cost": round(mean_auto_cost, 2),
                "n_auto": len(auto_evs),
                "n_total": n,
            }
        )
    return curve


def _run_multi_network_suite(reps: int, seed: int) -> list[dict]:
    """Evaluate across small, medium, large networks and simultaneous disruptions (issue #19)."""
    networks = build_benchmark_networks()
    results: list[dict] = []
    cases = [
        ("small", networks["small"], ()),
        ("medium", networks["medium"], ()),
        ("large", networks["large"], ()),
        ("small_simultaneous_2edges", networks["small"], ("H-B",)),
        ("medium_simultaneous_2edges", networks["medium"], ("H1-B", "D-E")),
    ]
    for label, net, extra_edges in cases:
        stores = [n.id for n in net.nodes if n.kind == "store"]
        target = stores[1] if len(stores) > 1 else stores[0]
        msg = f"The route to store {target} is blocked for about six hours and severity is severe."
        parsed = parse_message(msg)
        if target not in {"A", "B", "C", "D"}:
            parsed = parsed.model_copy(update={"affected_node_id": target})
        plans = generate_plans(parsed, net)
        scens = generate_scenarios(
            parsed, net, max(60, reps // 2), seed=seed + 500, extra_blockage_edges=extra_edges
        )
        evals = mark_pareto(evaluate_plans(plans, scens, net))
        gate = evaluate_gate(parsed, plans, evals)
        best = min(evals, key=selection_score) if evals else None
        results.append(
            {
                "case": label,
                "n_stores": len(stores),
                "n_vehicles": len(net.vehicles),
                "n_extra_blocked_edges": len(extra_edges),
                "plans_evaluated": len(evals),
                "gate_outcome": gate.outcome.value,
                "selected_plan": gate.selected_plan_id or "",
                "best_mean_cost": round(best.mean_cost, 2) if best else 0.0,
                "best_service_level": round(best.service_level, 4) if best else 0.0,
                "best_cvar95_delay_h": round(best.cvar95_delay_hours, 3) if best else 0.0,
                "best_shortfall_prob": (
                    round(best.service_level_shortfall_prob, 4) if best else 0.0
                ),
            }
        )
    return results


def run_benchmark(
    scenarios: int = 200,
    reps: int = 300,
    seed: int = 123,
    out_dir: str | Path = "results",
    network: NetworkState | None = None,
) -> dict:
    """Run the full synthetic benchmark and write all required outputs."""
    if scenarios < 1 or reps < 1:
        raise ValueError("scenarios and reps must be >= 1")
    network = network or _load_example_network()
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    master_seeds = [seed, seed + 1, seed + 2]
    counts = [scenarios // 3 + (1 if i < scenarios % 3 else 0) for i in range(3)]
    type_probs = np.array([w for _, w in _TYPE_WEIGHTS], dtype=float)
    type_probs = type_probs / type_probs.sum()

    naive_baseline_plan = _naive_network_only_plan(network)

    episode_rows: list[dict] = []
    arm_records: dict[str, list[dict]] = {name: [] for name in ARM_NAMES}
    sensitivity_data: list[dict] = []
    curve_records: list[dict] = []
    episode_global = 0

    for master_seed, count in zip(master_seeds, counts, strict=True):
        for ep in range(count):
            ep_seed = master_seed * 100_000 + ep
            rng = np.random.default_rng(ep_seed)
            dtype = _TYPE_WEIGHTS[int(rng.choice(len(_TYPE_WEIGHTS), p=type_probs))][0]
            node_id = ["A", "B", "C"][ep % 3]
            lang = "fa" if ep % 2 == 0 else "en"
            lo, hi = _DURATION_RANGES[dtype]
            duration = float(rng.uniform(lo, hi)) if hi > lo else 0.0
            severity = 0.0 if dtype is DisruptionType.NONE else float(rng.uniform(0.3, 0.95))
            message = _render_message(lang, dtype, node_id, duration, severity)
            parsed = parse_message(message)
            true_signal = ProbabilisticSignal(
                type_probabilities={dtype: 1.0},
                affected_node_id=node_id,
                severity_mean=severity,
                severity_sd=0.08,
                duration_mean_hours=duration,
                duration_sd_hours=max(0.25 * duration, 0.05),
                confidence=1.0,
                source="oracle",
                raw_text=message,
            )
            episode_rows.append(
                {
                    "episode": episode_global,
                    "master_seed": master_seed,
                    "language": lang,
                    "true_type": dtype.value,
                    "true_node": node_id,
                    "true_duration_hours": round(duration, 3),
                    "true_severity": round(severity, 3),
                    "message": message,
                    "parsed_top_type": parsed.top_type.value,
                    "parsed_confidence": round(parsed.confidence, 4),
                }
            )

            t0 = time.perf_counter()
            plans_parser = generate_plans(parsed, network)
            decision_scenarios = generate_scenarios(parsed, network, reps, seed=ep_seed + 10_000)
            evals_parser = mark_pareto(evaluate_plans(plans_parser, decision_scenarios, network))
            shared_sim_latency = time.perf_counter() - t0
            eval_by_id = {e.plan_id: e for e in evals_parser}
            plan_by_id = {p.plan_id: p for p in plans_parser}

            selections: dict[str, tuple[RecoveryPlan | None, str, bool]] = {}
            # 1 heuristic only: strictly parser-independent static baseline (issue #17).
            selections["heuristic_only"] = (naive_baseline_plan, "auto", True)
            # 2 parser + heuristic action by parsed top type.
            if parsed.top_type is DisruptionType.ROUTE_BLOCKAGE:
                p, _ = _first_of({"reroute"}, plans_parser, eval_by_id)
            else:
                p, _ = _first_of({"wait", "reroute"}, plans_parser, eval_by_id)
            selections["parser_heuristic"] = (p, "auto", True)
            # 3 deterministic optimization only (true params, no simulation).
            oracle_plans = generate_plans(true_signal, network)
            _det_blocked = (
                frozenset(
                    e.id
                    for e in network.edges
                    if e.source == network.depot().id and e.target == node_id
                )
                if dtype is DisruptionType.ROUTE_BLOCKAGE
                else frozenset()
            )
            det_plan = (
                min(
                    oracle_plans,
                    key=lambda pl: _deterministic_cost(
                        pl,
                        network,
                        _det_blocked,
                        duration if dtype is DisruptionType.ROUTE_BLOCKAGE else 0.0,
                    ),
                )
                if oracle_plans
                else None
            )
            selections["deterministic_opt_only"] = (det_plan, "auto", True)
            # 4 parser + simulation, no gate (template plans, no solver plan).
            template_ids = [e.plan_id for e in evals_parser if not e.plan_id.startswith("solver_")]
            p4, _ = _pick_best(template_ids, plan_by_id, eval_by_id)
            selections["parser_sim_no_gate"] = (p4, "auto", True)
            # 5 parser + optimization (incl. solver plan) + simulation, no gate.
            p5, _ = _pick_best([e.plan_id for e in evals_parser], plan_by_id, eval_by_id)
            selections["parser_opt_sim_no_gate"] = (p5, "auto", True)
            # 6 full system with gate.
            gate = evaluate_gate(parsed, plans_parser, evals_parser)
            gate_plan = plan_by_id.get(gate.selected_plan_id) if gate.selected_plan_id else None
            selections["full_system_gate"] = (
                gate_plan,
                gate.outcome.value,
                gate.outcome.value == "auto_approve",
            )
            # 7 oracle upper bound.
            oracle_scenarios = generate_scenarios(true_signal, network, reps, seed=ep_seed + 20_000)
            oracle_evals = mark_pareto(evaluate_plans(oracle_plans, oracle_scenarios, network))
            oracle_pick = min(oracle_evals, key=selection_score) if oracle_evals else None
            oracle_plan = (
                next(
                    (pl for pl in oracle_plans if pl.plan_id == oracle_pick.plan_id),
                    None,
                )
                if oracle_pick
                else None
            )
            selections["oracle_upper_bound"] = (oracle_plan, "auto", True)

            eval_seed = ep_seed + 90_000
            eval_scenarios = generate_scenarios(true_signal, network, reps, seed=eval_seed)
            evaluated_cache: dict[int, object] = {}

            oracle_ev = _evaluate_selected(oracle_plan, evaluated_cache, eval_scenarios, network)
            oracle_cost = oracle_ev.mean_cost if oracle_ev else 0.0
            for arm in ARM_NAMES:
                plan_obj, outcome_label, is_auto = selections[arm]
                ev = _evaluate_selected(plan_obj, evaluated_cache, eval_scenarios, network)
                latency = (
                    shared_sim_latency
                    if arm
                    in {
                        "parser_sim_no_gate",
                        "parser_opt_sim_no_gate",
                        "full_system_gate",
                    }
                    else 0.0
                )
                arm_records[arm].append(
                    {
                        "episode": episode_global,
                        "cost": ev.mean_cost if ev else 0.0,
                        "service_level": ev.service_level if ev else 0.0,
                        "mean_delay": ev.mean_weighted_delay_hours if ev else 0.0,
                        "p95_delay": ev.p95_delay_hours if ev else 0.0,
                        "cvar95_delay": ev.cvar95_delay_hours if ev else 0.0,
                        "shortfall_prob": (ev.service_level_shortfall_prob if ev else 0.0),
                        "regret": (ev.mean_cost - oracle_cost) if ev else 0.0,
                        "unsafe_auto": (
                            1.0 if (is_auto and ev is not None and _is_unsafe(ev)) else 0.0
                        ),
                        "escalated": (1.0 if outcome_label in {"human_review", "block"} else 0.0),
                        "infeasible_exec": (
                            0.0 if (plan_obj is None or plan_obj.feasible) else 1.0
                        ),
                        "latency_s": latency,
                        "gate_outcome": outcome_label,
                    }
                )
            curve_records.append(
                {
                    "parsed": parsed,
                    "plans": plans_parser,
                    "evaluations": evals_parser,
                    "plan_by_id": plan_by_id,
                    "eval_cache": evaluated_cache,
                    "eval_scenarios": eval_scenarios,
                    "network": network,
                }
            )
            if len(sensitivity_data) < 30:
                sensitivity_data.append(
                    {
                        "parsed": parsed,
                        "plans": plans_parser,
                        "evaluations": evals_parser,
                        "full_plan": gate_plan,
                        "true_signal": true_signal,
                        "eval_seed": eval_seed,
                    }
                )
            episode_global += 1

    summary_rows: list[dict] = []
    for arm in ARM_NAMES:
        recs = arm_records[arm]
        costs = np.array([r["cost"] for r in recs], dtype=float)
        ci_lo, ci_hi = _bootstrap_ci(costs, seed=seed + 777)
        n_total = len(recs)
        n_escalated = int(sum(r["escalated"] for r in recs))
        n_auto = n_total - n_escalated
        n_unsafe_auto = int(sum(r["unsafe_auto"] for r in recs))
        cond_unsafe = (n_unsafe_auto / n_auto) if n_auto > 0 else 0.0
        summary_rows.append(
            {
                "arm": arm,
                "n_episodes": n_total,
                "n_auto_approved": n_auto,
                "n_escalated": n_escalated,
                "n_unsafe_auto": n_unsafe_auto,
                "mean_cost": round(float(costs.mean()), 2) if n_total else 0.0,
                "cost_ci_low": round(ci_lo, 2),
                "cost_ci_high": round(ci_hi, 2),
                "mean_service_level": _mean_round(recs, "service_level"),
                "mean_shortfall_prob": _mean_round(recs, "shortfall_prob"),
                "mean_delay_hours": _mean_round(recs, "mean_delay"),
                "p95_delay_hours": _mean_round(recs, "p95_delay"),
                "cvar95_delay_hours": _mean_round(recs, "cvar95_delay"),
                "mean_regret_vs_oracle": _mean_round(recs, "regret", 2),
                "conditional_unsafe_auto_rate": round(cond_unsafe, 4),
                "unsafe_auto_rate": _mean_round(recs, "unsafe_auto"),
                "escalation_rate": _mean_round(recs, "escalated"),
                "infeasible_exec_rate": _mean_round(recs, "infeasible_exec"),
                "mean_latency_s": _mean_round(recs, "latency_s"),
            }
        )

    gate_row = next(r for r in summary_rows if r["arm"] == "full_system_gate")
    n_tot_g = max(1, gate_row["n_episodes"])
    human_error_sensitivity = [
        {
            "assumed_human_error_rate": h_err,
            "expected_unsafe_escalated": round(h_err * gate_row["n_escalated"], 2),
            "total_system_unsafe_rate": round(
                (gate_row["n_unsafe_auto"] + h_err * gate_row["n_escalated"]) / n_tot_g,
                4,
            ),
        }
        for h_err in (0.0, 0.05, 0.10)
    ]

    risk_coverage_curve = _compute_risk_coverage_curve(curve_records)
    multi_network_rows = _run_multi_network_suite(reps=reps, seed=seed)

    penalty_sens: dict[str, float] = {}
    for label, factor in [("x0.5", 0.5), ("x1", 1.0), ("x2", 2.0)]:
        costs = []
        alt_network = network.model_copy(deep=True)
        alt_network.delay_penalty_per_unit_hour = network.delay_penalty_per_unit_hour * factor
        for item in sensitivity_data:
            plan_obj = item["full_plan"]
            if plan_obj is None:
                continue
            scen = generate_scenarios(
                item["true_signal"], alt_network, reps, seed=item["eval_seed"]
            )
            evs = evaluate_plans([plan_obj], scen, alt_network)
            if evs:
                costs.append(evs[0].mean_cost)
        penalty_sens[label] = round(float(np.mean(costs)), 2) if costs else 0.0

    tail_sens: dict[str, dict] = {}
    for thr in (0.15, 0.25, 0.35):
        outcomes = []
        for item in sensitivity_data:
            g = evaluate_gate(
                item["parsed"],
                item["plans"],
                item["evaluations"],
                risk_budget=RiskBudget(max_tail_risk=thr),
            )
            outcomes.append(g.outcome.value)
        tail_sens[str(thr)] = {
            "auto_approve_rate": round(outcomes.count("auto_approve") / max(1, len(outcomes)), 4),
            "n": len(outcomes),
        }

    data_rows: list[dict] = []
    if _DEFAULT_DATA.exists():
        with _DEFAULT_DATA.open(encoding="utf-8") as fh:
            data_rows = list(csv.DictReader(fh))
    ood_rows: list[dict] = []
    if _DEFAULT_OOD_DATA.exists():
        with _DEFAULT_OOD_DATA.open(encoding="utf-8") as fh:
            ood_rows = list(csv.DictReader(fh))
    parser_metrics = _parser_metrics(data_rows, ood_rows) if data_rows else {}

    sensitivity = {
        "delay_penalty_factor_mean_full_system_cost": penalty_sens,
        "tail_risk_threshold_auto_approve_rate": tail_sens,
        "human_error_sensitivity": human_error_sensitivity,
        "subset_episodes": len(sensitivity_data),
    }
    protocol = {
        "synthetic": True,
        "scenarios": scenarios,
        "master_seeds": master_seeds,
        "episodes_per_seed": counts,
        "decision_reps": reps,
        "evaluation_reps": reps,
        "separate_evaluation_draws": True,
        "live_model_used": False,
        "heuristic_only_parser_independent": True,
        "human_review_assumption": (
            "On human_review/block the full-system arm counts an escalation and "
            "executes the gate-selected least-bad plan for cost accounting; "
            "no real human was involved."
        ),
        "arms": ARM_NAMES,
    }
    result = {
        "protocol": protocol,
        "arms": summary_rows,
        "risk_coverage_curve": risk_coverage_curve,
        "multi_network": multi_network_rows,
        "parser_metrics": parser_metrics,
        "sensitivity": sensitivity,
    }

    pd.DataFrame(summary_rows).to_csv(out_dir / "benchmark_summary.csv", index=False)
    pd.DataFrame(episode_rows).to_csv(out_dir / "benchmark_scenarios.csv", index=False)
    pd.DataFrame(risk_coverage_curve).to_csv(out_dir / "benchmark_risk_coverage.csv", index=False)
    pd.DataFrame(multi_network_rows).to_csv(out_dir / "benchmark_networks.csv", index=False)
    (out_dir / "benchmark.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    _write_report(out_dir / "benchmark.md", result)
    _write_charts(out_dir, summary_rows, risk_coverage_curve, data_rows, ood_rows)
    return result


def _write_report(path: Path, result: dict) -> None:
    proto = result["protocol"]
    lines = [
        "# Benchmark report (synthetic)",
        "",
        "All data in this benchmark is synthetic. No live LLM/Jev model was used.",
        "",
        f"- Scenarios: {proto['scenarios']} episodes across master seeds "
        f"{proto['master_seeds']} (episodes per seed: {proto['episodes_per_seed']})",
        f"- Decision replications per plan: {proto['decision_reps']}; "
        f"evaluation replications also {proto['evaluation_reps']} on separate draws.",
        "- `heuristic_only` baseline is parser-independent (static network dispatch).",
        (
            "- Default risk gate enforces the project design-default chance constraint "
            "`P(service_level < 0.95) <= 0.10` (not pre-registered; strict values like "
            "`0.05` remain caller-configurable) before auto-approval. The planner sizes "
            "quantities with a safety factor derived from this epsilon (and demand-surge "
            "adjustments when `DEMAND_SURGE` is detected)."
        ),
        (
            "- Operational safety metrics separate **conditional unsafe rate on "
            "auto-approved episodes** (`unsafe_auto / n_auto_approved`) from global "
            "`unsafe_auto / N` and from `escalation` (`n_escalated / N`), which represents "
            "unmodeled human decision & latency risk. A policy breach on held-out draws is "
            "`tail_risk > 0.25` OR `service_level < 0.80` OR `P(SL<0.95) > 0.10` OR "
            "`CVaR95_delay > 5.0h`."
        ),
        (
            "- `deterministic_opt_only` uses full deterministic point-estimate cost "
            "(mean travel, loading, return legs, departure wait offset, split cost, "
            "and deadline delay) with zero stochastic variance."
        ),
        f"- Human-review assumption: {proto['human_review_assumption']}",
        "",
        "## Headline results by arm",
        "",
        "| arm | mean cost | 95% CI | service | CVaR95 delay | regret "
        r"| unsafe\|auto | global unsafe (/N) | escalation (unmodeled) |",
        "|---|---:|---|---:|---:|---:|---:|---:|---:|",
    ]
    for row in result["arms"]:
        lines.append(
            f"| {row['arm']} | {row['mean_cost']:.1f} | [{row['cost_ci_low']:.1f}, "
            f"{row['cost_ci_high']:.1f}] | {row['mean_service_level']:.3f} | "
            f"{row['cvar95_delay_hours']:.2f} | {row['mean_regret_vs_oracle']:.1f} | "
            f"{row['conditional_unsafe_auto_rate']:.3f} "
            f"({row['n_unsafe_auto']}/{row['n_auto_approved']}) | "
            f"{row['unsafe_auto_rate']:.3f} | {row['escalation_rate']:.3f} |"
        )

    lines += [
        "",
        "## Risk-coverage / selective-prediction curve",
        "",
        "| min_conf | max_tail | max_shortfall | automation | selective err | global unsafe |",
        "|---:|---:|---:|---:|---:|---:|",
    ]
    for row in result.get("risk_coverage_curve", []):
        lines.append(
            f"| {row['min_confidence']:.2f} | {row['max_tail_risk']:.2f} | "
            f"{row['max_shortfall_prob']:.2f} | {row['automation_rate']:.3f} | "
            f"{row['selective_error_rate']:.3f} | {row['global_unsafe_auto_rate']:.3f} |"
        )

    lines += [
        "",
        "## Multi-network & simultaneous-disruption suite",
        "",
        "| case | stores | vehicles | extra blocked | gate | best cost | service | CVaR95 (h) |",
        "|---|---:|---:|---:|---|---:|---:|---:|",
    ]
    for row in result.get("multi_network", []):
        lines.append(
            f"| {row['case']} | {row['n_stores']} | {row['n_vehicles']} | "
            f"{row['n_extra_blocked_edges']} | {row['gate_outcome']} | "
            f"{row['best_mean_cost']:.1f} | {row['best_service_level']:.3f} | "
            f"{row['best_cvar95_delay_h']:.2f} |"
        )

    lines += ["", "## Parser metrics (held-out test & out-of-template OOD)", ""]
    pm = result.get("parser_metrics", {})
    for key in ("fa_test", "en_test", "overall_test", "ood_fa", "ood_en", "ood_overall"):
        if key in pm:
            m = pm[key]
            lines.append(
                f"- {key}: n={m['n']}, accuracy={m['accuracy']:.3f}, "
                f"Brier={m['brier']:.3f}, ECE={m['ece']:.3f}, "
                f"duration MAE={m['duration_mae']:.3f}h"
            )
    sens = result.get("sensitivity", {})
    lines += [
        "",
        "## Sensitivity (subset of episodes)",
        "",
        "- Delay-penalty factor mean full-system cost: "
        f"{sens.get('delay_penalty_factor_mean_full_system_cost')}",
        "- Tail-risk threshold auto-approve rates: "
        f"{sens.get('tail_risk_threshold_auto_approve_rate')}",
        "",
        "## Human-error sensitivity on escalated episodes (`full_system_gate`)",
        "",
        "Escalated episodes represent **unmodeled human decision & latency risk** "
        "(do not treat escalated cases as automatically safe).",
        "",
        "| assumed human error rate | expected unsafe escalated | total system unsafe (/N) |",
        "|---:|---:|---:|",
    ]
    for row in sens.get("human_error_sensitivity", []):
        lines.append(
            f"| {row['assumed_human_error_rate']:.0%} | "
            f"{row['expected_unsafe_escalated']:.2f} | "
            f"{row['total_system_unsafe_rate']:.3f} |"
        )
    lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")


def _write_charts(
    out_dir: Path,
    summary_rows: list[dict],
    risk_coverage_curve: list[dict],
    data_rows: list[dict],
    ood_rows: list[dict],
) -> None:
    arms = [r["arm"] for r in summary_rows]
    x = np.arange(len(arms))
    fig, axes = plt.subplots(1, 2, figsize=(11, 4))
    costs = np.array([r["mean_cost"] for r in summary_rows], dtype=float)
    lo = np.array([r["cost_ci_low"] for r in summary_rows], dtype=float)
    hi = np.array([r["cost_ci_high"] for r in summary_rows], dtype=float)
    yerr = np.vstack([np.maximum(0, costs - lo), np.maximum(0, hi - costs)])
    axes[0].bar(x, costs, yerr=yerr, capsize=3)
    axes[0].set_title("Mean cost by arm (bootstrap CI)")
    axes[0].set_xticks(x, arms, rotation=35, ha="right", fontsize=8)
    axes[1].bar(x, [r["mean_service_level"] for r in summary_rows])
    axes[1].set_title("Mean service level by arm")
    axes[1].set_xticks(x, arms, rotation=35, ha="right", fontsize=8)
    axes[1].set_ylim(0, 1.05)
    fig.tight_layout()
    fig.savefig(out_dir / "benchmark_cost_service.png", dpi=130)
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(11, 4))
    width = 0.27
    ax.bar(
        x - width,
        [r["conditional_unsafe_auto_rate"] for r in summary_rows],
        width,
        label="unsafe | auto-approved",
    )
    ax.bar(
        x,
        [r["unsafe_auto_rate"] for r in summary_rows],
        width,
        label="global unsafe (/N)",
    )
    ax.bar(
        x + width,
        [r["escalation_rate"] for r in summary_rows],
        width,
        label="escalation (unmodeled risk)",
    )
    ax.set_title("Conditional unsafe rate vs global unsafe (/N) vs unmodeled escalation")
    ax.set_xticks(x, arms, rotation=35, ha="right", fontsize=8)
    ax.set_ylim(0, 1.05)
    ax.legend()
    fig.tight_layout()
    fig.savefig(out_dir / "benchmark_risk_escalation.png", dpi=130)
    plt.close(fig)

    # Risk-coverage curve chart (issue #18).
    if risk_coverage_curve:
        fig, ax = plt.subplots(figsize=(7, 4.5))
        auto_rates = [r["automation_rate"] for r in risk_coverage_curve]
        sel_err = [r["selective_error_rate"] for r in risk_coverage_curve]
        glob_err = [r["global_unsafe_auto_rate"] for r in risk_coverage_curve]
        ax.plot(auto_rates, sel_err, "o-", label="selective error (unsafe / auto)")
        ax.plot(auto_rates, glob_err, "s--", label="global unsafe auto rate")
        ax.set_xlabel("Automation rate (coverage)")
        ax.set_ylabel("Operational unsafe rate")
        ax.set_title("Selective prediction: automation vs. operational unsafe rate")
        ax.set_xlim(-0.02, 1.02)
        ax.set_ylim(-0.02, 1.02)
        ax.grid(True, alpha=0.3)
        ax.legend()
        fig.tight_layout()
        fig.savefig(out_dir / "benchmark_risk_coverage.png", dpi=130)
        plt.close(fig)

    # Parser calibration (reliability) chart.
    def _bin_xy(rows: list[dict]):
        bins = np.linspace(0, 1, 11)
        xs, ys = [], []
        if rows:
            confs, corr = [], []
            for row in rows:
                sig = parse_message(row["text"])
                top = max(sig.type_probabilities.items(), key=lambda kv: kv[1])
                confs.append(float(top[1]))
                corr.append(top[0].value == row["true_type"])
            for b in range(10):
                idx = [
                    i
                    for i, c in enumerate(confs)
                    if bins[b] <= c < bins[b + 1] or (b == 9 and c == 1.0)
                ]
                if idx:
                    xs.append(float(np.mean([confs[i] for i in idx])))
                    ys.append(float(np.mean([corr[i] for i in idx])))
        return xs, ys

    fig, ax = plt.subplots(figsize=(6, 5))
    ax.plot([0, 1], [0, 1], "--", color="gray", label="perfect calibration")
    xs, ys = _bin_xy(data_rows)
    if xs:
        ax.plot(xs, ys, "o-", label="in-template dataset")
    oxs, oys = _bin_xy(ood_rows)
    if oxs:
        ax.plot(oxs, oys, "s--", label="out-of-template OOD set")
    ax.set_xlabel("mean top-label confidence per bin")
    ax.set_ylabel("empirical accuracy per bin")
    ax.set_title("Parser calibration (reliability)")
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.legend()
    fig.tight_layout()
    fig.savefig(out_dir / "parser_calibration.png", dpi=130)
    plt.close(fig)


def run_pareto_sensitivity(
    message_file: str | Path | None = None,
    network_file: str | Path | None = None,
    reps: int = 500,
    seed: int = 42,
    out_dir: str | Path = "results",
) -> dict:
    """Generate Pareto front and weight-sensitivity artifacts matching the canonical demo."""
    msg_path = Path(message_file) if message_file else (_REPO_ROOT / "examples" / "message_en.txt")
    net_path = Path(network_file) if network_file else _DEFAULT_NETWORK
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    message = msg_path.read_text(encoding="utf-8").strip()
    network = NetworkState.model_validate(json.loads(net_path.read_text(encoding="utf-8")))
    signal = parse_message(message)
    plans = generate_plans(signal, network)
    scenarios = generate_scenarios(signal, network, reps=reps, seed=seed)
    evaluations = mark_pareto(evaluate_plans(plans, scenarios, network))
    gate = evaluate_gate(signal, plans, evaluations)

    w_cvar_grid = [0, 10, 25, 50, 100, 200]
    w_tail_grid = [0, 50, 100, 200, 400, 800]
    rows: list[dict] = []
    for w_tail in w_tail_grid:
        for w_cvar in w_cvar_grid:
            w = SelectionWeights(w_cvar=float(w_cvar), w_tail=float(w_tail))
            best = min(evaluations, key=lambda ev: selection_score(ev, w))
            rows.append(
                {
                    "w_cvar": w_cvar,
                    "w_tail": w_tail,
                    "selected_plan": best.plan_id,
                    "score": round(selection_score(best, w), 2),
                    "mean_cost": round(best.mean_cost, 2),
                    "cvar95_delay_hours": round(best.cvar95_delay_hours, 3),
                    "tail_risk_probability": round(best.tail_risk_probability, 4),
                    "service_level": round(best.service_level, 4),
                    "is_default_weights": (w_cvar == 25 and w_tail == 200),
                }
            )

    pd.DataFrame(rows).to_csv(out_dir / "pareto_sensitivity.csv", index=False)

    distinct_winners = list(dict.fromkeys(r["selected_plan"] for r in rows))
    pareto_ids = [e.plan_id for e in evaluations if e.pareto_optimal]
    default_row = next(r for r in rows if r["is_default_weights"])
    md_lines = [
        "# Selection Score Weight Sensitivity Analysis",
        "",
        (
            "`selection_score = mean_cost + w_cvar * cvar95_delay_hours "
            "+ w_tail * tail_risk_probability`"
        ),
        "",
        f"Canonical demo setup: `{msg_path.name}` on `{net_path.name}` "
        f"(`reps={reps}`, `seed={seed}`).",
        "",
        "Default repository weights are **`w_cvar = 25`**, **`w_tail = 200`**. Note that this is "
        "a **linear scalarization** applied only *after* hard risk-budget constraints (and not a "
        "replacement for exploring the full non-convex Pareto front).",
        "",
        f"- Evaluated plans: {len(evaluations)} (Pareto-optimal candidates: {len(pareto_ids)})",
        f"- Pareto-optimal plan IDs: **{', '.join(pareto_ids)}**",
        f"- Gate outcome: `{gate.outcome.value}`, selected plan: **`{gate.selected_plan_id}`**",
        f"- Default weights winner: **`{default_row['selected_plan']}`** "
        f"(score {default_row['score']:.2f}, mean cost {default_row['mean_cost']:.2f}, "
        f"CVaR95 {default_row['cvar95_delay_hours']:.2f}h)",
        f"- Distinct winning plans across grid: **{', '.join(distinct_winners)}**",
        "",
        "| w_cvar | w_tail | selected_plan | score | mean_cost | cvar95_h | tail_risk | service |",
        "|---:|---:|---|---:|---:|---:|---:|---:|",
    ]
    for r in rows:
        if r["w_cvar"] in {0, 25, 100, 200} and r["w_tail"] in {0, 200, 800}:
            tag = " (default)" if r["is_default_weights"] else ""
            md_lines.append(
                f"| {r['w_cvar']} | {r['w_tail']} | `{r['selected_plan']}`{tag} | "
                f"{r['score']:.1f} | {r['mean_cost']:.1f} | {r['cvar95_delay_hours']:.2f} | "
                f"{r['tail_risk_probability']:.3f} | {r['service_level']:.3f} |"
            )
    (out_dir / "pareto_sensitivity.md").write_text("\n".join(md_lines) + "\n", encoding="utf-8")

    # Pareto front chart (PNG + SVG)
    fig, ax = plt.subplots(figsize=(7.5, 4.8))
    dom = [e for e in evaluations if not e.pareto_optimal]
    front = sorted([e for e in evaluations if e.pareto_optimal], key=lambda e: e.mean_cost)
    if dom:
        ax.scatter(
            [e.mean_cost for e in dom],
            [e.cvar95_delay_hours for e in dom],
            c="#94a3b8",
            s=45,
            label="Dominated plans",
            zorder=2,
        )
    if front:
        ax.scatter(
            [e.mean_cost for e in front],
            [e.cvar95_delay_hours for e in front],
            c="#0d9488",
            s=95,
            marker="*",
            label="Pareto-optimal plans",
            zorder=4,
        )
    for e in evaluations:
        if e.pareto_optimal or e.plan_id in {
            "reroute_B_V1",
            "solver_ortools",
            "backup_B",
            "wait_B_V2",
        }:
            ax.annotate(
                e.plan_id,
                (e.mean_cost, e.cvar95_delay_hours),
                textcoords="offset points",
                xytext=(6, 4),
                fontsize=7.5,
            )
    ax.set_xlabel("Mean total cost")
    ax.set_ylabel("CVaR95 delay (hours)")
    ax.set_title(f"Pareto front: cost vs. tail delay (demo: reps={reps}, seed={seed})")
    ax.grid(True, alpha=0.3)
    ax.legend()
    fig.tight_layout()
    fig.savefig(out_dir / "pareto_front.png", dpi=140)
    fig.savefig(out_dir / "pareto_front.svg")
    plt.close(fig)

    # Sensitivity heatmap (score by w_cvar x w_tail, annotated with winning plan)
    score_mat = np.zeros((len(w_tail_grid), len(w_cvar_grid)), dtype=float)
    plan_mat = [["" for _ in w_cvar_grid] for _ in w_tail_grid]
    for r in rows:
        i = w_tail_grid.index(r["w_tail"])
        j = w_cvar_grid.index(r["w_cvar"])
        score_mat[i, j] = r["score"]
        plan_mat[i][j] = r["selected_plan"]

    fig, ax = plt.subplots(figsize=(9.5, 4.8))
    im = ax.imshow(score_mat, aspect="auto", cmap="YlGnBu")
    ax.set_xticks(range(len(w_cvar_grid)), [str(v) for v in w_cvar_grid])
    ax.set_yticks(range(len(w_tail_grid)), [str(v) for v in w_tail_grid])
    ax.set_xlabel("w_cvar (penalty per hour of CVaR95 delay)")
    ax.set_ylabel("w_tail (penalty on P(delay > 5h))")
    ax.set_title(f"Weight sensitivity of selected plan (demo: reps={reps}, seed={seed})")
    for i in range(len(w_tail_grid)):
        for j in range(len(w_cvar_grid)):
            star = "*" if (w_cvar_grid[j] == 25 and w_tail_grid[i] == 200) else ""
            ax.text(
                j,
                i,
                f"{plan_mat[i][j]}{star}\n{score_mat[i, j]:.1f}",
                ha="center",
                va="center",
                fontsize=7.2,
                color="black",
            )
    fig.colorbar(im, ax=ax, label="Selection score")
    fig.tight_layout()
    fig.savefig(out_dir / "pareto_sensitivity.png", dpi=140)
    plt.close(fig)

    return {
        "demo_message": str(msg_path.name),
        "network": str(net_path.name),
        "reps": reps,
        "seed": seed,
        "gate_outcome": gate.outcome.value,
        "selected_plan_id": gate.selected_plan_id,
        "pareto_plan_ids": pareto_ids,
        "default_weights_winner": default_row,
        "distinct_winners": distinct_winners,
    }
