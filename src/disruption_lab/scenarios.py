"""Correlated scenario generation from a probabilistic signal.

Uncertainty in the parsed signal (type probabilities, severity and duration
distributions, edge/vehicle identifiers, backup availability, and secondary
disruption risk) directly drives these draws.
"""

from dataclasses import dataclass, field

import numpy as np

from disruption_lab.models import DisruptionType, NetworkState, ProbabilisticSignal

_TYPES = list(DisruptionType)


@dataclass(frozen=True)
class ScenarioDraw:
    rep_index: int
    disruption_type: DisruptionType
    severity: float
    duration_hours: float
    shared_factor: float
    travel_multipliers: dict[str, float] = field(default_factory=dict)
    demand_multipliers: dict[str, float] = field(default_factory=dict)
    service_multiplier: float = 1.0
    secondary_disruption: bool = False
    affected_node_id: str | None = None
    affected_edge_id: str | None = None
    affected_vehicle_id: str | None = None
    backup_available: bool = True
    backup_delay_hours: float = 0.0
    extra_blockage_edges: tuple[str, ...] = ()


def _probability_vector(signal: ProbabilisticSignal) -> np.ndarray:
    vec = np.array([signal.type_probabilities.get(t, 0.0) for t in _TYPES], dtype=float)
    total = vec.sum()
    if total <= 0:
        raise ValueError("type probabilities must sum to a positive value")
    return vec / total


def generate_scenarios(
    signal: ProbabilisticSignal,
    network: NetworkState,
    reps: int,
    seed: int = 42,
    extra_blockage_edges: tuple[str, ...] = (),
) -> list[ScenarioDraw]:
    """Generate ``reps`` seeded, correlated scenario draws.

    A shared latent factor links duration, travel-time, service, and demand
    draws so bad outcomes co-occur.
    """
    if reps < 1:
        raise ValueError("reps must be >= 1")
    rng = np.random.default_rng(seed)
    probs = _probability_vector(signal)
    store_ids = [n.id for n in network.nodes if n.kind == "store"]
    draws: list[ScenarioDraw] = []

    for rep in range(reps):
        shared = float(rng.standard_normal())
        type_idx = int(rng.choice(len(_TYPES), p=probs))
        dtype = _TYPES[type_idx]
        is_none = dtype is DisruptionType.NONE
        is_unknown = dtype is DisruptionType.UNKNOWN

        severity = float(np.clip(rng.normal(signal.severity_mean, signal.severity_sd), 0.0, 1.0))
        eff_severity = 0.0 if is_none else severity

        if is_none:
            duration = 0.0
        elif is_unknown:
            # Epistemic uncertainty: conservative positive duration spread.
            z_dur = float(rng.standard_normal())
            base_dur = max(2.0, signal.duration_mean_hours)
            base_sd = max(1.0, signal.duration_sd_hours)
            duration = max(0.0, base_dur + base_sd * (0.7 * z_dur + 0.7 * shared))
        else:
            z_dur = float(rng.standard_normal())
            duration = max(
                0.0,
                signal.duration_mean_hours
                + signal.duration_sd_hours * (0.7 * z_dur + 0.7 * shared),
            )

        travel: dict[str, float] = {}
        for edge in network.edges:
            z = float(rng.standard_normal())
            on_affected_edge = signal.affected_edge_id == edge.id or (
                edge.id in extra_blockage_edges
            )
            on_affected_node = signal.affected_node_id is not None and (
                edge.source == signal.affected_node_id or edge.target == signal.affected_node_id
            )
            boost = 0.0
            if dtype is DisruptionType.ROUTE_BLOCKAGE and (on_affected_edge or on_affected_node):
                boost = 0.9 * eff_severity
            elif is_unknown:
                # Unknown disruptions elevate travel variance conservatively.
                boost = 0.25 * max(0.3, eff_severity)
            _sd_coeff = 0.10
            if edge.travel_mean_hours > 0:
                _sd_coeff = min(0.60, max(0.05, edge.travel_sd_hours / edge.travel_mean_hours))
            travel[edge.id] = float(max(0.5, 1.0 + 0.15 * shared + _sd_coeff * z + boost))

        demand: dict[str, float] = {}
        for node_id in store_ids:
            z = float(rng.standard_normal())
            boost = 0.0
            if dtype is DisruptionType.DEMAND_SURGE:
                if node_id == signal.affected_node_id:
                    boost = 0.6 * eff_severity
                else:
                    boost = 0.1 * eff_severity
            elif is_unknown:
                boost = 0.1 * max(0.3, eff_severity)
            demand[node_id] = float(max(0.7, 1.0 + 0.12 * shared + 0.08 * z + boost))

        service_multiplier = float(
            max(
                0.7,
                1.0 + (0.15 if is_unknown else 0.10) * shared + 0.08 * float(rng.standard_normal()),
            )
        )
        secondary_p = 0.05 if is_none else min(0.6, 0.08 + 0.25 * eff_severity)
        secondary = bool(rng.random() < secondary_p)

        backup_available = bool(rng.random() >= network.backup_unavailability_prob)
        callout_mean = network.backup_callout_delay_hours
        if callout_mean > 0:
            backup_delay = float(
                max(0.0, callout_mean + 0.25 * callout_mean * float(rng.standard_normal()))
            )
        else:
            backup_delay = 0.0

        resolved_vehicle_id = signal.affected_vehicle_id
        if dtype is DisruptionType.VEHICLE_BREAKDOWN:
            _known = {v.id for v in network.vehicles}
            if resolved_vehicle_id not in _known:
                _vids = [v.id for v in network.vehicles]
                resolved_vehicle_id = str(rng.choice(_vids)) if _vids else None

        draws.append(
            ScenarioDraw(
                rep_index=rep,
                disruption_type=dtype,
                severity=severity if not is_none else 0.0,
                duration_hours=float(duration),
                shared_factor=shared,
                travel_multipliers=travel,
                demand_multipliers=demand,
                service_multiplier=service_multiplier,
                secondary_disruption=secondary,
                affected_node_id=signal.affected_node_id,
                affected_edge_id=signal.affected_edge_id,
                affected_vehicle_id=resolved_vehicle_id,
                backup_available=backup_available,
                backup_delay_hours=backup_delay,
                extra_blockage_edges=extra_blockage_edges,
            )
        )
    return draws
