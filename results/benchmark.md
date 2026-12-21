# Benchmark report (synthetic)

All data in this benchmark is synthetic. No live LLM/Jev model was used.

- Scenarios: 200 episodes across master seeds [123, 124, 125] (episodes per seed: [67, 67, 66])
- Decision replications per plan: 300; evaluation replications also 300 on separate draws.
- Human-review assumption: On human_review/block the full-system arm counts an escalation and executes the gate-selected least-bad plan for cost accounting; no real human was involved.
- Limitations: synthetic scenarios and arbitrary example-network parameters; no industrial validation; results do not generalise to a real company. Thresholds are spec defaults, not tuned on these test scenarios (see docs/benchmark-protocol.md).

## Headline results by arm

| arm | mean cost | 95% CI | service | CVaR95 delay | regret | unsafe auto | escalation |
|---|---:|---|---:|---:|---:|---:|---:|
| heuristic_only | 1992.7 | [1942.3, 2042.0] | 0.311 | 4.29 | 1414.7 | 1.000 | 0.000 |
| parser_heuristic | 1981.8 | [1932.3, 2031.9] | 0.311 | 3.50 | 1403.8 | 1.000 | 0.000 |
| deterministic_opt_only | 1993.3 | [1943.5, 2042.8] | 0.311 | 4.30 | 1415.2 | 1.000 | 0.000 |
| parser_sim_no_gate | 1842.7 | [1814.2, 1870.3] | 0.311 | 1.13 | 1264.7 | 1.000 | 0.000 |
| parser_opt_sim_no_gate | 578.0 | [549.5, 606.7] | 0.932 | 1.36 | 0.0 | 1.000 | 0.000 |
| full_system_gate | 578.0 | [549.5, 606.7] | 0.932 | 1.36 | 0.0 | 0.000 | 1.000 |
| oracle_upper_bound | 578.0 | [549.5, 606.7] | 0.932 | 1.36 | 0.0 | 1.000 | 0.000 |

## Parser metrics (held-out test split)

- fa_test: n=12, accuracy=0.833, Brier=0.322, ECE=0.167, duration MAE=1.250h
- en_test: n=12, accuracy=0.833, Brier=0.319, ECE=0.162, duration MAE=0.750h
- overall_test: n=24, accuracy=0.833, Brier=0.321, ECE=0.165, duration MAE=1.000h

## Sensitivity (subset of episodes)

- Delay-penalty factor mean full-system cost: {'x0.5': 434.46, 'x1': 569.12, 'x2': 838.45}
- Tail-risk threshold auto-approve rates: {'0.15': {'auto_approve_rate': 0.0, 'n': 30}, '0.25': {'auto_approve_rate': 0.0, 'n': 30}, '0.35': {'auto_approve_rate': 0.0, 'n': 30}}
