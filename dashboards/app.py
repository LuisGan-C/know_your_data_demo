"""KnowYourData demo dashboards (Streamlit). Run from the project root:

    python -m streamlit run dashboards/app.py

Reads only the published gold file (KYD_DUCKDB_PATH, default data/publish/kyd_gold.duckdb),
read-only, and every number goes through metrics/ (no SQL in the pages).
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import streamlit as st  # noqa: E402

from dashboards.core import nav  # noqa: E402
from dashboards.core.i18n import LANG_KEY, t  # noqa: E402
from dashboards.core.widgets import sidebar_footer  # noqa: E402

# No global page_title: each st.Page's title names its browser tab (a global one would override them).
st.set_page_config(page_icon=":material/insights:", layout="wide")

if LANG_KEY not in st.session_state:
    st.session_state[LANG_KEY] = "es"
with st.sidebar:
    st.markdown("**KnowYourData**")
    st.caption("Distribuidora Norteña de Insumos (DEMO)")
    st.segmented_control(t("language"), ["es", "en"], format_func={"es": "Español", "en": "English"}.get,
                         key=LANG_KEY, required=True)  # fmt: skip

page = st.navigation(nav.build())
sidebar_footer()
page.run()
