# Benchmark report (synthetic)

All data in this benchmark is synthetic. No live LLM/Jev model was used.

- Scenarios: 120 episodes across master seeds [123, 124, 125] (episodes per seed: [40, 40, 40])
- Decision replications per plan: 150; evaluation replications also 150 on separate draws.
- `heuristic_only` baseline is parser-independent (static network dispatch).
- Default risk gate enforces the pre-registered chance constraint `P(service_level < 0.95) <= 0.10` before auto-approval. The planner sizes quantities with a safety factor derived from this epsilon (and the demand noise), so the constraint is satisfiable by construction.
- Operational safety metric (`unsafe auto` / `selective err`) measures policy breaches on held-out draws: `tail_risk > 0.25` OR `service_level < 0.80` OR `P(SL<0.95) > 0.10` OR `CVaR95_delay > 5.0h`.
- `deterministic_opt_only` uses full deterministic point-estimate cost (mean travel, loading, return legs, departure wait offset, split cost, and deadline delay) with zero stochastic variance.
- Human-review assumption: On human_review/block the full-system arm counts an escalation and executes the gate-selected least-bad plan for cost accounting; no real human was involved.

## Headline results by arm

| arm | mean cost | 95% CI | service | CVaR95 delay | regret | unsafe auto | escalation |
|---|---:|---|---:|---:|---:|---:|---:|
| heuristic_only | 702.2 | [651.5, 756.4] | 0.933 | 2.50 | 176.8 | 1.000 | 0.000 |
| parser_heuristic | 1195.6 | [1018.4, 1370.9] | 0.986 | 6.01 | 670.2 | 0.475 | 0.000 |
| deterministic_opt_only | 557.5 | [506.2, 613.2] | 0.986 | 2.58 | 32.2 | 0.292 | 0.000 |
| parser_sim_no_gate | 596.6 | [550.7, 647.3] | 0.979 | 2.18 | 71.3 | 0.392 | 0.000 |
| parser_opt_sim_no_gate | 527.8 | [478.8, 582.5] | 0.985 | 2.17 | 2.4 | 0.283 | 0.000 |
| full_system_gate | 529.5 | [480.3, 584.0] | 0.985 | 2.15 | 4.1 | 0.008 | 0.358 |
| oracle_upper_bound | 525.4 | [477.6, 577.6] | 0.983 | 2.03 | 0.0 | 0.275 | 0.000 |

## Risk-coverage / selective-prediction curve

| min_conf | max_tail | max_shortfall | automation | selective err | global unsafe |
|---:|---:|---:|---:|---:|---:|
| 0.90 | 0.05 | 0.05 | 0.000 | 0.000 | 0.000 |
| 0.80 | 0.15 | 0.05 | 0.000 | 0.000 | 0.000 |
| 0.70 | 0.25 | 0.05 | 0.117 | 0.000 | 0.000 |
| 0.60 | 0.25 | 0.10 | 0.583 | 0.014 | 0.008 |
| 0.55 | 0.25 | 0.20 | 0.750 | 0.067 | 0.050 |
| 0.45 | 0.35 | 0.35 | 0.767 | 0.087 | 0.067 |
| 0.35 | 0.50 | 0.60 | 0.892 | 0.215 | 0.192 |
| 0.20 | 0.80 | 1.00 | 0.892 | 0.215 | 0.192 |
| 0.00 | 1.00 | 1.00 | 0.892 | 0.215 | 0.192 |

## Multi-network & simultaneous-disruption suite

| case | stores | vehicles | extra blocked | gate | best cost | service | CVaR95 (h) |
|---|---:|---:|---:|---|---:|---:|---:|
| small | 3 | 2 | 0 | auto_approve | 494.2 | 0.988 | 1.60 |
| medium | 6 | 4 | 0 | auto_approve | 982.2 | 0.995 | 1.56 |
| large | 10 | 6 | 0 | auto_approve | 1198.0 | 0.995 | 0.54 |
| small_simultaneous_2edges | 3 | 2 | 1 | auto_approve | 689.8 | 0.988 | 4.09 |
| medium_simultaneous_2edges | 6 | 4 | 2 | auto_approve | 1292.2 | 0.982 | 1.49 |

## Parser metrics (held-out test & out-of-template OOD)

- fa_test: n=12, accuracy=0.833, Brier=0.334, ECE=0.184, duration MAE=1.250h
- en_test: n=12, accuracy=0.833, Brier=0.319, ECE=0.162, duration MAE=0.750h
- overall_test: n=24, accuracy=0.833, Brier=0.327, ECE=0.173, duration MAE=1.000h
- ood_fa: n=20, accuracy=0.800, Brier=0.295, ECE=0.224, duration MAE=0.800h
- ood_en: n=20, accuracy=0.950, Brier=0.125, ECE=0.281, duration MAE=0.176h
- ood_overall: n=40, accuracy=0.875, Brier=0.210, ECE=0.253, duration MAE=0.469h

## Sensitivity (subset of episodes)

- Delay-penalty factor mean full-system cost: {'x0.5': 440.8, 'x1': 544.81, 'x2': 752.85}
- Tail-risk threshold auto-approve rates: {'0.15': {'auto_approve_rate': 0.7, 'n': 30}, '0.25': {'auto_approve_rate': 0.7, 'n': 30}, '0.35': {'auto_approve_rate': 0.7, 'n': 30}}
