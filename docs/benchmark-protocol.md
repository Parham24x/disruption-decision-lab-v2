# Benchmark protocol

- **Data:** fully synthetic. Example network from `examples/network.json`;
  disruption episodes generated with seeded RNG (type weights
  route 0.35 / vehicle 0.20 / demand 0.15 / supplier 0.20 / none 0.10,
  stores cycled A/B/C, languages alternating fa/en).
- **Size:** 200 episodes distributed over 3 independent master seeds
  (`--seed`, `seed+1`, `seed+2`); 300 decision replications per plan and 300
  evaluation replications on separate draws.
- **Parser:** held-out `test` split of `data/parser_messages_fa_en.csv`
  reported separately for Persian and English; calibration charts use all
  rows.
- **Arms:** heuristic only; parser + heuristic; deterministic optimization
  only; parser + simulation (no gate); parser + optimization + simulation
  (no gate); full system with risk gate; oracle (upper-bound reference).
- **Human-review assumption:** on `human_review` the gate arm counts an
  escalation and executes the gate-selected plan for cost accounting. No real
  human participated.
- **Live models:** none used. No LLM/Jev/API key was supplied or called.
- **Thresholds:** spec defaults only. They were not tuned on the test
  scenarios; sensitivity to delay penalty (x0.5/x1/x2) and tail-risk
  threshold (0.15/0.25/0.35) is reported on a 30-episode subset.
- **Outputs:** `results/benchmark_summary.csv`, `benchmark_scenarios.csv`,
  `benchmark.json`, `benchmark.md`, `benchmark_cost_service.png`,
  `benchmark_risk_escalation.png`, `parser_calibration.png` — all generated
  by `python -m disruption_lab.cli benchmark`.
