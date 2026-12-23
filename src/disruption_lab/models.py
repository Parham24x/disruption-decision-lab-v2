"""Typed domain models for Disruption Decision Lab v2 (spec section 4)."""

from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field, model_validator


class DisruptionType(StrEnum):
    ROUTE_BLOCKAGE = "route_blockage"
    VEHICLE_BREAKDOWN = "vehicle_breakdown"
    DEMAND_SURGE = "demand_surge"
    SUPPLIER_DELAY = "supplier_delay"
    NONE = "none"
    UNKNOWN = "unknown"


class DisruptionEvent(BaseModel):
    """A single disruption event extracted from an individual message clause."""

    disruption_type: DisruptionType
    affected_node_id: str | None = None
    affected_edge_id: str | None = None
    affected_vehicle_id: str | None = None
    severity_mean: float = Field(default=0.45, ge=0.0, le=1.0)
    duration_mean_hours: float = Field(default=0.0, ge=0.0)
    clause_text: str = ""


class ProbabilisticSignal(BaseModel):
    """A probabilistic disruption signal extracted from a text message."""

    type_probabilities: dict[DisruptionType, float]
    affected_node_id: str | None = None
    affected_edge_id: str | None = None
    affected_vehicle_id: str | None = None
    severity_mean: float = Field(ge=0.0, le=1.0)
    severity_sd: float = Field(ge=0.0)
    duration_mean_hours: float = Field(ge=0.0)
    duration_sd_hours: float = Field(ge=0.0)
    confidence: float = Field(ge=0.0, le=1.0)
    source: str = "rules"
    raw_text: str = ""
    resolved_cue_detected: bool = False
    feedback_calibrated: bool = False
    is_compound: bool = False
    secondary_disruptions: list[DisruptionEvent] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_probabilities(self) -> "ProbabilisticSignal":
        if not self.type_probabilities:
            raise ValueError("type_probabilities must not be empty")
        for dtype, prob in self.type_probabilities.items():
            if prob < 0.0:
                raise ValueError(f"probability for {dtype} is negative: {prob}")
        total = sum(self.type_probabilities.values())
        if abs(total - 1.0) > 1e-6:
            raise ValueError(f"type_probabilities must sum to 1, got {total}")
        # An unknown-dominant signal must not be reported confidently.
        top_type, top_prob = max(self.type_probabilities.items(), key=lambda kv: kv[1])
        if top_type is DisruptionType.UNKNOWN and self.confidence > 0.55:
            raise ValueError("unknown-dominant signal cannot have confidence above 0.55")
        if top_prob < 0.34 and self.confidence > 0.9:
            raise ValueError("confidence is implausibly high for a diffuse distribution")
        return self

    @property
    def top_type(self) -> DisruptionType:
        return max(self.type_probabilities.items(), key=lambda kv: kv[1])[0]


class Node(BaseModel):
    id: str
    kind: Literal["depot", "store", "supplier", "hub"]
    inventory_units: float = Field(default=0.0, ge=0.0)
    demand_units: float = Field(default=0.0, ge=0.0)
    deadline_hours: float | None = None
    dock_capacity: int = Field(default=1, ge=1)


class Edge(BaseModel):
    id: str
    source: str
    target: str
    travel_mean_hours: float = Field(ge=0.0)
    travel_sd_hours: float = Field(ge=0.0)
    cost_per_trip: float = Field(ge=0.0)
    capacity_units: float = Field(ge=0.0)
    blocked: bool = False


class Vehicle(BaseModel):
    id: str
    home_node_id: str
    capacity_units: float = Field(ge=0.0)
    available_at_hours: float = Field(default=0.0, ge=0.0)
    cost_per_hour: float = Field(ge=0.0)


class NetworkState(BaseModel):
    nodes: list[Node]
    edges: list[Edge]
    vehicles: list[Vehicle]
    current_time_hours: float = 0.0
    backup_vehicle_cost: float = Field(ge=0.0)
    backup_callout_delay_hours: float = Field(default=1.0, ge=0.0)
    backup_unavailability_prob: float = Field(default=0.10, ge=0.0, le=1.0)
    split_handling_cost: float = Field(ge=0.0)
    delay_penalty_per_unit_hour: float = Field(ge=0.0)
    safety_stock_fraction: float = Field(default=0.0, ge=0.0, le=1.0)

    @model_validator(mode="after")
    def _validate_graph(self) -> "NetworkState":
        node_ids = [n.id for n in self.nodes]
        if len(node_ids) != len(set(node_ids)):
            raise ValueError("node ids must be unique")
        edge_ids = [e.id for e in self.edges]
        if len(edge_ids) != len(set(edge_ids)):
            raise ValueError("edge ids must be unique")
        node_set = set(node_ids)
        for edge in self.edges:
            if edge.source not in node_set or edge.target not in node_set:
                raise ValueError(f"edge {edge.id} references an unknown node")
        for vehicle in self.vehicles:
            if vehicle.home_node_id not in node_set:
                raise ValueError(f"vehicle {vehicle.id} has an unknown home node")
        if not any(n.kind == "depot" for n in self.nodes):
            raise ValueError("network must contain at least one depot")
        return self

    def node_by_id(self, node_id: str) -> Node:
        for node in self.nodes:
            if node.id == node_id:
                return node
        raise KeyError(f"unknown node: {node_id}")

    def edge_by_id(self, edge_id: str) -> Edge:
        for edge in self.edges:
            if edge.id == edge_id:
                return edge
        raise KeyError(f"unknown edge: {edge_id}")

    def vehicle_by_id(self, vehicle_id: str) -> Vehicle:
        for vehicle in self.vehicles:
            if vehicle.id == vehicle_id:
                return vehicle
        raise KeyError(f"unknown vehicle: {vehicle_id}")

    def depot(self) -> Node:
        for node in self.nodes:
            if node.kind == "depot":
                return node
        raise ValueError("no depot in network")  # pragma: no cover - validated above


class ShipmentAssignment(BaseModel):
    vehicle_id: str
    source_node_id: str
    target_node_id: str
    edge_id: str
    quantity_units: float = Field(ge=0.0)
    departure_offset_hours: float = Field(ge=0.0)
    priority: int = 1


PlanStrategy = Literal["wait", "reroute", "backup_vehicle", "split_shipment", "combined"]


class RecoveryPlan(BaseModel):
    plan_id: str
    strategy: PlanStrategy
    assignments: list[ShipmentAssignment]
    use_backup_vehicle: bool = False
    split_fraction: float | None = Field(default=None, ge=0.0, le=1.0)
    fixed_cost: float = Field(ge=0.0)
    feasible: bool = True
    infeasibility_reasons: list[str] = Field(default_factory=list)
    node_inferred: bool = False

    @model_validator(mode="after")
    def _validate_plan(self) -> "RecoveryPlan":
        if self.strategy in {"split_shipment", "combined"} and self.split_fraction is None:
            # Combined plans may be reroute-only; split plans must state a fraction.
            if self.strategy == "split_shipment":
                raise ValueError("split_shipment plans require split_fraction")
        if not self.feasible and not self.infeasibility_reasons:
            raise ValueError("infeasible plans must carry infeasibility_reasons")
        return self


class PlanEvaluation(BaseModel):
    plan_id: str
    reps: int = Field(ge=1)
    mean_cost: float
    cost_ci_low: float
    cost_ci_high: float
    mean_weighted_delay_hours: float = Field(ge=0.0)
    p95_delay_hours: float = Field(ge=0.0)
    cvar95_delay_hours: float = Field(ge=0.0)
    service_level: float = Field(ge=0.0, le=1.0)
    service_level_shortfall_prob: float = Field(default=0.0, ge=0.0, le=1.0)
    tail_risk_probability: float = Field(ge=0.0, le=1.0)
    unmet_demand_units: float = Field(ge=0.0)
    pareto_optimal: bool = False


class GateOutcome(StrEnum):
    AUTO_APPROVE = "auto_approve"
    HUMAN_REVIEW = "human_review"
    BLOCK = "block"


class GateDecision(BaseModel):
    outcome: GateOutcome
    selected_plan_id: str | None = None
    reasons: list[str] = Field(default_factory=list)
    risk_budget: dict[str, float] = Field(default_factory=dict)
    evaluated_plan_ids: list[str] = Field(default_factory=list)
