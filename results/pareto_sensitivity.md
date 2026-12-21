# Selection Score Weight Sensitivity Analysis

`selection_score = mean_cost + w_cvar * cvar95_delay_hours + w_tail * tail_risk_probability`

Default repository weights are **`w_cvar = 25`**, **`w_tail = 200`**. Note that this is a **linear scalarization** applied only *after* hard risk-budget constraints (and not a replacement for exploring the full non-convex Pareto front).

- Evaluated plans: 14 (Pareto-optimal candidates: 4)
- Distinct winning plans across grid: **wait_B_V2, reroute_B_V1**

| w_cvar | w_tail | selected_plan | score | mean_cost | cvar95_h | tail_risk | service |
|---:|---:|---|---:|---:|---:|---:|---:|
| 0 | 0 | `wait_B_V2` | 374.4 | 374.4 | 1.10 | 0.000 | 0.970 |
| 25 | 0 | `reroute_B_V1` | 376.6 | 376.6 | 0.00 | 0.000 | 0.970 |
| 100 | 0 | `reroute_B_V1` | 376.6 | 376.6 | 0.00 | 0.000 | 0.970 |
| 200 | 0 | `reroute_B_V1` | 376.6 | 376.6 | 0.00 | 0.000 | 0.970 |
| 0 | 200 | `wait_B_V2` | 374.4 | 374.4 | 1.10 | 0.000 | 0.970 |
| 25 | 200 | `reroute_B_V1` (default) | 376.6 | 376.6 | 0.00 | 0.000 | 0.970 |
| 100 | 200 | `reroute_B_V1` | 376.6 | 376.6 | 0.00 | 0.000 | 0.970 |
| 200 | 200 | `reroute_B_V1` | 376.6 | 376.6 | 0.00 | 0.000 | 0.970 |
| 0 | 800 | `wait_B_V2` | 374.4 | 374.4 | 1.10 | 0.000 | 0.970 |
| 25 | 800 | `reroute_B_V1` | 376.6 | 376.6 | 0.00 | 0.000 | 0.970 |
| 100 | 800 | `reroute_B_V1` | 376.6 | 376.6 | 0.00 | 0.000 | 0.970 |
| 200 | 800 | `reroute_B_V1` | 376.6 | 376.6 | 0.00 | 0.000 | 0.970 |
