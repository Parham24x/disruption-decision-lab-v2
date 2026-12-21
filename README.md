<p align="center">
  <img src="docs/assets/workflow.png" alt="Disruption Decision Lab v2 Pipeline" width="100%">
</p>

<p align="center">
  <a href="https://github.com/Parham24x/disruption-decision-lab-v2/actions/workflows/ci.yml"><img src="https://github.com/Parham24x/disruption-decision-lab-v2/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <img src="https://img.shields.io/badge/Python-3.11%2B-blue" alt="Python 3.11+">
  <img src="https://img.shields.io/badge/License-MIT-green" alt="License: MIT">
  <img src="https://img.shields.io/badge/Data-synthetic-orange" alt="Synthetic data">
  <img src="https://img.shields.io/badge/Pareto-5--objective-0EA5E9" alt="5-objective Pareto">
</p>

# Disruption Decision Lab v2

Operational disruption messages (Persian or English) arrive unstructured:
a route is blocked, a vehicle fails, demand surges. This project converts
such a message into a **probabilistic** disruption signal, generates
parameterized **full-network** recovery plans for a small logistics network,
evaluates them with stochastic discrete-event simulation (`SimPy`), marks the
5-objective **Pareto frontier**, and applies a deterministic risk-controlled
gate that either auto-approves a safe plan, escalates to human review, or
blocks execution. The defensible claim is selective, auditable automation
under a stated risk budget — not industrial validation and not world-first
novelty.

## End-to-End Workflow

![Disruption Decision Lab v2 Workflow](docs/assets/workflow.png)

```mermaid
flowchart LR
    MSG["Message (FA/EN)"] --> PARSER["Rule parser (negation + ZWNJ)"]
    PARSER --> SIGNAL["ProbabilisticSignal"]
    SIGNAL --> SCEN["Correlated scenarios (CRN)"]
    SIGNAL --> PLANNER["Full-network planner + OR-Tools/PuLP/greedy"]
    PLANNER --> SIM["SimPy stochastic DES"]
    SCEN --> SIM
    SIM --> PARETO["5-obj Pareto frontier"]
    PARETO --> GATE["Deterministic risk gate"]
    GATE -->|auto_approve| EXEC["Execute plan"]
    GATE -->|human_review| HUMAN["Human decision"]
    HUMAN -->|approve| EXEC
    GATE -->|block| STOP["Execution blocked"]
```

## Quickstart

```bash
python -m pip install -e ".[dev]"
python -m disruption_lab.cli demo --message-file examples/message_fa.txt --network examples/network.json --reps 500 --seed 42
python -m disruption_lab.cli demo --message-file examples/message_en.txt --network examples/network.json --reps 500 --seed 42
python -m disruption_lab.cli parser-eval
python -m disruption_lab.cli calibrate
python -m disruption_lab.cli benchmark --scenarios 200 --reps 300 --seed 123
python -m pytest -q
python -m ruff check src tests
```

## Pareto Frontier & Weight Sensitivity

The lab computes 5-objective dominance (`mean_cost`, `cvar95_delay_hours`,
`tail_risk_probability`, `unmet_demand_units` minimized; `service_level`
maximized). Inside the hard risk-budget passing set, candidates are ranked by
the linear scalarization:

```math
\mathrm{score} = \mathrm{mean\ cost} + 25 \cdot \mathrm{CVaR}_{95}(\mathrm{delay\ [h]}) + 200 \cdot \mathbb{P}(\mathrm{tail\ risk})
```

<p align="center">
  <img src="results/pareto_front.png" alt="Cost vs CVaR95 Pareto Frontier" width="88%">
</p>

See [`results/pareto_sensitivity.md`](results/pareto_sensitivity.md) and
[`results/pareto_sensitivity.png`](results/pareto_sensitivity.png) for a grid
sensitivity check over `(w_cvar, w_tail)`. Because `selection_score` is a
linear scalarization with fixed illustrative weights, it is documented as a
post-constraint tie-breaker rather than a substitute for exploring the full
Pareto frontier.

## Demo input / output

Input (`examples/message_fa.txt`):

```text
مسیر فروشگاه ب به دلیل ترافیک سنگین حدود شش ساعت مسدود است و وضعیت شدید گزارش شده است.
```

After the `fix/logic-pareto-workflow` fixes (all 14 plans now cover the full
network fairly, multi-hop path costs sum every leg, negation & ZWNJ are
normalized in FA/EN, `VEHICLE_BREAKDOWN` delays only one vehicle, and zero
delivery reports non-zero delay):

- Signal: node `B`, duration `6.0h`, severity `0.85`, confidence `≈ 0.77`.
- Plans generated: 14 (full-network templates + `solver_ortools`).
- Pareto-optimal plans: `wait_B_V2`, `reroute_B_V1`, `reroute_B_V2`, `solver_ortools`.
- Gate outcome: `human_review`, selected `reroute_B_V1` (stochastic demand
  multipliers leave unmet demand above the strict zero-unmet budget).

> Re-run `python -m disruption_lab.cli benchmark --scenarios 200 --reps 300 --seed 123`
> in an environment with `simpy` installed to refresh `results/benchmark_summary.csv`
> and `results/benchmark.md` using the corrected full-network template planner.

## Key Fixes in `fix/logic-pareto-workflow`

- **`planner.py`**: Template plans now include baseline deliveries for
  unaffected stores (fair benchmark comparison with `solver_*`); `_est_path_cost`
  sums all legs of multi-hop paths; safe `ortools -> pulp -> enumeration`
  fallback labels the plan with the actual backend used.
- **`parser.py`**: Proper Persian/English negation suppression, ZWNJ/hamza/ي/ك
  normalization across keyword tables, Unicode word-boundary matching
  (`low`/`slow`, `high`/`highway`, `کم`/`کمتر`), uppercase node fallback on raw
  text, overlap deduplication, and `"half an hour"` parsing.
- **`gate.py`**: Excludes `_is_severe` plans before picking `least_bad_plan`,
  and records only plans with actual simulation evaluations in
  `evaluated_plan_ids`.
- **`simulation.py`**: Delays only one vehicle on `VEHICLE_BREAKDOWN`, uses
  absolute clocks (`current_time_hours + env.now`) for blockage and deadlines,
  and reports a non-zero failure delay when `delivered_total == 0`.

## Limitations

Synthetic data and arbitrary example-network parameters; no industrial
validation; rule-parser keyword limits; SimPy simplifications (no vehicle
return legs); linear scalarization weights in `selection_score`; calibration
helpers are simple fallbacks without formal coverage claims. See
[`docs/limitations.md`](docs/limitations.md).

## Repository structure

```text
src/disruption_lab/   core: models, parser, calibration, scenarios, planner,
                      simulation, pareto, gate, replanning, feedback,
                      pipeline, benchmark, cli, optional streamlit_app
tests/                unit + integration tests (incl. fix regressions)
examples/             network.json, FA/EN sample messages, expected output shape
data/                 synthetic 120-message FA/EN parser dataset (+ generator)
docs/                 architecture, methods, benchmark protocol, limitations,
                      FA roadmap, workflow diagram (docs/assets/workflow.{png,svg})
results/              Pareto front, weight sensitivity, benchmark outputs
.github/workflows/    CI (ruff + pytest)
```

## Optional live-model setup

The core runs fully offline. Optional adapters are environment-variable
only (see `.env.example`); never commit real keys:

```bash
DISRUPTION_LAB_LLM_BASE_URL=https://your-endpoint/v1
DISRUPTION_LAB_LLM_API_KEY=...
DISRUPTION_LAB_LLM_MODEL=...
```

No live LLM/Jev testing is claimed in this repository: no key was supplied
and no live run is recorded.
