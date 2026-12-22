# Disruption Decision Lab v2

## Problem

Unstructured Persian and English operational messages (e.g., blocked routes, flat tires, flooding, demand surges, supplier delays) must be converted rapidly into recovery plans for logistics networks. Executing heuristic or deterministic plans blindly exposes operations to tail delays, unmet demand, and parser misclassifications.

## Hypothesis

Pairing a bilingual probabilistic parser (with negation/resolution awareness and explicit `edge`/`vehicle` extraction) with stochastic discrete-event simulation (return legs, secondary shocks, backup callout delay/unavailability), a VRPTW-style time-aware solver (`ortools -> pulp -> enumeration`), exact `CVaR95` and probabilistic chance constraints, and a deterministic Risk Gate achieves **selective, auditable automation** while eliminating unsafe auto-execution when uncertainty is high.

## Key Results (Regenerated, Synthetic)

All figures below come directly from `results/benchmark.json` (120 episodes across 3 master seeds `[123, 124, 125]`, 150 decision & evaluation replications on separate seeds, `ortools` solver active, parser-independent `heuristic_only` baseline). No live LLM/Jev model was used.

| arm | mean cost | 95% CI | service | CVaR95 delay | regret | unsafe auto | escalation |
|---|---:|---|---:|---:|---:|---:|---:|
| heuristic_only | 655.8 | [609.5, 707.5] | 0.933 | 2.17 | 8.3 | 1.000 | 0.000 |
| parser_heuristic | 1271.8 | [1104.2, 1436.3] | 0.933 | 5.76 | 624.2 | 1.000 | 0.000 |
| deterministic_opt_only | 1401.3 | [1245.3, 1563.5] | 0.933 | 6.72 | 753.7 | 1.000 | 0.000 |
| parser_sim_no_gate | 751.4 | [694.3, 808.4] | 0.932 | 2.59 | 103.9 | 1.000 | 0.000 |
| parser_opt_sim_no_gate | 665.2 | [615.6, 719.2] | 0.933 | 2.01 | 17.6 | 1.000 | 0.000 |
| full_system_gate | 665.2 | [615.6, 719.2] | 0.933 | 2.01 | 17.6 | 0.000 | 1.000 |
| oracle_upper_bound | 647.5 | [603.5, 695.7] | 0.932 | 1.82 | 0.0 | 1.000 | 0.000 |

- **Parser (held-out template test, n=24)**: FA `0.833`, EN `0.833`, overall `0.833` (Brier `0.327`, duration MAE `1.000h`).
- **Parser (out-of-template synthetic OOD set, n=40)**: FA `0.800`, EN `0.950`, overall `0.875` (Brier `0.210`, duration MAE `0.469h`).
- **Selective-prediction curve**: See `results/benchmark_risk_coverage.csv` and `results/benchmark_risk_coverage.png`.
- **Multi-network & simultaneous disruptions**: Tested on `small` (3 stores, 2 vehicles), `medium` (6 stores, 4 vehicles), `large` (10 stores, 6 vehicles), and dual-edge simultaneous blockages (`results/benchmark_networks.csv`).
- **Calibration (no in-sample leakage)**: Temperature scaling fitted on `validation` (n=24, `T = 1.25`) and evaluated on held-out `test` (n=24).

## Mathematical Model & Validation

See [`docs/math_model_and_validation.md`](docs/math_model_and_validation.md) for full sets, indices, decision variables, objective function, constraints, weight derivation, and simulation validation invariants.

Post-constraint tie-breaking score (never overrides the Risk Gate):

```math
\text{score}(p) = \mathbb{E}[\text{cost}] + 25 \cdot \text{CVaR}_{0.95}(\text{delay}) + 200 \cdot P(\text{delay} > 5\text{h})
```

Default chance constraint: `P(service_level < 0.95) <= 0.05`. Mandatory escalation to `human_review` occurs when the disruption type is `unknown` or the affected node cannot be identified from the message.

## Quickstart

```bash
python -m pip install -e ".[dev,solver]"
python -m disruption_lab.cli demo --message-file examples/message_fa.txt --network examples/network.json --reps 500 --seed 42
python -m disruption_lab.cli demo --message-file examples/message_en.txt --network examples/network.json --reps 500 --seed 42
python -m disruption_lab.cli parser-eval
python -m disruption_lab.cli calibrate
python -m disruption_lab.cli benchmark --scenarios 200 --reps 300 --seed 123
python -m pytest -q
python -m ruff check src tests
python -m ruff format --check src tests
```

Optional interactive UI (`pip install -e ".[ui]"`):

```bash
streamlit run src/disruption_lab/streamlit_app.py
```

Supports custom network JSON uploads, interactive risk-budget sliders, plan comparison table, Pareto frontier chart, and Approve / Reject / Override buttons that log feedback to JSONL and feed back into duration priors.

## Demo Input / Output

Input (`examples/message_fa.txt`):

`مسیر فروشگاه ب به دلیل ترافیک سنگین حدود شش ساعت مسدود است و وضعیت شدید گزارش شده است.`

Regenerated output (`examples/expected_demo_output.json`, 500 reps, seed 42):
- Signal: `route_blockage`, node `B`, duration `6.0h`, severity `0.85`, confidence `0.774`.
- Plans evaluated: `14` (full-network recovery templates + `solver_ortools`).
- Pareto-optimal plans: `reroute_B_V2`.
- Gate outcome: `human_review`, selected `reroute_B_V2`.

## Repository Structure

```text
src/disruption_lab/   core: models, parser, calibration, scenarios, planner,
                      simulation, pareto, gate, replanning, feedback,
                      pipeline, benchmark, cli, optional streamlit_app
tests/                unit, integration & audit regression tests
examples/             network.json, FA/EN messages, expected_demo_output.json
data/                 template 120-row dataset + out-of-template 40-row OOD set
docs/                 math_model_and_validation.md, architecture, limitations
results/              regenerated benchmark CSVs/JSON/MD & charts
.github/workflows/    CI (installs .[dev,solver], runs ruff + pytest)
```

## Limitations

Synthetic data and example-network parameters; no industrial validation; OOD dataset is synthetic handwritten rather than live operator logs; rule-parser keyword limits; linear scalarization weights are documented reference defaults configurable via `SelectionWeights`.
