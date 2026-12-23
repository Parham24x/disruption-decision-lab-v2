# Methods

## Variables and notation

- `signal.type_probabilities`: distribution over disruption types
  (route blockage, vehicle breakdown, demand surge, supplier delay, none,
  unknown), summing to 1.
- `signal.severity_mean/sd`: disruption severity in [0, 1].
- `signal.duration_mean_hours/sd_hours`: disruption duration distribution.
- `signal.confidence`: parser confidence in its top label (calibrated only
  when a temperature/conformal fit on validation data is reported).
- Network: depot/supplier/hub/store nodes with inventory, demand, deadlines
  and dock capacities; directed edges with travel-time mean/sd, trip cost and
  capacity; vehicles with capacity, availability time and hourly cost.
- Plan: parameterized assignments (vehicle, source, target, edge, quantity,
  departure offset, priority), strategy label, backup flag, split fraction,
  fixed cost and feasibility reasons.
- Scenario draw: sampled type, severity, duration, shared latent factor,
  per-edge travel multipliers, per-store demand multipliers, service-time
  multiplier and a secondary-disruption indicator.

## Objective and cost function

Simulation cost per replication (delay is counted exactly once):

```
total = fixed_plan_cost
      + split_handling_cost            (only when the plan splits)
      + transport_cost                 (edge cost per trip per assignment)
      + vehicle_time_cost              (hourly cost x busy load+travel time)
      + delay_penalty_per_unit_hour * sum(quantity_i * delay_i)
      + unmet_demand_penalty           (10 x delay penalty per unmet unit)
```

`delay_i = max(0, arrival_i - deadline_target)`. The gate's selection score
(used only inside the feasible, constraint-passing set) is
`mean_cost + 25 * CVaR95_delay + 200 * tail_risk_probability`.

## Scenario generation

Seeded NumPy RNG (`generate_scenarios(signal, network, reps, seed)`). The
disruption type is sampled from `type_probabilities`; severity and duration
are sampled from the signal's means/SDs. A shared standard-normal factor
correlates duration, travel-time, demand and service-time draws, so bad
outcomes co-occur. The same draw list is reused for every plan (common
random numbers), making plan comparisons paired rather than independent.

Parser uncertainty therefore changes the simulation: a diffuse type
distribution or large duration SD produces visibly more dispersed draws.

## Planner constraints

Candidate templates (wait with different offsets, reroute via alternate
paths, backup vehicle, splits at 0.25/0.5/0.75, combined reroute+split and
backup+split, per-vehicle variants) are checked for: existing unblocked
edges (wait plans may depart after expected clearance), vehicle and backup
capacity, source inventory (depot/supplier only; hubs are transshipment),
target demand, non-negative quantities and consistent split fractions.
Infeasible candidates are filtered with reasons recorded in the optional
`diagnostics` list — never silently dropped.

Store-to-vehicle assignment for the optimized plan is solved with OR-Tools
CP-SAT when installed, else PuLP/CBC, else a greedy enumeration fallback
(`planner.solver_backend()` reports which ran). The planner API is identical
across backends.

## Simulation design

SimPy discrete-event simulation per (plan, scenario): per-node dock
resources, per-vehicle sequential processes in priority/departure-offset
order, loading time scaled by the scenario service multiplier, stochastic
travel time (edge mean x scenario multiplier), disruption effects
(route blockage waits out the remaining closure on the direct depot edge,
supplier delay postpones first loading, vehicle breakdown extends the lead
shipment), backup vehicle as an added resource with its fixed cost, and
quantity-weighted deadline delay plus unmet demand. Deadhead vehicle return trips
are modelled symmetrically between consecutive legs.

## Pareto definition

Objectives: minimise mean cost, CVaR95 delay, tail-risk probability and
unmet demand; maximise service level. A plan is Pareto-optimal when no other
plan is at least as good on every objective and strictly better on one.

## Gate rules

Default risk budget: min confidence 0.55, max tail risk 0.25, min service
0.80, max shortfall prob P(SL < 0.95) <= 0.10 (project design default via `DEFAULT_MAX_SERVICE_SHORTFALL_PROB`, not pre-registered; strict values like `0.05` remain explicitly configurable), max CVaR95 delay 5h, max fixed cost 600, max unmet demand disabled (`None`) by default. Planned quantities include epsilon-derived safety sizing and `DEMAND_SURGE` adjustments.
The gate removes infeasible plans, applies the hard constraints to every
remaining plan, and then: pass + sufficient confidence → auto-approve the
lowest-score passing Pareto plan; pass + low confidence → human review with
the candidate identified; no pass → human review of the least-bad feasible
plan, or block only when nothing is feasible or every plan is severely
unsafe (service < 0.50 or tail risk > 0.90). Reasons always carry numbers.

## Calibration and escalation

Parser quality is measured with accuracy, multiclass Brier score, top-label
ECE and duration MAE, separately for Persian and English. A temperature
scaling fit (grid search on Brier) is reported only with >= 30 validation
rows, otherwise status is honestly `uncalibrated_insufficient_data`. The
escalation cutoff can be set from validation nonconformity scores
(`1 - p(true type)`) via an empirical conformal-style quantile; no formal
coverage guarantee is claimed without exchangeability assumptions.

## Benchmark arms and metrics

Arms: (1) heuristic only, (2) parser + heuristic, (3) deterministic
optimization only (true parameters, no simulation), (4) parser + simulation
without gate (template plans), (5) parser + optimization + simulation
without gate (incl. solver plan), (6) full system with risk gate, (7) oracle
with true parameters (upper-bound reference, not a deployable system).
Metrics: mean cost with bootstrap CI, service level, mean/P95/CVaR95 delay,
regret vs oracle, unsafe auto-execution rate, escalation rate, infeasible
execution rate, decision latency, and held-out parser metrics. Decision and
evaluation draws use separate seed streams.

## Threats to validity

Synthetic messages/network/parameters; small template-generated parser
dataset; rule parser keyword coverage; SimPy simplifications (symmetric deadhead
return legs, dock contention only at loading); arbitrary example-network
costs/penalties; benchmark thresholds are spec defaults, and sensitivity to
delay penalty and tail-risk threshold is reported rather than hidden.
