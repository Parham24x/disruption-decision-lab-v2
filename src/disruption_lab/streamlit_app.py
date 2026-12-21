"""Optional Streamlit demo UI.

The core package does not depend on Streamlit. Run only if the ``ui`` extra
is installed: ``pip install -e ".[ui]"`` then
``streamlit run src/disruption_lab/streamlit_app.py``.
"""

import json
from pathlib import Path

try:
    import streamlit as st
except ImportError:  # pragma: no cover - optional dependency
    raise SystemExit(
        "Streamlit is not installed. Install with: pip install -e \".[ui]\""
    ) from None

from disruption_lab.models import NetworkState
from disruption_lab.pipeline import run_pipeline

ROOT = Path(__file__).resolve().parents[2]
EXAMPLE_NETWORK = ROOT / "examples" / "network.json"

st.title("Disruption Decision Lab v2 (synthetic demo)")
message = st.text_area(
    "Disruption message (Persian or English)",
    "مسیر فروشگاه ب به دلیل ترافیک سنگین حدود شش ساعت مسدود است و وضعیت شدید گزارش شده است.",
)
reps = st.slider("Simulation replications", 50, 1000, 300, 50)
seed = st.number_input("Seed", value=42, step=1)
if st.button("Run pipeline"):
    network = NetworkState.model_validate(
        json.loads(EXAMPLE_NETWORK.read_text(encoding="utf-8"))
    )
    result = run_pipeline(message, network, reps=int(reps), seed=int(seed))
    st.json(result.to_demo_dict())
