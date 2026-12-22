# Selection Score Weight Sensitivity Analysis

`selection_score = mean_cost + w_cvar * cvar95_delay_hours + w_tail * tail_risk_probability`

Canonical demo setup: `message_en.txt` on `network.json` (`reps=500`, `seed=42`).

Default repository weights are **`w_cvar = 25`**, **`w_tail = 200`**. Note that this is a **linear scalarization** applied only *after* hard risk-budget constraints (and not a replacement for exploring the full non-convex Pareto front).

- Evaluated plans: 14 (Pareto-optimal candidates: 3)
- Pareto-optimal plan IDs: **reroute_B_V2, backup_B, solver_ortools**
- Gate outcome: `auto_approve`, selected plan: **`reroute_B_V2`**
- Default weights winner: **`reroute_B_V2`** (score 687.31, mean cost 634.91, CVaR95 2.08h)
- Distinct winning plans across grid: **reroute_B_V2**

| w_cvar | w_tail | selected_plan | score | mean_cost | cvar95_h | tail_risk | service |
|---:|---:|---|---:|---:|---:|---:|---:|
| 0 | 0 | `reroute_B_V2` | 634.9 | 634.9 | 2.08 | 0.002 | 0.939 |
| 25 | 0 | `reroute_B_V2` | 686.9 | 634.9 | 2.08 | 0.002 | 0.939 |
| 100 | 0 | `reroute_B_V2` | 842.9 | 634.9 | 2.08 | 0.002 | 0.939 |
| 200 | 0 | `reroute_B_V2` | 1050.8 | 634.9 | 2.08 | 0.002 | 0.939 |
| 0 | 200 | `reroute_B_V2` | 635.3 | 634.9 | 2.08 | 0.002 | 0.939 |
| 25 | 200 | `reroute_B_V2` (default) | 687.3 | 634.9 | 2.08 | 0.002 | 0.939 |
| 100 | 200 | `reroute_B_V2` | 843.3 | 634.9 | 2.08 | 0.002 | 0.939 |
| 200 | 200 | `reroute_B_V2` | 1051.2 | 634.9 | 2.08 | 0.002 | 0.939 |
| 0 | 800 | `reroute_B_V2` | 636.5 | 634.9 | 2.08 | 0.002 | 0.939 |
| 25 | 800 | `reroute_B_V2` | 688.5 | 634.9 | 2.08 | 0.002 | 0.939 |
| 100 | 800 | `reroute_B_V2` | 844.5 | 634.9 | 2.08 | 0.002 | 0.939 |
| 200 | 800 | `reroute_B_V2` | 1052.4 | 634.9 | 2.08 | 0.002 | 0.939 |
