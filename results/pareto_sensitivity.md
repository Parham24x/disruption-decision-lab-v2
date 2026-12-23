# Selection Score Weight Sensitivity Analysis

`selection_score = mean_cost + w_cvar * cvar95_delay_hours + w_tail * tail_risk_probability`

Canonical demo setup: `message_en.txt` on `network.json` (`reps=500`, `seed=42`).

Default repository weights are **`w_cvar = 25`**, **`w_tail = 200`**. Note that this is a **linear scalarization** applied only *after* hard risk-budget constraints (and not a replacement for exploring the full non-convex Pareto front).

- Evaluated plans: 14 (Pareto-optimal candidates: 3)
- Pareto-optimal plan IDs: **reroute_B_V1, reroute_B_V2, backup_B**
- Gate outcome: `auto_approve`, selected plan: **`reroute_B_V2`**
- Default weights winner: **`reroute_B_V2`** (score 569.86, mean cost 521.13, CVaR95 1.93h)
- Distinct winning plans across grid: **reroute_B_V2**

| w_cvar | w_tail | selected_plan | score | mean_cost | cvar95_h | tail_risk | service |
|---:|---:|---|---:|---:|---:|---:|---:|
| 0 | 0 | `reroute_B_V2` | 521.1 | 521.1 | 1.93 | 0.002 | 0.988 |
| 25 | 0 | `reroute_B_V2` | 569.5 | 521.1 | 1.93 | 0.002 | 0.988 |
| 100 | 0 | `reroute_B_V2` | 714.5 | 521.1 | 1.93 | 0.002 | 0.988 |
| 200 | 0 | `reroute_B_V2` | 907.8 | 521.1 | 1.93 | 0.002 | 0.988 |
| 0 | 200 | `reroute_B_V2` | 521.5 | 521.1 | 1.93 | 0.002 | 0.988 |
| 25 | 200 | `reroute_B_V2` (default) | 569.9 | 521.1 | 1.93 | 0.002 | 0.988 |
| 100 | 200 | `reroute_B_V2` | 714.9 | 521.1 | 1.93 | 0.002 | 0.988 |
| 200 | 200 | `reroute_B_V2` | 908.2 | 521.1 | 1.93 | 0.002 | 0.988 |
| 0 | 800 | `reroute_B_V2` | 522.7 | 521.1 | 1.93 | 0.002 | 0.988 |
| 25 | 800 | `reroute_B_V2` | 571.1 | 521.1 | 1.93 | 0.002 | 0.988 |
| 100 | 800 | `reroute_B_V2` | 716.1 | 521.1 | 1.93 | 0.002 | 0.988 |
| 200 | 800 | `reroute_B_V2` | 909.4 | 521.1 | 1.93 | 0.002 | 0.988 |
