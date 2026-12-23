# Architecture

```mermaid
flowchart LR
    MSG["Persian/English message"] --> PARSER["Rule parser<br/>parser.py"]
    PARSER --> SIGNAL["ProbabilisticSignal<br/>(type probabilities, severity,<br/>duration, confidence)"]
    SIGNAL --> SCEN["Correlated scenarios<br/>scenarios.py (seeded, CRN)"]
    NETWORK["NetworkState<br/>models.py"] --> PLANNER["Parameterized planner<br/>planner.py (CP-SAT/PuLP/enumeration)"]
    SIGNAL --> PLANNER
    PLANNER --> PLANS["Feasible RecoveryPlans"]
    PLANS --> SIM["SimPy simulation<br/>simulation.py"]
    SCEN --> SIM
    NETWORK --> SIM
    SIM --> EVALS["PlanEvaluations"]
    EVALS --> PARETO["Pareto marking<br/>pareto.py"]
    PARETO --> GATE["Risk gate<br/>gate.py"]
    SIGNAL --> GATE
    GATE -->|auto_approve| EXEC["Execute selected plan"]
    GATE -->|human_review| HUMAN["Human decision"]
    HUMAN -->|approve| EXEC
    EXEC --> FB["Feedback JSONL<br/>feedback.py"]
    MSG2["New event message"] --> REPLAN["Replanning<br/>replanning.py"]
    REPLAN --> PLANNER
```

Module responsibilities:

| Module | Responsibility |
|---|---|
| `models.py` | Pydantic domain contract: signal, network, plans, evaluations, gate decision. |
| `parser.py` | Transparent FA/EN rule parser; uncertainty becomes probability mass. |
| `calibration.py` | Accuracy, Brier, ECE, duration MAE, temperature scaling, conformal quantile helper. |
| `scenarios.py` | Seeded correlated scenario draws (common random numbers). |
| `planner.py` | Parameterized plans (wait/reroute/backup/split/combined) + solver assignment. |
| `simulation.py` | SimPy discrete-event evaluation with the documented cost model. |
| `pareto.py` | Non-dominated marking and the documented selection score. |
| `gate.py` | Hard risk constraints over *all* feasible plans; calibrated escalation cutoff helper. |
| `pipeline.py` | `run_pipeline` composition and the demo output contract. |
| `replanning.py` / `feedback.py` | Event-driven replanning that preserves executed assignments; append-only JSONL learning. |
| `benchmark.py` | Synthetic benchmark arms, metrics, charts and generated reports. |
| `cli.py` | `demo`, `benchmark`, `parser-eval`, `calibrate`, `sensitivity` commands. |
| `streamlit_app.py` | Optional UI only; the core never imports Streamlit. |

The core is independent of Streamlit, LangGraph, Jev and any live LLM. Live
adapters, if added later, must wrap these functions without duplicating
decision logic, behind the environment variables in `.env.example`.
