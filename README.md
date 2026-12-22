<div align="center">

# Disruption Decision Lab v2

**Bilingual, stochastic, risk-gated decision support for logistics disruption recovery**

[فارسی (Persian)](README_FA.md) · [How It Works](#how-it-works) · [Key Results](#key-results) · [Math Model](#mathematical-model--validation) · [Quickstart](#quickstart) · [Repo Map](#repository-structure)

</div>

<p align="center">
  <a href="https://github.com/Parham24x/disruption-decision-lab-v2/actions/workflows/ci.yml"><img src="https://github.com/Parham24x/disruption-decision-lab-v2/actions/workflows/ci.yml/badge.svg" alt="CI" /></a>
  <img src="https://img.shields.io/badge/Python-3.11%2B-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python 3.11+" />
  <img src="https://img.shields.io/badge/License-MIT-2EA043?style=flat-square" alt="MIT License" />
  <img src="https://img.shields.io/badge/OR--Tools-%3E%3D9.8-4285F4?style=flat-square&logo=google&logoColor=white" alt="OR-Tools" />
  <img src="https://img.shields.io/badge/PuLP-%3E%3D2.8-5A67D8?style=flat-square" alt="PuLP" />
  <img src="https://img.shields.io/badge/SimPy-%3E%3D4.0-0D9488?style=flat-square" alt="SimPy" />
  <br />
  <img src="https://img.shields.io/badge/Pydantic-%3E%3D2.5-E92063?style=flat-square&logo=pydantic&logoColor=white" alt="Pydantic" />
  <img src="https://img.shields.io/badge/NumPy-%3E%3D1.26-013243?style=flat-square&logo=numpy&logoColor=white" alt="NumPy" />
  <img src="https://img.shields.io/badge/Pandas-%3E%3D2.0-150458?style=flat-square&logo=pandas&logoColor=white" alt="Pandas" />
  <img src="https://img.shields.io/badge/Matplotlib-%3E%3D3.8-11557C?style=flat-square" alt="Matplotlib" />
  <img src="https://img.shields.io/badge/Streamlit-UI-FF4B4B?style=flat-square&logo=streamlit&logoColor=white" alt="Streamlit" />
  <img src="https://img.shields.io/badge/pytest-%3E%3D8.0-0A9EDC?style=flat-square&logo=pytest&logoColor=white" alt="pytest" />
  <img src="https://img.shields.io/badge/Ruff-%3E%3D0.4-D7FF64?style=flat-square&logo=ruff&logoColor=black" alt="Ruff" />
</p>


![Workflow](docs/assets/workflow.png)

## Problem

Unstructured Persian and English operational messages — such as blocked routes, flat tires, flooding, demand surges, or supplier delays — must be converted rapidly into actionable recovery plans. Executing heuristic or deterministic plans blindly exposes logistics networks to severe tail delays, unmet demand, and parser misclassifications.

## Hypothesis

Pairing a bilingual probabilistic parser (with negation/resolution awareness and explicit `edge`/`vehicle` extraction) with correlated stochastic discrete-event simulation, a VRPTW-style time- and capacity-aware planner, exact `CVaR95` tail-risk evaluation, chance constraints, and a deterministic **Risk Gate** achieves **selective, auditable automation** while eliminating unsafe auto-execution when uncertainty is high.

## How It Works

1. **Operator Message (`FA` / `EN`)** — Ingests unstructured Persian or English disruption reports alongside a logistics network topology JSON (`nodes`, `edges`, `capacities`, `vehicles`).
2. **Probabilistic Parser** — Applies domain lexicon matching, negation/resolution awareness, and explicit edge/vehicle ID extraction, with temperature scaling (`T = 1.25`) fitted and evaluated on held-out splits via the `calibrate` command (not applied inside `parse_message()` at runtime).
3. **Scenario Generator** — Samples correlated disruption uncertainty using a shared latent factor (`z ~ N(0, 1)`), common random numbers (CRN), split decision/evaluation seeds (zero leakage), backup delays/unavailability, and secondary shocks.
4. **VRPTW-style Planner** — Generates recovery templates (reroute, backup, defer) and optimizes time- and capacity-aware routes with fallback chain **`OR-Tools` → `PuLP` → `Greedy`**.
5. **SimPy Simulation** — Evaluates every candidate plan with discrete-event dynamics including return legs, per-trip vehicle capacity, backup callouts, secondary disruptions, and exact **`CVaR95`** over the worst `ceil(0.05n)` outcomes.
6. **5-Objective Pareto Front + Deterministic Risk Gate** — Computes the non-dominated trade-off frontier (`cost`, `delay`, `CVaR95`, `service level`, `shortfall`), then enforces budget, feasibility, and chance constraints (`P(SL < 0.95) <= 0.50`), routing `unknown` types or missing nodes specifically to `HUMAN_REVIEW` (never `AUTO_APPROVE`), and outputting `AUTO_APPROVE` / `HUMAN_REVIEW` / `BLOCK`.
7. **Replan / Feedback Loop** — Tracks in-transit state, supports human approve/reject/override actions via CLI or Streamlit UI, writes JSONL audit traces, and updates duration priors over time.

## Key Results

All figures below come directly from `results/benchmark.json` (regenerated synthetic benchmark after metric & baseline fixes: **120 episodes** across 3 master seeds `[123, 124, 125]`, **150 decision & 150 evaluation replications** on separate seeds, `ortools` solver active, parser-independent `heuristic_only` baseline, no live LLM/Jev model used).

| Arm | Mean Cost | 95% CI | Service | CVaR95 Delay (h) | Regret | Unsafe Auto | Escalation |
|---|---:|---|---:|---:|---:|---:|---:|
| `heuristic_only` | 698.9 | [648.3, 752.9] | 0.933 | 2.38 | 51.4 | 0.217 | 0.000 |
| `parser_heuristic` | 1271.8 | [1104.2, 1436.3] | 0.933 | 5.76 | 624.2 | 0.367 | 0.000 |
| `deterministic_opt_only` | 741.9 | [696.4, 790.8] | 0.933 | 3.13 | 94.4 | 0.217 | 0.000 |
| `parser_sim_no_gate` | 751.4 | [694.3, 808.4] | 0.932 | 2.59 | 103.9 | 0.183 | 0.000 |
| `parser_opt_sim_no_gate` | 665.2 | [615.6, 719.2] | 0.933 | 2.01 | 17.6 | 0.175 | 0.000 |
| **`full_system_gate`** | **665.2** | **[615.6, 719.2]** | **0.933** | **2.01** | **17.6** | **0.000** | **0.450** |
| `oracle_upper_bound` | 647.5 | [603.5, 695.7] | 0.932 | 1.82 | 0.0 | 0.167 | 0.000 |

- **Metric definitions**: `Unsafe Auto` measures operational safety breaches (`tail_risk > 0.25`, `service < 0.80`, or `CVaR95 > 5.0h`), while the default chance constraint is calibrated to `P(SL < 0.95) <= 0.50` for nominal dispatch (`safety_stock_fraction = 0.0`, where baseline demand noise alone gives `P(SL < 0.95) ~= 0.40`), yielding **55% auto-approval** and **45% human escalation** with `0.000` operational unsafe rate (pass `0.05` explicitly when safety stock is buffered). `heuristic_only` respects single-trip vehicle capacity, and `deterministic_opt_only` uses full deterministic point-estimate cost (including wait offsets and deadline delays) without stochastic variance.
- **Parser (held-out template test, `n = 24`)**: FA `0.833`, EN `0.833`, overall `0.833` (Brier `0.327`, duration MAE `1.000h`).
- **Parser (out-of-template synthetic OOD, `n = 40`)**: FA `0.800`, EN `0.950`, overall `0.875` (Brier `0.210`, duration MAE `0.469h`).
- **Calibration (no in-sample leakage)**: Temperature scaling fitted on `validation` (`n = 24`, `T = 1.25`) and evaluated on held-out `test` (`n = 24`).
- **Generated visual artifacts**: [`results/benchmark_cost_service.png`](results/benchmark_cost_service.png) · [`results/benchmark_risk_coverage.png`](results/benchmark_risk_coverage.png) · [`results/benchmark_risk_escalation.png`](results/benchmark_risk_escalation.png) · [`results/pareto_front.png`](results/pareto_front.png) · [`results/pareto_sensitivity.png`](results/pareto_sensitivity.png) · [`results/parser_calibration.png`](results/parser_calibration.png).

<details>
<summary><strong>Multi-network & simultaneous disruptions (<code>results/benchmark_networks.csv</code>)</strong></summary>

<br>

| Case | Stores | Vehicles | Extra Blocked | Plans | Gate Outcome | Selected Plan | Mean Cost | Service | CVaR95 (h) | Shortfall Prob |
|---|---:|---:|---:|---:|---|---|---:|---:|---:|---:|
| `small` | 3 | 2 | 0 | 14 | `auto_approve` | `reroute_B_V2` | 643.91 | 0.930 | 1.641 | 0.493 |
| `medium` | 6 | 4 | 0 | 18 | `auto_approve` | `reroute_B_V4` | 1213.71 | 0.945 | 1.274 | 0.427 |
| `large` | 10 | 6 | 0 | 22 | `auto_approve` | `reroute_S2_V4` | 1601.38 | 0.952 | 2.109 | 0.400 |
| `small_simultaneous_2edges` | 3 | 2 | 1 | 14 | `auto_approve` | `solver_ortools` | 706.07 | 0.930 | 3.098 | 0.493 |
| `medium_simultaneous_2edges` | 6 | 4 | 2 | 18 | `auto_approve` | `backup_B` | 1511.63 | 0.933 | 1.087 | 0.440 |

</details>

## Mathematical Model & Validation

Full sets, indices, decision variables, objective terms, constraints, weight derivation, and simulation validation invariants are documented in [`docs/math_model_and_validation.md`](docs/math_model_and_validation.md).

Post-constraint tie-breaking score (never overrides the Risk Gate):

```math
\mathrm{score}(p) = \mathbb{E}[\mathrm{cost}(p)] + 25 \cdot \mathrm{CVaR}_{0.95}(\mathrm{delay}(p)) + 200 \cdot P(\mathrm{delay}(p) > 5\text{h})
```

Default chance constraint: `P(service_level < 0.95) <= 0.50` (calibrated for zero safety stock; pass `RiskBudget(max_service_shortfall_prob=0.05)` when safety stock is buffered). Mandatory escalation to `human_review` triggers whenever the disruption type is `unknown` or the affected node cannot be identified from the message.

## Quickstart

```bash
python -m pip install -e ".[dev,solver]"

# Run FA / EN demos (500 reps, seed 42)
python -m disruption_lab.cli demo --message-file examples/message_fa.txt --network examples/network.json --reps 500 --seed 42
python -m disruption_lab.cli demo --message-file examples/message_en.txt --network examples/network.json --reps 500 --seed 42

# Evaluate parser, fit calibration, and run benchmark
python -m disruption_lab.cli parser-eval
python -m disruption_lab.cli calibrate
python -m disruption_lab.cli benchmark --scenarios 120 --reps 150 --seed 123
python -m disruption_lab.cli sensitivity --reps 500 --seed 42

# Tests and lint
python -m pytest -q
python -m ruff check src tests
python -m ruff format --check src tests
```

<details>
<summary><strong>Demo input / output & optional Streamlit UI</strong></summary>

<br>

**Input (`examples/message_en.txt`):**
> The route to store B is blocked for about six hours due to heavy traffic and the disruption is severe.

**Output (`examples/expected_demo_output.json`, 500 reps, seed 42):**
- Signal: `route_blockage`, node `B`, duration `6.0h`, severity `0.85`, confidence `0.644`.
- Plans evaluated: `14` (full-network recovery templates + `solver_ortools`).
- Pareto-optimal plans: `reroute_B_V2`, `backup_B`, `solver_ortools`.
- Gate outcome: `auto_approve`, selected `reroute_B_V2` (mean cost `634.9`, score `687.3`, CVaR95 `2.08h`, shortfall `0.444`).

**Optional interactive UI:**
```bash
python -m pip install -e ".[ui]"
streamlit run src/disruption_lab/streamlit_app.py
```
Supports custom network JSON uploads, interactive risk-budget sliders, plan comparison table, Pareto frontier chart, and Approve / Reject / Override actions logged to JSONL to feed back into duration priors.

</details>

## Repository Structure

```text
src/disruption_lab/   core pipeline: models, parser, calibration, scenarios,
                      planner, simulation, pareto, gate, replanning, feedback,
                      pipeline, benchmark, cli, optional streamlit_app
tests/                unit, integration & audit regression tests
examples/             network.json, FA/EN messages, expected_demo_output.json
data/                 template 120-row dataset + out-of-template 40-row OOD set
docs/                 architecture, math_model_and_validation, methods,
                      benchmark-protocol, limitations, study-roadmap-fa, assets/
results/              regenerated benchmark CSVs/JSON/MD & charts
.github/workflows/    CI (installs .[dev,solver], runs ruff + pytest)
```

Additional docs: [`docs/architecture.md`](docs/architecture.md) · [`docs/benchmark-protocol.md`](docs/benchmark-protocol.md) · [`docs/methods.md`](docs/methods.md) · [`docs/limitations.md`](docs/limitations.md) · [`data/README.md`](data/README.md).

## Limitations

Synthetic data and example-network parameters are used throughout; no industrial validation has been performed. The OOD dataset is synthetic handwritten rather than live operator logs, the rule parser has keyword coverage limits, and linear scalarization weights are documented reference defaults configurable via `SelectionWeights`.
