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
  <img src="https://img.shields.io/badge/PuLP-%3E%3D2.8%2C%3C3-5A67D8?style=flat-square" alt="PuLP" />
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


![Workflow](docs/assets/workflow.svg)

## Problem

Unstructured Persian and English operational messages — such as blocked routes, flat tires, flooding, demand surges, or supplier delays — must be converted rapidly into actionable recovery plans. Executing heuristic or deterministic plans blindly exposes logistics networks to severe tail delays, unmet demand, and parser misclassifications.

## Hypothesis

Pairing a bilingual probabilistic parser (with negation/resolution awareness and explicit `edge`/`vehicle` extraction) with correlated stochastic discrete-event simulation, a VRPTW-style time- and capacity-aware planner, exact `CVaR95` tail-risk evaluation, chance constraints, and a deterministic **Risk Gate** achieves **selective, auditable automation** while eliminating unsafe auto-execution when uncertainty is high.

## How It Works

1. **Operator Message (`FA` / `EN`)** — Ingests unstructured Persian or English disruption reports alongside a logistics network topology JSON (`nodes`, `edges`, `capacities`, `vehicles`).
2. **Probabilistic Parser** — Applies bilingual lexicon matching, negation/resolution awareness, clause-splitting compound detection, and explicit edge/vehicle ID (including ordinals) extraction behind a pluggable `MessageParser` protocol. Temperature scaling (`T = 0.75`) is fitted and evaluated separately via `calibrate` (not applied inside `parse_message()`).
3. **Scenario Generator** — Samples correlated disruption uncertainty using a shared latent factor (`z ~ N(0, 1)`), common random numbers (CRN), split decision/evaluation seeds (zero leakage), backup delays/unavailability, and secondary shocks.
4. **VRPTW-style Planner** — Generates surge-aware recovery templates (reroute, backup, defer) while excluding known broken vehicles, and optimizes time- and capacity-aware routes with fallback chain **`OR-Tools` → `PuLP` → `Greedy`**.
5. **SimPy Simulation** — Evaluates every candidate plan with discrete-event dynamics including return legs, per-trip vehicle capacity, backup callouts, secondary disruptions, and exact **`CVaR95`** over the worst `ceil(0.05n)` outcomes.
6. **5-Objective Pareto Front + Deterministic Risk Gate** — Computes the non-dominated trade-off frontier (`cost`, `delay`, `CVaR95`, `service level`, `shortfall`), then enforces budget, feasibility, and chance constraints (`P(SL < 0.95) <= 0.10`), routing `unknown` types, compound alerts, or missing nodes specifically to `HUMAN_REVIEW` (never `AUTO_APPROVE`), preferring healthy-vehicle plans, and outputting `AUTO_APPROVE` / `HUMAN_REVIEW` / `BLOCK`.
7. **Replan / Feedback Loop** — Tracks in-transit state, supports human approve/reject/override actions via CLI or Streamlit UI, writes JSONL audit traces, and updates duration priors over time.

## Key Results

All figures below come directly from `results/benchmark.json` (regenerated synthetic benchmark after metric & baseline fixes: **120 episodes** across 3 master seeds `[123, 124, 125]`, **150 decision & 150 evaluation replications** on separate seeds, `ortools` solver active, parser-independent `heuristic_only` baseline, no live LLM/Jev model used).

| Arm | Mean Cost | 95% CI | Service | CVaR95 Delay (h) | Regret | Unsafe\|Auto | Global Unsafe (/N) | Escalation (unmodeled) |
|---|---:|---|---:|---:|---:|---:|---:|---:|
| `heuristic_only` | 702.2 | [651.5, 756.4] | 0.933 | 2.50 | 193.2 | 1.000 (120/120) | 1.000 | 0.000 |
| `parser_heuristic` | 1162.1 | [981.8, 1343.2] | 0.994 | 5.91 | 653.1 | 0.358 (43/120) | 0.358 | 0.000 |
| `deterministic_opt_only` | 540.8 | [488.9, 598.1] | 0.995 | 2.59 | 31.8 | 0.150 (18/120) | 0.150 | 0.000 |
| `parser_sim_no_gate` | 574.9 | [526.9, 628.7] | 0.987 | 2.20 | 65.9 | 0.275 (33/120) | 0.275 | 0.000 |
| `parser_opt_sim_no_gate` | 504.5 | [453.4, 561.1] | 0.993 | 2.17 | -4.5 | 0.167 (20/120) | 0.167 | 0.000 |
| **`full_system_gate`** | **506.2** | **[455.7, 562.1]** | **0.992** | **2.15** | **-2.8** | **0.012 (1/86)** | **0.008** | **0.283** |
| `oracle_upper_bound` | 509.0 | [458.8, 563.2] | 0.992 | 2.06 | 0.0 | 0.133 (16/120) | 0.133 | 0.000 |

- **Metric definitions**: `Unsafe|Auto` is the **conditional** policy breach rate on auto-approved episodes only (`unsafe_auto / n_auto_approved`), separated from `Global Unsafe (/N)` (`unsafe_auto / N`) and from `Escalation` (`n_escalated / N`), which represents **unmodeled human decision & latency risk** (total system unsafe rate under hypothetical human error rates of 0% / 5% / 10% on the 34 escalated episodes is `0.008` / `0.022` / `0.037`). Policy breaches on held-out draws are `tail_risk > 0.25`, `service < 0.80`, `P(SL < 0.95) > 0.10`, or `CVaR95 > 5.0h`.
- **Default threshold & scope**: `max_service_shortfall_prob = 0.10` is a **project design default (not pre-registered)** standardized across code and UI (earlier prototypes used `0.05` strict and v2 briefly used `0.50` for zero-safety-stock nominal dispatch; callers can pass `0.05` explicitly). Planned quantities apply both epsilon-derived safety sizing and `DEMAND_SURGE` multipliers. All data is **synthetic**, and the default parser is offline rule-based (a pluggable `MessageParser` protocol lets an LLM adapter drop in without modifying downstream code). On this benchmark `full_system_gate` auto-approves 71.7% (86/120) and escalates 28.3% (34/120), with conditional unsafe rate `0.012 (1/86)`.
- **Parser (held-out template test, `n = 24`)**: FA `0.833`, EN `0.833`, overall `0.833` (Brier `0.327`, duration MAE `1.000h`).
- **Parser (out-of-template synthetic OOD, `n = 40`)**: FA `0.800`, EN `0.950`, overall `0.875` (Brier `0.210`, duration MAE `0.469h`).
- **Calibration (no in-sample leakage)**: Temperature scaling fitted on `validation` (`n = 24`, `T = 0.75`) and evaluated on held-out `test` (`n = 24`).
- **Generated visual artifacts**: [`results/benchmark_cost_service.png`](results/benchmark_cost_service.png) · [`results/benchmark_risk_coverage.png`](results/benchmark_risk_coverage.png) · [`results/benchmark_risk_escalation.png`](results/benchmark_risk_escalation.png) · [`results/pareto_front.png`](results/pareto_front.png) · [`results/pareto_sensitivity.png`](results/pareto_sensitivity.png) · [`results/parser_calibration.png`](results/parser_calibration.png).

<details>
<summary><strong>Multi-network & simultaneous disruptions (<code>results/benchmark_networks.csv</code>)</strong></summary>

<br>

| Case | Stores | Vehicles | Extra Blocked | Plans | Gate Outcome | Selected Plan | Mean Cost | Service | CVaR95 (h) | Shortfall Prob |
|---|---:|---:|---:|---:|---|---|---:|---:|---:|---:|
| `small` | 3 | 2 | 0 | 14 | `auto_approve` | `reroute_B_V2` | 494.18 | 0.988 | 1.604 | 0.080 |
| `medium` | 6 | 4 | 0 | 18 | `auto_approve` | `reroute_B_V4` | 982.18 | 0.995 | 1.559 | 0.000 |
| `large` | 10 | 6 | 0 | 22 | `auto_approve` | `reroute_S2_V4` | 1197.99 | 0.995 | 0.539 | 0.013 |
| `small_simultaneous_2edges` | 3 | 2 | 1 | 14 | `auto_approve` | `reroute_B_V2` | 689.76 | 0.988 | 4.093 | 0.080 |
| `medium_simultaneous_2edges` | 6 | 4 | 2 | 18 | `auto_approve` | `backup_B` | 1292.15 | 0.982 | 1.490 | 0.093 |
Note: Mean Cost/Service/CVaR95/Shortfall columns report the best-scoring plan (`best_*` fields in `benchmark_networks.csv`); Selected Plan is the gate's choice — the two can differ.

</details>

## Mathematical Model & Validation

Full sets, indices, decision variables, objective terms, constraints, weight derivation, and simulation validation invariants are documented in [`docs/math_model_and_validation.md`](docs/math_model_and_validation.md).

Post-constraint tie-breaking score (never overrides the Risk Gate):

```math
\mathrm{score}(p) = \mathbb{E}[\mathrm{cost}(p)] + 25 \cdot \mathrm{CVaR}_{0.95}(\mathrm{delay}(p)) + 200 \cdot P(\mathrm{delay}(p) > 5\text{h})
```

Default chance constraint: `P(service_level < 0.95) <= 0.10` (project design default, not pre-registered; strict values such as `0.05` remain explicitly configurable via `RiskBudget`). Planned quantities include epsilon-derived safety sizing plus `DEMAND_SURGE` adjustments. Mandatory escalation to `human_review` triggers whenever the disruption type is `unknown`, the affected node cannot be identified, or a compound/multi-disruption alert is detected.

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
- Pareto-optimal plans: `reroute_B_V1`, `reroute_B_V2`, `backup_B`.
- Gate outcome: `auto_approve`, selected `reroute_B_V2` (mean cost `521.1`, score `569.9`, CVaR95 `1.93h`, shortfall `0.082`).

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
