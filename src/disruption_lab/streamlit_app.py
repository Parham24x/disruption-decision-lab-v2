"""Interactive Streamlit UI for Disruption Decision Lab v2.

Run only if the ``ui`` extra is installed:
    pip install -e ".[ui]"
    streamlit run src/disruption_lab/streamlit_app.py
"""

import json
from pathlib import Path

try:
    import matplotlib.pyplot as plt
    import pandas as pd
    import streamlit as st
except ImportError:  # pragma: no cover - optional dependency
    raise SystemExit(
        'Streamlit UI extras not installed. Install with: pip install -e ".[ui]"'
    ) from None

from disruption_lab.feedback import FeedbackRecord, append_feedback, load_feedback
from disruption_lab.gate import DEFAULT_MAX_SERVICE_SHORTFALL_PROB, RiskBudget
from disruption_lab.models import NetworkState
from disruption_lab.pareto import selection_score
from disruption_lab.pipeline import run_pipeline

ROOT = Path(__file__).resolve().parents[2]
EXAMPLE_NETWORK = ROOT / "examples" / "network.json"
DEFAULT_FEEDBACK = ROOT / "results" / "ui_feedback.jsonl"

st.set_page_config(page_title="Disruption Decision Lab v2", layout="wide")
st.title("Disruption Decision Lab v2 (synthetic demo)")

with st.sidebar:
    st.header("Network & Risk Budget")
    uploaded = st.file_uploader("Upload network JSON (optional)", type=["json"])
    min_conf = st.slider("Min confidence", 0.0, 1.0, 0.55, 0.05)
    max_tail = st.slider("Max tail risk P(delay > 5h)", 0.0, 1.0, 0.25, 0.05)
    max_shortfall = st.slider(
        "Max P(service < 0.95)",
        0.0,
        1.0,
        DEFAULT_MAX_SERVICE_SHORTFALL_PROB,
        0.01,
    )
    max_cvar = st.slider("Max CVaR95 delay (h)", 0.5, 20.0, 5.0, 0.5)
    reps = st.slider("Simulation replications", 50, 1000, 300, 50)
    seed = int(st.number_input("Seed", value=42, step=1))

message = st.text_area(
    "Disruption message (Persian or English)",
    "مسیر فروشگاه ب به دلیل ترافیک سنگین حدود شش ساعت مسدود است و وضعیت شدید گزارش شده است.",
)

if uploaded is not None:
    network = NetworkState.model_validate(json.loads(uploaded.read().decode("utf-8")))
else:
    network = NetworkState.model_validate(json.loads(EXAMPLE_NETWORK.read_text(encoding="utf-8")))

budget = RiskBudget(
    min_confidence=min_conf,
    max_tail_risk=max_tail,
    max_service_shortfall_prob=max_shortfall,
    max_cvar95_delay_hours=max_cvar,
)

if st.button("Run pipeline", type="primary"):
    result = run_pipeline(
        message,
        network,
        reps=int(reps),
        seed=seed,
        risk_budget=budget,
        feedback_path=DEFAULT_FEEDBACK if DEFAULT_FEEDBACK.exists() else None,
    )
    st.session_state["last_result"] = result

result = st.session_state.get("last_result")
if result is not None:
    col1, col2, col3, col4 = st.columns(4)
    col1.metric("Top disruption", result.signal.top_type.value)
    col2.metric("Confidence", f"{result.signal.confidence:.2f}")
    col3.metric("Gate outcome", result.gate.outcome.value)
    col4.metric("Selected plan", result.gate.selected_plan_id or "None")

    st.subheader("Gate Reasons")
    for reason in result.gate.reasons:
        st.write(f"- {reason}")

    rows = [
        {
            "plan_id": ev.plan_id,
            "pareto": ev.pareto_optimal,
            "mean_cost": round(ev.mean_cost, 1),
            "ci_95": f"[{ev.cost_ci_low:.1f}, {ev.cost_ci_high:.1f}]",
            "cvar95_delay_h": round(ev.cvar95_delay_hours, 2),
            "service_level": round(ev.service_level, 3),
            "shortfall_prob": round(ev.service_level_shortfall_prob, 3),
            "tail_risk": round(ev.tail_risk_probability, 3),
            "unmet_units": round(ev.unmet_demand_units, 2),
            "score": round(selection_score(ev), 1),
        }
        for ev in result.evaluations
    ]
    df = pd.DataFrame(rows).sort_values("score")

    st.subheader("Plan Comparison Table")
    st.dataframe(df, use_container_width=True, hide_index=True)

    st.subheader("Pareto Frontier (Cost vs. CVaR95 Delay)")
    fig, ax = plt.subplots(figsize=(8, 4))
    non_pareto = df[~df["pareto"]]
    pareto = df[df["pareto"]].sort_values("mean_cost")
    ax.scatter(
        non_pareto["mean_cost"],
        non_pareto["cvar95_delay_h"],
        alpha=0.6,
        label="dominated",
    )
    ax.plot(
        pareto["mean_cost"],
        pareto["cvar95_delay_h"],
        "o-",
        color="crimson",
        label="Pareto-optimal",
    )
    for _, r in pareto.iterrows():
        ax.annotate(
            r["plan_id"],
            (r["mean_cost"], r["cvar95_delay_h"]),
            fontsize=8,
            xytext=(4, 4),
            textcoords="offset points",
        )
    ax.set_xlabel("Mean cost")
    ax.set_ylabel("CVaR95 delay (h)")
    ax.grid(True, alpha=0.3)
    ax.legend()
    st.pyplot(fig)
    plt.close(fig)

    st.subheader("Human Decision & Feedback Logging")
    c_app, c_rej, c_ovr = st.columns([1, 1, 2])
    override_id = c_ovr.selectbox(
        "Override plan ID",
        options=list(df["plan_id"]),
        index=0,
    )
    if c_app.button("Approve selected plan"):
        rec = append_feedback(
            DEFAULT_FEEDBACK,
            FeedbackRecord(
                record_kind="decision",
                human_decision="approve",
                selected_plan_id=result.gate.selected_plan_id,
                executed_plan_id=result.gate.selected_plan_id,
                parser_predicted_type=result.signal.top_type.value,
                observed_duration_hours=None,  # a prediction is not an observation
            ),
        )
        st.success(f"Recorded approval (seq={rec.seq}) for {rec.executed_plan_id}.")
    if c_rej.button("Reject plan"):
        rec = append_feedback(
            DEFAULT_FEEDBACK,
            FeedbackRecord(
                record_kind="decision",
                human_decision="reject",
                selected_plan_id=result.gate.selected_plan_id,
                executed_plan_id=None,
                parser_predicted_type=result.signal.top_type.value,
            ),
        )
        st.warning(f"Recorded rejection (seq={rec.seq}).")
    if c_ovr.button("Apply override & record feedback"):
        rec = append_feedback(
            DEFAULT_FEEDBACK,
            FeedbackRecord(
                record_kind="decision",
                human_decision="override",
                selected_plan_id=result.gate.selected_plan_id,
                executed_plan_id=override_id,
                parser_predicted_type=result.signal.top_type.value,
                observed_duration_hours=None,  # a prediction is not an observation
            ),
        )
        st.info(f"Recorded override (seq={rec.seq}) to {override_id}.")

    with st.expander("Raw JSON output"):
        st.json(result.to_demo_dict())

if DEFAULT_FEEDBACK.exists():
    history = load_feedback(DEFAULT_FEEDBACK)
    if history:
        with st.expander(f"Feedback log ({len(history)} records)"):
            st.dataframe(
                pd.DataFrame([r.model_dump() for r in history]),
                use_container_width=True,
            )
