# Limitations

- **Synthetic data only.** Parser messages, benchmark episodes and the
  example network are generated templates with arbitrary parameters. Nothing
  here is validated on a real company, warehouse or carrier.
- **No industrial validation.** Cost rates, penalties, deadlines and
  capacities in `examples/network.json` are illustrative, not calibrated.
- **Parser limitations.** The offline parser is keyword/pattern based: it
  handles the documented Persian/English forms, digits, word numbers,
  common Persian/English negations and Unicode word boundaries, but will
  still miss novel phrasings, sarcasm, nested negation and domain jargon.
  Ambiguous messages intentionally spread probability mass and lower
  confidence; `unknown` is a real outcome, not a failure to hide.
- **Simulation simplifications.** Deadhead return legs are modeled symmetrically, dock contention
  only while loading, backup vehicle abstracted to the largest fleet
  capacity, disruption effects encoded as documented rules rather than
  physical traffic models. `VEHICLE_BREAKDOWN` now delays only one selected
  vehicle, clocks use absolute time (`current_time_hours + env.now`), and
  zero-delivery failures report a non-zero delay so tail risk is not masked.
- **Pareto & scalarization limits.** `mark_pareto()` computes 5-objective
  dominance (`mean_cost`, `cvar95_delay_hours`, `tail_risk_probability`,
  `unmet_demand_units`, `service_level`) across evaluated plans regardless of
  hard risk constraints; a plan can be Pareto-optimal yet still fail the risk
  budget. Within the passing set, `selection_score = mean_cost + 25 * cvar95 +
  200 * tail_risk` is a **linear scalarization** with fixed illustrative
  weights — it cannot capture non-convex preferences or replace interactive
  inspection of the full Pareto frontier. See `results/pareto_sensitivity.md`
  and `results/pareto_sensitivity.png` for a weight-grid sensitivity check
  (regenerated directly from the canonical demo via
  `python -m disruption_lab.cli sensitivity --reps 500 --seed 42`, where
  `reroute_B_V2` wins consistently across the full grid with default score
  `569.86` and mean cost `521.13`).
- **Planner scope.** Full-delivery plans (baseline for unaffected stores +
  recovery policy for the disrupted store) for a small network (one depot,
  three stores, one hub). Larger networks need the solver path exercised at
  scale and multi-commodity constraints.
- **Chance constraint (design default, not pre-registered).** `RiskBudget.max_service_shortfall_prob` is standardized via `DEFAULT_MAX_SERVICE_SHORTFALL_PROB = 0.10` across all modules and UI (earlier prototypes used `0.05`, and v2 temporarily loosened the default to `0.50` for zero-safety-stock nominal dispatch). Planned quantities include an epsilon-derived safety factor (demand-noise sd ≈ 0.15, or explicit `safety_stock_fraction`) plus `DEMAND_SURGE` adjustments. Strict values such as `0.05` remain explicitly configurable by callers.
- **No real data or live LLM evaluated.** All datasets, messages, networks, and benchmarks are synthetic; the default parser is offline rule-based. A pluggable `MessageParser` protocol (`parser.py`) allows attaching an LLM adapter without modifying downstream optimization, simulation, or gate code, though no live LLM API has been benchmarked here.
- **Escalated human-review risk is unmodeled.** Escalated episodes (`human_review`/`block`) are NOT assumed safe. Benchmark reports separate conditional `unsafe_auto / n_auto_approved` from global `unsafe_auto / N` and publish a sensitivity table across hypothetical human error rates (0%, 5%, 10%).
- **Scenario travel-time variance.** `edge.travel_sd_hours` drives both the planner's uncertainty buffer and the scenario generator's per-edge multiplicative noise (coefficient = sd/mean, clamped), on top of a shared latent factor.
- **Calibration honesty.** Temperature/conformal helpers are simple
  fallbacks; they do not establish formal coverage guarantees without
  exchangeability, and the parser is labelled uncalibrated unless enough
  validation data is supplied.
- **Novelty limits.** This is a research proof-of-concept scaffold. It makes
  no world-first novelty claim, no live LLM/Jev performance claim (no key
  was used or recorded), and no claim that synthetic benchmark results
  generalise to a real operation.
- **AI-assisted scaffold.** The codebase was drafted with AI assistance from
  the written specification; the student/user should review, understand and
  be able to explain every module before presenting it as their own work.
