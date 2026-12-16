"""The app's pages, in navigation order. Cards link only to pages that exist."""

from __future__ import annotations

import streamlit as st

from dashboards.core.i18n import t

# slug -> (file relative to dashboards/app.py, title key, icon)
PAGES: dict[str, tuple[str, str, str]] = {
    "hallazgos": ("pages/hallazgos.py", "nav_findings", ":material/lightbulb:"),
    "margen": ("pages/margen.py", "nav_margin", ":material/percent:"),
    "inventario": ("pages/inventario.py", "nav_inventory", ":material/inventory_2:"),
    "cobranza": ("pages/cobranza.py", "nav_collections", ":material/payments:"),
}


def build() -> list:
    return [st.Page(path, title=t(title), icon=icon, url_path=slug, default=(slug == "hallazgos"))
            for slug, (path, title, icon) in PAGES.items()]  # fmt: skip


def link(slug: str) -> None:
    """'Ver detalle' link to a page, or nothing if that page isn't built yet."""
    if slug in PAGES:
        st.page_link(PAGES[slug][0], label=t("see_detail"), icon=":material/arrow_forward:")
