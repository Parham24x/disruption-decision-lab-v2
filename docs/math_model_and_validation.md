# Mathematical Model, Weight Derivation, and Simulation Validation

This document formalizes the optimization, risk-gating, and discrete-event simulation model in **Disruption Decision Lab v2** (using GitHub-safe `math` fenced blocks).

## 1. Sets and Indices

```math
N = N_D \cup N_H \cup N_S   \quad \text{(nodes: depot } D\text{, hubs } H\text{, stores } S\text{)}
E \subseteq N \times N       \quad \text{(directed edges } e = (i, j)\text{)}
V                            \quad \text{(fleet vehicles } v \in V \cup \{\text{BACKUP}\}\text{)}
P_s                          \quad \text{(candidate simple paths of length 1 or 2 from depot to store } s\text{)}
\Omega                       \quad \text{(correlated stochastic scenario draws } \omega = 1, \dots, R\text{)}
```

## 2. Parameters

```math
d_s          \quad \text{base demand at store } s \in N_S \text{ (units)}
\alpha_{ss}  \quad \text{optional safety-stock fraction (default } 0.0\text{)}
\tilde{d}_s  = d_s (1 + \alpha_{ss}) \quad \text{planning demand}
\tau_s       \quad \text{delivery deadline (time window upper bound) at store } s \text{ (hours)}
Q_v          \quad \text{per-trip payload capacity of vehicle } v \in V
a_v          \quad \text{earliest availability time of vehicle } v \text{ (hours)}
c_v^{\text{hr}} \quad \text{operating cost per busy hour for vehicle } v
c_e^{\text{trip}} \quad \text{fixed trip cost on edge } e
\mu_e, \sigma_e   \quad \text{mean and std. dev. of travel time on edge } e \text{ (hours)}
p_{\text{del}}    \quad \text{delay penalty per unit-hour}
z = 0.84          \quad \text{planning uncertainty buffer quantile (~80th percentile)}
```

## 3. Decision Variables (VRPTW-Style Assignment Solver)

```math
x_{v,s} \in \{0, 1\}     \quad \text{1 if vehicle } v \text{ is assigned to serve store } s
T_{v,s}^{\text{arr}} \ge 0 \quad \text{estimated arrival time at store } s \text{ on vehicle } v
L_{v,s} \ge 0              \quad \text{soft deadline tardiness } \max(0, T_{v,s}^{\text{arr}} - \tau_s)
```

## 4. Objective Function and Constraints

```math
\min \; \sum_{v \in V} \sum_{s \in N_S} c_{v,s}^{\text{path}}\, x_{v,s}
      + \sum_{v \in V} \sum_{s \in N_S} p_{\text{del}}\, \tilde{d}_s\, L_{v,s}
```

Subject to:

```math
\sum_{v \in V} x_{v,s} = 1                                         \quad \forall s \in N_S
\sum_{s \in N_S} \tilde{d}_s\, x_{v,s} \le Q_v                     \quad \forall v \in V
T_{v,s}^{\text{arr}} = t_{v,\text{prev}} + t^{\text{load}}_{v,s} + \sum_{e \in p_s} (\mu_e + z \sigma_e)
t_{v,\text{next}} = T_{v,s}^{\text{arr}} + \sum_{e \in p_s} \mu_e \quad \text{(deadhead return leg)}
L_{v,s} \ge T_{v,s}^{\text{arr}} - \tau_s, \quad L_{v,s} \ge 0
```

The solver executes with a clean backend fallback chain: **OR-Tools CP-SAT -> PuLP/CBC -> earliest-deadline greedy enumeration**.

## 5. Exact CVaR95, Chance Constraints, and Risk Gate

Across `R` common-random-number scenario draws, let `D_(1) <= ... <= D_(R)` be the sorted weighted delivery delays and `S_r` the service level in replication `r`.

```math
\tau = 0.05 \cdot R, \quad k = \lfloor \tau \rfloor, \quad \phi = \tau - k
\text{CVaR}_{0.95}(D) = \frac{1}{\tau} \left( \sum_{j = R-k+1}^{R} D_{(j)} + \phi \, D_{(R-k)} \right)
P(\text{service\_level} < 0.95) \approx \frac{1}{R} \sum_{r=1}^{R} \mathbf{1}[S_r < 0.95]
```

A feasible plan passes the deterministic Risk Gate if all active constraints hold (default `epsilon_SL = 0.10`, project design default via `DEFAULT_MAX_SERVICE_SHORTFALL_PROB` — not pre-registered; strict values such as `0.05` remain explicitly configurable. Earlier prototypes used `0.05`, and v2 temporarily loosened to `0.50` for nominal zero-safety-stock dispatch. The planner sizes quantities with `1 + 0.15 * z_{1-epsilon}` — or explicit `safety_stock_fraction` — multiplied by any active `DEMAND_SURGE` boost):

```math
P(\text{delay} > 5\text{h}) \le \theta_{\text{tail}} \quad (\text{default } 0.25)
\mathbb{E}[\text{service\_level}] \ge s_{\min} \quad (\text{default } 0.80)
P(\text{service\_level} < 0.95) \le \epsilon_{SL} \quad (\text{default } 0.10)
\text{CVaR}_{0.95}(D) \le \theta_{\text{cvar}} \quad (\text{default } 5.0\text{h})
c_{\text{fixed}} \le C_{\max} \quad (\text{default } 600)
```

In addition, **mandatory escalation to `HUMAN_REVIEW`** triggers whenever:
- The parsed disruption type is `unknown` (or `P(unknown) >= 0.40`).
- The affected node cannot be identified from the message (`node_inferred=True`) for a non-`none` disruption.

## 6. Post-Constraint Selection Score & Weight Justification

Inside the risk-passing Pareto frontier, plans are tie-broken with:

```math
\text{score}(p) = \mathbb{E}[\text{cost}] + w_{\text{cvar}} \cdot \text{CVaR}_{0.95}(D) + w_{\text{tail}} \cdot P(\text{delay} > 5\text{h})
```

- Reference defaults: `w_cvar = 25.0`, `w_tail = 200.0`.
- Economic derivation via `derive_selection_weights(network)`:
  - `w_cvar = mean_store_demand * delay_penalty_per_unit_hour * tail_risk_aversion`. For the example network (`mean_demand = 40`, `delay_penalty = 2.0/unit·h`), full-network delay shadow cost is `80.0/h`; applying a stakeholder risk-aversion factor of `0.3125` yields `25.0/h`.
  - `w_tail = 200.0` represents the fixed expected escalation / SLA-breach penalty when breaching the 5-hour tail-delay threshold with probability `1.0`.
- Stakeholders can override weights explicitly via `SelectionWeights(w_cvar=..., w_tail=..., w_shortfall=...)`.

## 7. Simulation Validation Checks

The discrete-event simulator (`simulation.py`) is verified against the following analytical and structural invariants (tested in `tests/test_audit_regressions.py`):

1. **Flow conservation**: For every replication, `delivered_units + unmet_demand_units = total_scenario_demand` (up to floating-point tolerance).
2. **Exact CVaR tail definition**: On a skewed sample with `p95 = 0.0` (99 zeros and 1 value of `10.0`), `compute_cvar` returns `2.0` (worst `ceil(0.05 * 100) = 5` samples), never collapsing to the overall mean `0.1`.
3. **Return-leg accounting**: Multi-trip vehicles incur deadhead return travel time back to the depot before starting subsequent legs, increasing `busy_time` and arrival times compared to zero-return teleportation.
4. **Monotonicity under secondary disruptions**: Enabling `secondary_disruption=True` strictly increases travel time and total expected cost relative to `False` under identical random draws.
5. **Backup unavailability & callout delay**: Setting `backup_available=False` delivers zero units on backup assignments and registers exact unmet demand; positive `backup_delay_hours` delays departure and increases busy-time cost.
6. **Zero-disruption identity**: Under `DisruptionType.NONE` with zero demand/travel variance and feasible on-time routing, `delay = 0`, `service_level = 1.0`, and `unmet_demand = 0`.
