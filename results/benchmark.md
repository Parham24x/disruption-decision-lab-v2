# Benchmark report (synthetic)

All data in this benchmark is synthetic. No live LLM/Jev model was used.

- Scenarios: 120 episodes across master seeds [123, 124, 125] (episodes per seed: [40, 40, 40])
- Decision replications per plan: 150; evaluation replications also 150 on separate draws.
- `heuristic_only` baseline is parser-independent (static network dispatch).
- Default risk gate enforces the project design-default chance constraint `P(service_level < 0.95) <= 0.10` (not pre-registered; strict values like `0.05` remain caller-configurable) before auto-approval. The planner sizes quantities with a safety factor derived from this epsilon (and demand-surge adjustments when `DEMAND_SURGE` is detected).
- Operational safety metrics separate **conditional unsafe rate on auto-approved episodes** (`unsafe_auto / n_auto_approved`) from global `unsafe_auto / N` and from `escalation` (`n_escalated / N`), which represents unmodeled human decision & latency risk. A policy breach on held-out draws is `tail_risk > 0.25` OR `service_level < 0.80` OR `P(SL<0.95) > 0.10` OR `CVaR95_delay > 5.0h`.
- `deterministic_opt_only` uses full deterministic point-estimate cost (mean travel, loading, return legs, departure wait offset, split cost, and deadline delay) with zero stochastic variance.
- Human-review assumption: On human_review/block the full-system arm counts an escalation and executes the gate-selected least-bad plan for cost accounting; no real human was involved.

## Headline results by arm

| arm | mean cost | 95% CI | service | CVaR95 delay | regret | unsafe\|auto | global unsafe (/N) | escalation (unmodeled) |
|---|---:|---|---:|---:|---:|---:|---:|---:|
| heuristic_only | 702.2 | [651.5, 756.4] | 0.933 | 2.50 | 193.2 | 1.000 (120/120) | 1.000 | 0.000 |
| parser_heuristic | 1162.1 | [981.8, 1343.2] | 0.994 | 5.91 | 653.1 | 0.358 (43/120) | 0.358 | 0.000 |
| deterministic_opt_only | 540.8 | [488.9, 598.1] | 0.995 | 2.59 | 31.8 | 0.150 (18/120) | 0.150 | 0.000 |
| parser_sim_no_gate | 574.9 | [526.9, 628.7] | 0.987 | 2.20 | 65.9 | 0.275 (33/120) | 0.275 | 0.000 |
| parser_opt_sim_no_gate | 504.5 | [453.4, 561.1] | 0.993 | 2.17 | -4.5 | 0.167 (20/120) | 0.167 | 0.000 |
| full_system_gate | 506.2 | [455.7, 562.1] | 0.992 | 2.15 | -2.8 | 0.012 (1/86) | 0.008 | 0.283 |
| oracle_upper_bound | 509.0 | [458.8, 563.2] | 0.992 | 2.06 | 0.0 | 0.133 (16/120) | 0.133 | 0.000 |

## Risk-coverage / selective-prediction curve

| min_conf | max_tail | max_shortfall | automation | selective err | global unsafe |
|---:|---:|---:|---:|---:|---:|
| 0.90 | 0.05 | 0.05 | 0.000 | 0.000 | 0.000 |
| 0.80 | 0.15 | 0.05 | 0.000 | 0.000 | 0.000 |
| 0.70 | 0.25 | 0.05 | 0.117 | 0.000 | 0.000 |
| 0.60 | 0.25 | 0.10 | 0.658 | 0.013 | 0.008 |
| 0.55 | 0.25 | 0.20 | 0.817 | 0.051 | 0.042 |
| 0.45 | 0.35 | 0.35 | 0.825 | 0.061 | 0.050 |
| 0.35 | 0.50 | 0.60 | 0.892 | 0.084 | 0.075 |
| 0.20 | 0.80 | 1.00 | 0.892 | 0.084 | 0.075 |
| 0.00 | 1.00 | 1.00 | 0.892 | 0.084 | 0.075 |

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

- Delay-penalty factor mean full-system cost: {'x0.5': 430.64, 'x1': 524.32, 'x2': 711.68}
- Tail-risk threshold auto-approve rates: {'0.15': {'auto_approve_rate': 0.7667, 'n': 30}, '0.25': {'auto_approve_rate': 0.7667, 'n': 30}, '0.35': {'auto_approve_rate': 0.7667, 'n': 30}}

## Human-error sensitivity on escalated episodes (`full_system_gate`)

Escalated episodes represent **unmodeled human decision & latency risk** (do not treat escalated cases as automatically safe).

| assumed human error rate | expected unsafe escalated | total system unsafe (/N) |
|---:|---:|---:|
| 0% | 0.00 | 0.008 |
| 5% | 1.70 | 0.022 |
| 10% | 3.40 | 0.037 |
