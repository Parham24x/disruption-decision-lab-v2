"""Pareto-frontier marking over plan evaluations."""

from disruption_lab.models import PlanEvaluation


def selection_score(ev: PlanEvaluation) -> float:
    """Documented selection score (spec section 9.2).

    ``score = mean_cost + 25 * cvar95_delay_hours + 200 * tail_risk_probability``

    The score only ranks plans that already passed the hard risk constraints;
    it must never override the risk budget.
    """
    return ev.mean_cost + 25.0 * ev.cvar95_delay_hours + 200.0 * ev.tail_risk_probability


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
