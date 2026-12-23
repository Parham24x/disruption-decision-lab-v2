"""Pareto-frontier marking and cost-justified scalarization weights."""

from dataclasses import dataclass

from disruption_lab.models import NetworkState, PlanEvaluation


@dataclass(frozen=True)
class SelectionWeights:
    """Configurable linear scalarization weights for post-constraint ranking.

    Reference defaults (w_cvar=25.0, w_tail=200.0) correspond to the
    stated stakeholder preferences below (the 0.3125 risk-aversion factor in
    derive_selection_weights is a recorded policy choice, not fitted data):
    - ``w_cvar``: marginal cost per hour of tail delay (CVaR95), representing
      a conservative service-recovery shadow price (~12.5x a single-unit delay
      penalty of 2.0/unit·h, or ~0.31x of average-store delay penalty of 80/h).
    - ``w_tail``: fixed penalty weight on ``P(delay > 5h)`` representing an
      SLA breach / customer-escalation cost (~200 monetary units at p=1.0).

    Use :func:`derive_selection_weights` to compute weights directly from a
    network's demand and delay-penalty parameters.
    """

    w_cvar: float = 25.0
    w_tail: float = 200.0
    w_shortfall: float = 0.0


DEFAULT_WEIGHTS = SelectionWeights()


def derive_selection_weights(
    network: NetworkState,
    *,
    sla_breach_cost: float = 200.0,
    tail_risk_aversion: float = 0.3125,
) -> SelectionWeights:
    """Derive cost-grounded scalarization weights from network parameters.

    ``w_cvar = mean_store_demand * delay_penalty_per_unit_hour * tail_risk_aversion``
    ``w_tail = sla_breach_cost`` (expected escalation / penalty cost of breaching
    the 5-hour tail-delay threshold).
    """
    store_demands = [n.demand_units for n in network.nodes if n.kind == "store"]
    mean_demand = sum(store_demands) / len(store_demands) if store_demands else 0.0
    w_cvar = round(mean_demand * network.delay_penalty_per_unit_hour * tail_risk_aversion, 2)
    return SelectionWeights(w_cvar=w_cvar, w_tail=float(sla_breach_cost))


def selection_score(
    ev: PlanEvaluation,
    weights: SelectionWeights | None = None,
) -> float:
    """Documented post-constraint selection score.

    ``score = mean_cost + w_cvar * cvar95_delay_hours + w_tail * tail_risk_probability``

    The score only ranks plans that already passed the hard risk constraints;
    it must never override the risk budget.
    """
    w = weights or DEFAULT_WEIGHTS
    return (
        ev.mean_cost
        + w.w_cvar * ev.cvar95_delay_hours
        + w.w_tail * ev.tail_risk_probability
        + w.w_shortfall * ev.service_level_shortfall_prob
    )


def _dominates(a: PlanEvaluation, b: PlanEvaluation) -> bool:
    no_worse = (
        a.mean_cost <= b.mean_cost
        and a.cvar95_delay_hours <= b.cvar95_delay_hours
        and a.tail_risk_probability <= b.tail_risk_probability
        and a.unmet_demand_units <= b.unmet_demand_units
        and a.service_level >= b.service_level
    )
    strictly_better = (
        a.mean_cost < b.mean_cost
        or a.cvar95_delay_hours < b.cvar95_delay_hours
        or a.tail_risk_probability < b.tail_risk_probability
        or a.unmet_demand_units < b.unmet_demand_units
        or a.service_level > b.service_level
    )
    return no_worse and strictly_better


def mark_pareto(evaluations: list[PlanEvaluation]) -> list[PlanEvaluation]:
    """Return copies with ``pareto_optimal`` set for non-dominated plans."""
    marked: list[PlanEvaluation] = []
    for candidate in evaluations:
        dominated = any(
            _dominates(other, candidate)
            for other in evaluations
            if other.plan_id != candidate.plan_id
        )
        marked.append(candidate.model_copy(update={"pareto_optimal": not dominated}))
    return marked
