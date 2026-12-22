# Benchmark report (synthetic)

All data in this benchmark is synthetic. No live LLM/Jev model was used.

- Scenarios: 120 episodes across master seeds [123, 124, 125] (episodes per seed: [40, 40, 40])
- Decision replications per plan: 150; evaluation replications also 150 on separate draws.
- `heuristic_only` baseline is parser-independent (static network dispatch).
- Default risk gate enforces `P(service_level < 0.95) <= 0.50` before auto-approval (calibrated for nominal dispatch with `safety_stock_fraction = 0.0`, where baseline demand noise alone gives `P(SL < 0.95) ~= 0.40` even with zero disruption; pass `RiskBudget(max_service_shortfall_prob=0.05)` when safety stock is buffered).
- Operational safety metric (`unsafe auto` / `selective err`) measures true severe-risk breaches: `tail_risk > 0.25` OR `service_level < 0.80` OR `CVaR95_delay > 5.0h` (evaluated on held-out evaluation draws for the risk-coverage curve).
- `deterministic_opt_only` uses full deterministic point-estimate cost (mean travel, loading, return legs, departure wait offset, split cost, and deadline delay) with zero stochastic variance.
- Human-review assumption: On human_review/block the full-system arm counts an escalation and executes the gate-selected least-bad plan for cost accounting; no real human was involved.

## Headline results by arm

| arm | mean cost | 95% CI | service | CVaR95 delay | regret | unsafe auto | escalation |
|---|---:|---|---:|---:|---:|---:|---:|
| heuristic_only | 698.9 | [648.3, 752.9] | 0.933 | 2.38 | 51.4 | 0.217 | 0.000 |
| parser_heuristic | 1271.8 | [1104.2, 1436.3] | 0.933 | 5.76 | 624.2 | 0.367 | 0.000 |
| deterministic_opt_only | 741.9 | [696.4, 790.8] | 0.933 | 3.13 | 94.4 | 0.217 | 0.000 |
| parser_sim_no_gate | 751.4 | [694.3, 808.4] | 0.932 | 2.59 | 103.9 | 0.183 | 0.000 |
| parser_opt_sim_no_gate | 665.2 | [615.6, 719.2] | 0.933 | 2.01 | 17.6 | 0.175 | 0.000 |
| full_system_gate | 665.2 | [615.6, 719.2] | 0.933 | 2.01 | 17.6 | 0.000 | 0.450 |
| oracle_upper_bound | 647.5 | [603.5, 695.7] | 0.932 | 1.82 | 0.0 | 0.167 | 0.000 |

## Risk-coverage / selective-prediction curve

| min_conf | max_tail | max_shortfall | automation | selective err | global unsafe |
|---:|---:|---:|---:|---:|---:|
| 0.90 | 0.05 | 0.05 | 0.000 | 0.000 | 0.000 |
| 0.80 | 0.15 | 0.05 | 0.000 | 0.000 | 0.000 |
| 0.70 | 0.25 | 0.05 | 0.000 | 0.000 | 0.000 |
| 0.60 | 0.25 | 0.10 | 0.000 | 0.000 | 0.000 |
| 0.55 | 0.25 | 0.20 | 0.000 | 0.000 | 0.000 |
| 0.45 | 0.35 | 0.35 | 0.008 | 0.000 | 0.000 |
| 0.35 | 0.50 | 0.60 | 0.575 | 0.000 | 0.000 |
| 0.20 | 0.80 | 1.00 | 0.575 | 0.000 | 0.000 |
| 0.00 | 1.00 | 1.00 | 0.575 | 0.000 | 0.000 |

## Multi-network & simultaneous-disruption suite

| case | stores | vehicles | extra blocked | gate | best cost | service | CVaR95 (h) |
|---|---:|---:|---:|---|---:|---:|---:|
| small | 3 | 2 | 0 | auto_approve | 643.9 | 0.930 | 1.64 |
| medium | 6 | 4 | 0 | auto_approve | 1213.7 | 0.945 | 1.27 |
| large | 10 | 6 | 0 | auto_approve | 1601.4 | 0.952 | 2.11 |
| small_simultaneous_2edges | 3 | 2 | 1 | auto_approve | 706.1 | 0.930 | 3.10 |
| medium_simultaneous_2edges | 6 | 4 | 2 | auto_approve | 1511.6 | 0.933 | 1.09 |

## Parser metrics (held-out test & out-of-template OOD)

- fa_test: n=12, accuracy=0.833, Brier=0.334, ECE=0.184, duration MAE=1.250h
- en_test: n=12, accuracy=0.833, Brier=0.319, ECE=0.162, duration MAE=0.750h
- overall_test: n=24, accuracy=0.833, Brier=0.327, ECE=0.173, duration MAE=1.000h
- ood_fa: n=20, accuracy=0.800, Brier=0.295, ECE=0.224, duration MAE=0.800h
- ood_en: n=20, accuracy=0.950, Brier=0.125, ECE=0.281, duration MAE=0.176h
- ood_overall: n=40, accuracy=0.875, Brier=0.210, ECE=0.253, duration MAE=0.469h

## Sensitivity (subset of episodes)

- Delay-penalty factor mean full-system cost: {'x0.5': 504.5, 'x1': 670.5, 'x2': 1002.5}
- Tail-risk threshold auto-approve rates: {'0.15': {'auto_approve_rate': 0.4667, 'n': 30}, '0.25': {'auto_approve_rate': 0.4667, 'n': 30}, '0.35': {'auto_approve_rate': 0.4667, 'n': 30}}
