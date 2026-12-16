# Deferred dashboard pages (from the Phase 5b plan)

On 2026-12-16 the owner closed Phase 5 after Inventario and Cobranza:
four pages (Hallazgos, Margen, Inventario, Cobranza) are enough for the
demo. The two remaining pages of the approved 5b plan are kept here so they
can be built later without re-planning.

- **Avance vs meta**: optional, roadmap Phase 10 (launch polish). Until then
  I9 shows only as the Hallazgos card, which has no "Ver detalle" link
  (`nav.link` skips pages that don't exist).
- **Asistente**: no offline shell. Phase 9 builds the page directly, with
  the router behind it; the chip design below is its starting point.

Both follow the same building blocks and definition of done as the other
pages (see [dashboards/pages/margen.py](../dashboards/pages/margen.py) and
README §9): `page_header`, a `filter_row`, 4 `kpi` tiles, `chart_card` /
`table_card`, every string in `i18n.STRINGS`, every number from `metrics/`,
page added to `nav.PAGES` and to `TITLES` in `tests/dashboards/test_pages.py`,
agent-API check on real data, the owner's visual check.

## Avance vs meta (I9)

`pages/avance_meta.py`, slug `avance_meta` (the slug the Hallazgos I9 card
links to once the page exists).

- **Filters:** a month picker (the current data month by default, plus the
  closed months that have targets), equipo.
- **KPIs:** `ingreso_neto` month to date; `meta_ventas`; attainment
  (`summary["attainment"]`); projected close (`summary["projected_pct"]`).
  When `summary["early"]` is true, show the "early in the month: projection
  unreliable" caption; for a closed month, show attainment only (no
  projection).
- **Charts:** attainment and projection per salesperson (`hbar` with
  `reference=1.0`, the `summary["behind"]` names highlighted); the same by
  team (`sales_pacing(by="equipo")`); monthly attainment for the last 12
  months (`columns`, engine `avance_meta_pct` by `mes`).
- **Metrics:** `sales_pacing(by, month)` covers it. For the team filter, give
  `sales_pacing` a `filters` argument through `Insights._fact_filters`
  (the `ventas` and `metas` facts both carry `team_id`) rather than filtering
  in pandas.

## Asistente (chat page; chip design approved 2026-12-11)

`pages/asistente.py`, slug `asistente`. Read the Streamlit skill's
`references/chat-ui.md` first.

- A chat UI (`st.chat_message`, `st.chat_input`) with about 9
  suggested-question chips, one per insight, using the eval questions in
  README §6 (ES and EN versions in `i18n`).
- A chip's answer: the insight's headline, its chart (reuse the Hallazgos
  card builders; move them to a shared module), a table, and a
  "¿Cómo respondí?" panel (function name, definition, SQL).
- While the GPU server is off, free text gets an "assistant offline" message
  (ES/EN) that offers the chips. No paid API.
- Routing behind one function, e.g. `answer(question) -> InsightResult | None`,
  so the router (Phase 8–9) plugs in without touching the page.
