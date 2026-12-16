# KnowYourData — Odoo Analytics + AI Data Analyst Demo

An analytics layer on top of Odoo: a data mart, executive dashboards (margin,
inventory, collections, sales vs. target), and an AI data analyst that answers
business questions in Spanish. It runs against a local Odoo 19 Community
instance loaded with synthetic data for a fictitious Monterrey distributor.

**This README is the project's master plan, written for the next agent or
developer.** It holds the goals, constraints, decisions, architecture, status
and roadmap. **How to run everything (Odoo → pipeline → dashboards) is in
[user_manual.md](user_manual.md)**, the owner's runbook.
**Continuing the work? Start at [§2.1 Resume here](#21-resume-here).** At the
end of every work session, update **Status**, **§2.1**, **Known limitations**,
the **Session log**, and the user manual if a command changed.

---

## Contents

1. [Why this exists](#1-why-this-exists)
2. [Status](#2-status) · [2.1 Resume here](#21-resume-here)
3. [Hard constraints](#3-hard-constraints)
4. [Key decisions](#4-key-decisions)
5. [Architecture](#5-architecture)
6. [Demo scope: company and planted insights](#6-demo-scope-company-and-planted-insights)
7. [Data pipeline reference](#7-data-pipeline-reference)
8. [Semantic layer and agent design](#8-semantic-layer-and-agent-design)
9. [Dashboards](#9-dashboards)
10. [Security and threat model](#10-security-and-threat-model)
11. [Infrastructure and cost](#11-infrastructure-and-cost)
12. [Roadmap](#12-roadmap)
13. [Version facts](#13-version-facts)
14. [Project layout](#14-project-layout)
15. [Working agreements](#15-working-agreements)
16. [Known limitations](#16-known-limitations)
17. [Session log](#17-session-log)
18. [Open questions](#18-open-questions)
19. [References](#19-references)

---

## 1. Why this exists

**KnowYourData** is a BI and advanced-analytics consulting business for SMEs
in the Monterrey metro area: distributors, wholesalers, light manufacturers
and trading companies with 20–150 employees that **already run Odoo**. Odoo's
native reporting is weak for management analysis, so they export to Excel.
KnowYourData puts a data mart, executive dashboards and an AI data analyst on
top of their Odoo.

This repository is the **live, shareable demo**. It serves two audiences
equally:

| Audience | Must see in < 10 minutes | What convinces them |
|---|---|---|
| **Prospective clients** (SME owners, CFOs, commercial directors) | Margin, inventory, collections, sales vs. target, and an assistant that answers in Spanish | The planted business insights, numbers that match Odoo, the source shown in Odoo live |
| **Potential employers** (data / AI engineering) | End-to-end ownership: ERP extraction, layered warehouse, cloud deployment, an agent with evals, guardrails and observability | A public repo with clean code, tests, decision records, eval and bake-off reports |

---

## 2. Status

| Phase | Description | Status |
|---|---|---|
| 1 | Local Odoo 19 + Postgres, base configuration | ✅ |
| 2 | Synthetic data generator, loaded to 2026-12-08 | ✅ 20/20 checks reconcile with the plan |
| 3 | Extraction: Odoo API → bronze (Parquet) | ✅ 21 models; counts and totals = Odoo; incremental |
| 4 | Silver / gold (DuckDB), 40 DQ checks, semantic layer `metrics/` (27 metrics, insights I1–I9), publish | ✅ |
| 5 | Streamlit dashboards (ES/EN) | ✅ 2026-12-16: Hallazgos, Margen, Inventario, Cobranza. Scope closed by the owner; Avance vs meta and the Asistente shell deferred ([docs/phase5-deferred-pages.md](docs/phase5-deferred-pages.md)) |
| 6 | Publish: hosted dashboards from the published gold file | 🔨 Plan approved 2026-12-16 (D-16…D-18); first push by the owner pending ([§2.1](#21-resume-here)) |
| 7 | MCP server: semantic-layer tools, specialized tools, sandboxed SQL | — |
| 8 | LLM: on-demand GPU exploration, router, eval bake-off | — |
| 9 | Asistente page, agent API, guardrails, observability | — |
| 10 | Launch polish: "Cómo funciona" page, CI | — |
| 11 | Extras: weekly insights agent, LoRA distillation, AWS migration | — |

**Next action:** the owner makes the first commit and push to the public
GitHub repo; then step 6.1 (verify Community Cloud) and 6.3 (app downloads
the gold file from a release), per [§2.1](#21-resume-here).

### 2.1 Resume here

*Last updated 2026-12-16.* Read this section, then [§3](#3-hard-constraints),
[§9](#9-dashboards) and [§15](#15-working-agreements), before doing anything.

**Environment (owner's machine, Windows)**
- **Python:** conda env `env_kyd` (Python 3.14). The owner runs commands
  from Anaconda PowerShell Prompt after `conda activate env_kyd`, so docs and
  instructions use `python <script>.py`. Python and conda aren't on the
  PATH of an agent's shell: call the env's interpreter by its full path
  (`<anaconda>\envs\env_kyd\python.exe`). **No personal paths in committed
  files** (the repo is public).
- **Scratch files** go in `temp_files/` only, never the system temp folder or
  the session scratchpad.
- **Docker:** the owner starts Docker Desktop. Odoo 19 + Postgres run via
  `docker compose --env-file .env -f docker/docker-compose.yml up -d`; don't
  start or restart them unless needed. Use `http://127.0.0.1:8069`, not localhost.
- **`.env`** (git-ignored) holds the admin credentials, `ODOO_API_KEY` for the
  read-only user `kyd_extract` (expires 2027-12-10) and `ODOO_TRANSPORT=json2`.
  Never print or log the key.
- **Git:** public GitHub repo created by the owner on 2026-12-16 (D-18).
  **The owner commits and pushes**; give them the commands, don't run
  `git commit` / `git push` yourself. `gitleaks` and `gh` aren't installed
  (Git for Windows has `core.autocrlf=true` system-wide; files are LF).
- **Streamlit agent skills are installed.** Before writing or changing any
  dashboard code, invoke the `developing-with-streamlit` skill
  (`/developing-with-streamlit`). It loads the reference docs bundled with
  env_kyd's Streamlit 1.68.0.
  - Windows symlinks are off here, so `streamlit skills --yes` fell back to a
    **global** install: `~\.claude\skills\developing-with-streamlit` (and
    `~\.agents\skills\...`). Its `scripts/discover.py` finds the bundled docs.
    Run it with the env interpreter so it picks env_kyd:
    `python ~\.claude\skills\developing-with-streamlit\scripts\discover.py --project-dir . --python <env_kyd python.exe>`
    → `...\envs\env_kyd\Lib\site-packages\streamlit\.agents\skills\developing-with-streamlit\SKILL.md`.
  - Re-run `streamlit skills -g -y` only if the global skill goes missing.

**State of the data**
- Odoo DB `kyd_demo`: loaded to 2026-12-08. Backups:
  `backups/kyd_demo_loaded-2026-12-08-names-segments.dump` (the full demo) and
  `kyd_demo_master.dump` (master data only). The garbled-name dumps were
  deleted on 2026-12-14.
- `data/warehouse/kyd.duckdb`: live warehouse (silver + gold, data as of
  2026-12-08); `ops.duckdb`: runs, watermarks, DQ results.
- `data/publish/kyd_gold.duckdb` (+ manifest): the gold-only copy the
  dashboards read, written by every `--stage all`.
- Answer key: `data/scenario/plan_report.txt`, the plan CSVs in
  `data/scenario/`, targets in `data/targets/targets_monthly.csv`; summarized
  in [§6](#6-demo-scope-company-and-planted-insights).

**Smoke check** (about 1 minute; full commands in the user manual §3 and §5):
`run_pipeline.py --stage all` → `21/21 models OK`, `DQ: 40 passed, 0 failed`,
`Swapped in`, `Published ... data as of 2026-12-08, 13 tables`;
`-m pytest tests -q` → **194 passed**.

**Phase 5 is closed (2026-12-16).** The app has four pages: Hallazgos,
Margen, Inventario, Cobranza. Owner's visual checks passed for Hallazgos,
Margen and Inventario; **Cobranza's look hasn't been confirmed**: check it
with the owner during 6.5. The owner dropped Avance vs meta and the
Asistente shell from Phase 5; their specs are kept in
[docs/phase5-deferred-pages.md](docs/phase5-deferred-pages.md).
- **Before changing dashboard code**, invoke `developing-with-streamlit` and
  read the references it routes to. Don't screenshot the app yourself
  (headless Edge captures came out blank); the owner looks in the browser.
  For a functional check, use the agent API (see Traps).
- **Shared pieces, reuse them:** `filter_row(..., default_period=None,
  values_metric=...)` (no period selector; dimension values where a metric
  is non-zero), `widgets.chart_card` / `table_card`, and
  `Insights._fact_filters(fact, filters)` (dimension filters on any catalog
  fact, values as parameters).

**Current task: Phase 6 (publish), plan approved 2026-12-16.** The owner
chose Community Cloud, GitHub Releases and a public repo (D-16, D-17, D-18
in [§4](#4-key-decisions)). The first push (6.2) is with the owner; next for
the agent: 6.1, then 6.3.

**Goal:** a public URL serves the four pages from the published gold file,
with the PC off, at €0–5 a month. The host holds only the synthetic gold file:
no Odoo, no bronze/silver, no `.env`.

**Decisions for the owner** (recommendation first):
- **D6-a Host.** *Recommended: Streamlit Community Cloud*: free, HTTPS,
  deploys from a GitHub repo on every push, has a secrets store. Costs:
  an idle app goes to sleep and the next visitor waits for it to wake, CPU
  and RAM are shared and limited, and the Python versions offered may lag
  ours (3.14). *Alternative:* a small VPS (~€5/month; Docker + Caddy for
  HTTPS): always awake and the same container could later host the MCP
  server (Phase 7), but it needs patching and monitoring. Revisit at
  Phase 9, when the agent API needs a backend.
- **D6-b How the gold file reaches the host** (`data/` and `*.duckdb` are
  git-ignored). *Recommended: a GitHub Release per publish*: the ~8 MB file
  and its manifest are attached to a release tagged `data-YYYY-MM-DD`; the
  repo commits only the manifest (`deploy/kyd_gold.manifest.json`); on first
  start the app downloads the file, checks its sha256 against the committed
  manifest, and refuses a mismatch. Binaries stay out of git history, and the
  release list doubles as the data's version history. *Alternative:* commit
  the file itself under `deploy/` (simplest, but the history grows ~8 MB per
  refresh).
- **D6-c Repo visibility.** Hard constraint 10 says public. *Recommended:
  public from the first push*, after the secret scan and a review of the
  file list (6.2). *Alternative:* private until Phase 10 polish (Community
  Cloud then needs the owner's GitHub authorization for a private repo).

**Steps** (each ends runnable; tick them as you go):
- [ ] **6.1 Verify the host** (the §13 "Pending" row): for the chosen host,
  check the Python versions offered (3.14? if not, pin the newest offered
  one and run the full suite on it locally in a new conda env), RAM/CPU
  limits, sleep policy, secrets, repo and file-size limits, and whether
  duckdb 2.0.1 / pyarrow 26 wheels exist for it. Record the findings in §13
  and the Session log.
- [ ] **6.2 Git and secret hygiene.** *2026-12-16: file list reviewed (97
  files, source and docs only, none over 500 KB); every `.env` value and
  common key patterns scanned in them, none found; `.vscode/` and
  `.claude/` git-ignored; commands given to the owner for the first push.
  Still to do: a gitleaks pre-commit hook once gitleaks is installed.* `git init`; add `.vscode/` and
  `.claude/` to `.gitignore`; a `gitleaks` pre-commit hook (`pre-commit`
  in env_kyd, versions pinned); run gitleaks over the whole tree once.
  Show the owner the first commit's file list (no `data/`, `backups/`,
  `temp_files/`, `.env`, dumps) before committing. Conventional commit. The
  **owner** creates the GitHub repo on the personal account and pushes (or
  approves the push explicitly).
- [ ] **6.3 App ready for the host.** In `dashboards/core/data.py`, resolve
  the gold file in this order: `KYD_DUCKDB_PATH` → the local
  `data/publish/kyd_gold.duckdb` → download from `KYD_GOLD_URL`
  (`st.secrets` or env) into a cache folder, verify the sha256 against
  `deploy/kyd_gold.manifest.json`, refuse on mismatch. If no file can be
  found, a clear error page (ES/EN), not a traceback. Host config: Python
  version pin, `requirements.txt` for the app (split app vs pipeline/test
  deps only if the host's install time or limits need it). Tests: the
  download path (monkeypatched fetch), hash mismatch refused, missing file
  → error page. `enableAgentApi` stays off on the host (command-line flag
  only).
- [ ] **6.4 Release command.** `run_pipeline.py --stage release` (or a small
  `release_gold.py`): checks the publish is fresh and DQ passed, copies the
  manifest to `deploy/`, and creates the release with
  `gh release create data-<date> kyd_gold.duckdb kyd_gold.manifest.json`.
  The **owner** runs it (it publishes). User manual: a new "Refresh the
  public demo" section (publish → release → commit manifest → push).
- [ ] **6.5 Deploy and verify.** The owner connects the repo on the host
  and sets the secrets; then, **with the PC off**: `/_stcore/health` says
  ok, every page renders in ES and EN, "Datos al 8 dic 2026" shows, and the
  KPI tiles equal the local file. Owner's visual check of Cobranza here. Add
  the URL to the README top and the user manual.

**Phase 6 done when:** a public URL serves the dashboards with the PC off,
and its KPI tiles equal the published file's (same sha256).

**Portability note:** client deployments don't use this path (hard
constraint 9: real client data never goes to public hosting); for them the
same app runs on the client's infrastructure with `KYD_DUCKDB_PATH`.

**Traps already hit (don't rediscover them)**
- **DuckDB 2.0:** relations have no `.fetchone()` (use `.fetchall()`). The
  session time zone defaults to the machine's, so the build sets `UTC`.
  `ASOF` is reserved (don't name a CTE `asof`). A database is named after its
  file, so `gold.duckdb` would make `gold.<table>` ambiguous: hence
  `kyd_gold.duckdb` (and `kyd_fixture_gold.duckdb` in tests).
- **Gold takes entity names from `dim_*` tables only:** bronze/silver
  `<field>_name` columns go stale when a record is renamed.
- **`l10n_mx` rounds globally:** invoice line amounts can differ by centavos
  from the plan's line subtotals while document totals match. Compare totals
  with totals and line sums with line sums.
- **Translatable names** (e.g. `crm.team.name`) need `context={'lang': 'es_MX'}`
  on read and write.
- **The extraction user can't read `ir.model`** (model existence via
  `fields_get`), nor `stock.quant.value` (inventory value = qty × AVCO).
- **Incremental extraction re-reads the last 15 minutes** by design;
  non-stored fields are refused in incremental models.
- **Hidden ground truth:** the plan's `sim_*` columns (payment behaviour,
  churn date, price traps, slow movers) must **never** enter gold or the
  metrics. The agent has to find the insights from Odoo data.
- **Source files are UTF-8.** Check accented text after editing; double
  encoding ("AlmacÃ©n") reached Odoo once.
- **Write scope:** the generator writes only to `kyd_*` databases; the
  pipeline never writes to Odoo (`OdooSource` refuses non-read methods).
- **Dashboards (Streamlit 1.68):**
  - Run Streamlit from the project root; `app.py` puts the root on `sys.path`.
  - One shared DuckDB connection (`st.cache_resource`); each call gets its
    own `con.cursor()`.
  - Every visible string goes through `i18n.t()`; a test fails if Spanish UI
    text shows in EN mode.
  - A widget's `format_func` must not read `st.session_state` (e.g. `lang()`)
    when called: bind the value at creation (`functools.partial`). AppTest
    formats values outside the run.
  - `st.echarts_chart` takes JSON only: no JavaScript formatters, no NaN
    (use `None`). Labels arrive as ready-made strings from `fmt.py`; text from
    data is escaped in `charts.py` (tooltips are HTML; braces are templates).
  - AppTest: a metric with no delta reads `""`, not `None`; charts are
    `at.echarts_chart(key=...)` with `.spec` and `.alt`.
  - The agent API takes the *displayed* label for widgets with a
    `format_func` (e.g. `{"lang": "English"}`). A reusable check script is
    `temp_files/agent_api_check.py`: start the app with
    `--server.headless=true --server.address=127.0.0.1 --server.port=8765 --server.enableAgentApi=true`
    (flags on the command line, never in `config.toml`), then run it.
  - `st.context.theme.type` can be stale on a session's first run;
    `theme.mode()` falls back to light. Only the explicit role colors (gray,
    ramps, total line) depend on it.

**Open items for the owner**
- Not checked: whether re-running `plan-master` from the fixed config gives
  byte-identical CSVs apart from the corrected text.

---

## 3. Hard constraints

1. **No employer code, data or infrastructure.** Everything is written from
   scratch; all data is synthetic. The fictitious company's name must not
   match a real company.
2. **Personal equipment and accounts only** (GitHub, hosting, domain).
3. **Limited time:** about 8–12 hours a week. Small, shippable increments:
   **every session ends with something that runs.**
4. **Portable to real clients.** Pointing extraction and transformation at a
   client's Odoo (17, 18 or 19) must be a configuration change, not a rewrite.
5. **Read-only toward Odoo** in the analytics layer. Only the generator
   writes, and only to `kyd_*` demo databases.
6. **Low infrastructure cost.** Always-on part €0–15 a month; the GPU server
   is billed hourly and runs **only on demand**; anything raising the fixed
   monthly bill needs an explicit justification.
7. **No paid LLM API in the public request path.** The assistant runs on a
   self-hosted open-weight model. A Claude/Anthropic key may be used only
   offline and privately (eval baselines, synthetic training data, private
   Claude Desktop use) and is never deployed.
8. **The public agent can only read the published gold file:** semantic-layer
   tools plus a sandboxed read-only SQL tool over gold
   ([§8.4](#84-sandboxed-sql-tool)). It never reaches Odoo, bronze, silver or
   anything else on the host. No model output is ever interpolated into SQL.
9. **Real client data never goes to public hosting.**
10. **Public GitHub repo, no secrets in git:** `.env` (git-ignored), hosting
    secret stores, `gitleaks` pre-commit.

---

## 4. Key decisions

Longer write-ups go in `docs/adr/`.

| # | Decision | Rationale | Revisit when |
|---|---|---|---|
| D-01 | **Odoo 19 Community** for the demo; extractors also support 17–18 | The version most clients will run in 2026–27 | Clients move to 20+ |
| D-02 | **Hybrid deployment**: hosted dashboards read a published gold file; Odoo stays on the local PC, shown live | No public Odoo to secure; the PC needn't stay on | Need for a public Odoo login |
| D-03 | **DuckDB** for silver/gold, **Parquet** for bronze | Zero ops, a single file that's easy to ship | Concurrency or write needs grow |
| D-04 | **Semantic layer (`metrics/`)** shared by dashboards and agent | Same numbers everywhere | — |
| D-05 | **Tools generated from the semantic layer**, plus specialized tools for the planted insights, plus a **sandboxed SQL tool** over gold | New metric = new capability; key questions stay reliable | Eval results |
| D-06 | **MCP server (FastMCP, pinned)** between agent and analytics | Same server for the public agent and private Claude Desktop | — |
| D-07 | **On-demand hourly GPU server (Hostinger)** for the LLM; fallback: CPU-only VPS with a small model | Stronger model for SQL; cost per demo | GPU fails the latency/cost test in Phase 8 |
| D-08 | **Model chosen by our own eval bake-off** | Narrow task, specific budgets | New open models |
| D-09 | **Numbers never pass through the LLM unchecked**: answers composed from tool output; optional narration with a number-grounding check | Accuracy and reputation | — |
| D-10 | **Bilingual UI** (Spanish default, English toggle); code, comments, docs in English | Two audiences | — |
| D-11 | **JSON-2 transport by default, XML-RPC fallback**, behind one `OdooSource` interface | JSON-2 is the future (19+); XML-RPC covers 14–19 | Odoo removes XML-RPC |
| D-12 | **AWS migration deferred**, but designed for (containers, S3-compatible storage) | Cost now; a documented migration later | After public launch |
| D-13 | **Cost of sales per invoice line = invoiced qty × the sales line's `purchase_price`** (`sale_margin`), fallback product cost; checked against GL COGS ([ADR](docs/adr/D-13-cost-of-sales.md)) | Line grain; portable to 17–19; GL check catches drift | A client without `sale_margin` |
| D-14 | **Customer segment from Odoo partner tags** (children of "Segmento"); sales targets from a spreadsheet keyed by Odoo login | Everything shown is visible in Odoo | A client segments by another field |
| D-16 | **Host: Streamlit Community Cloud** (owner, 2026-12-16) | €0, HTTPS, deploys on push, secrets store | Sleep/limits hurt demos, or Phase 9 needs a backend (then a small VPS) |
| D-17 | **Gold file delivered as a GitHub Release asset** per publish (tag `data-YYYY-MM-DD`); the repo commits only its manifest, and the app checks the sha256 (owner, 2026-12-16) | Binaries out of git history; releases = data versions | File grows past release-asset or host limits |
| D-18 | **Public GitHub repo from the first push** (owner, 2026-12-16), after a secret scan and a review of the file list | Hard constraint 10; the repo is part of the portfolio | — |
| D-15 | **Charts with `st.echarts_chart`** (ECharts 6.1 inside Streamlit), replacing Plotly (2026-12-14) | Chart data is testable in AppTest (`.spec`); chrome follows the viewer's light/dark mode in the browser; one fewer dependency; accessible names (`alt`); JSON specs suit the Phase 9 composer | A chart type ECharts can't draw without JavaScript |

---

## 5. Architecture

### 5.1 Overview (hybrid)

```
 LOCAL PC (only when refreshing the demo or in a live meeting)
 ┌──────────────────────────────────────────────────────────────────────────┐
 │ Docker: odoo:19.0 (127.0.0.1:8069) + postgres:16 (127.0.0.1:5433)        │
 │      ▲ writes (generator, kyd_* only)        │ reads (read-only API user) │
 │ generator/ plan → load → verify              ▼                            │
 │                          extract/ → data/bronze/*.parquet                 │
 │                          transform/ → silver → gold (data/warehouse/kyd.duckdb)
 │                          dq checks → publish (gold file + "data as of")   │
 └──────────────────────────────────────────────────────┬───────────────────┘
                                                        │ publish
                                                        ▼
 ALWAYS-ON HOST (Streamlit Community Cloud or a small VPS; chosen in Phase 6)
 ┌──────────────────────────────────────────────────────────────────────────┐
 │ Streamlit app (ES/EN): Hallazgos · Margen · Inventario · Cobranza ·       │
 │   Asistente (Phase 9) · Cómo funciona (Phase 10)                          │
 │   ├─ metrics/ (semantic layer) ──► kyd_gold.duckdb (read_only, sandboxed) │
 │   └─ Asistente → agent (router, validation, composer, traces)            │
 │                   └─ MCP server (semantic tools · specialized · SQL)      │
 └───────────────────────┬──────────────────────────────────────────────────┘
                         │ HTTPS + API key (only while the GPU server is up)
                         ▼
 ON-DEMAND GPU SERVER (Hostinger, billed hourly; fallback: CPU VPS)
 ┌──────────────────────────────────────────────────────────────────────────┐
 │ inference server (pinned) + open-weight model (pinned file hash)          │
 │ holds no data; started before a demo, destroyed after                     │
 └──────────────────────────────────────────────────────────────────────────┘

 Private only (never deployed): Claude Desktop ↔ same MCP server run locally;
 offline eval baselines and synthetic training data with a Claude API key.
```

| Component | Runs on | Notes |
|---|---|---|
| Odoo + Postgres | Local PC (Docker) | Live meetings only |
| Generator, extraction, transformation, DQ, publish | Local PC | When refreshing the demo |
| Gold DuckDB file | Built locally, **published** to the host | Frozen per publish; the app shows "data as of" |
| Dashboards + agent + MCP server | Always-on host | On Streamlit Community Cloud the MCP server runs in-process; on a VPS it can be its own service (streamable HTTP). Same code. |
| LLM | On-demand GPU server | HTTPS + API key. When off, the Asistente says so and offers suggested questions |

### 5.2 Asistente request flow (Phases 8–9)

1. The user asks a question (≤ 300 characters); rate limits per session and day.
2. The router prompt (static system prompt, tool catalog, few-shot examples
   = a cacheable prefix) plus the question; output constrained to the tool
   calls' JSON schema.
3. Pydantic validates the call; one repair attempt, then clarification or
   "out of scope".
4. Periods resolve against gold's `meta_freshness`; entity names by fuzzy
   lookup, passed as parameters.
5. The tool runs through MCP and returns rows, definition, period, filters.
6. **The composer** builds the answer: templated ES/EN headline, a table and
   an ECharts chart spec from the rows. Optional narration must pass the
   number-grounding check.
7. A trace is stored (question, tool call, validation, latencies, outcome).
8. The UI shows "¿Cómo respondí?": tool, arguments, definition, SQL.

---

## 6. Demo scope: company and planted insights

**Company:** Distribuidora Norteña de Insumos (DEMO), a fictitious distributor
of industrial and janitorial supplies in Monterrey. MXN, IVA 16%. Revenue is
always reported **before IVA**.

| Entity | Count |
|---|---|
| Warehouses | 3 (CEDIS Monterrey, Almacén Saltillo, Almacén León) |
| Sales teams / salespeople | 3 (Monterrey Metro, Norte, Bajío) / 7 |
| Product categories / products | 12 (AVCO, perpetual valuation) / 494 |
| Vendors / customers | 15 / 250 (segments: key, regular, occasional; terms immediate, 15, 30, 60 days) |
| History | 2025-01-02 → 2026-12-08: 12,291 orders, 60,949 lines, 4,079 purchase orders |

**The generator** (`generator/`): a seeded, deterministic plan (CSVs in
`data/scenario/`, simulated day by day to a fixed horizon, 2027-03-31, on the
Mexican working calendar), then a loader that replays it into Odoo through its
normal workflows up to a chosen date (`load-tx --until`, resumable via the
system parameter `kyd_demo.loaded_until`). Backdating approach:
[docs/phase2-spike-backdating.md](docs/phase2-spike-backdating.md). Plan
columns prefixed `sim_` are hidden behaviour, never loaded into Odoo.

**Planted insights:** the demo narrative and the ground truth for the agent
evals. Expected values as of 2026-12-08 (`data/scenario/plan_report.txt`);
all reproduced from gold by `metrics/insights.py` and its tests.

| # | Insight | Expected value | Eval question (ES) |
|---|---|---|---|
| I1 | Seasonality and growth | Dec–Jan at 75% of Sep–Nov; +11% YoY | "¿Cuáles son mis meses más fuertes?" |
| I2 | Margin erosion in Herramienta eléctrica | 29.2% → 10.2% gross margin | "¿Qué categoría ha perdido más margen?" |
| I3 | 80/20 | Top 20% of products = 81% of gross profit | "¿Qué productos generan la mayor parte de mi utilidad?" |
| I4 | Negative-margin products | 13 products in the last 90 days | "¿Estoy vendiendo productos con pérdida?" |
| I5 | Heavy-discount salesperson (Jorge Cantú) | #1 in revenue, 13.8% discount, margin 8 pp below the rest | "¿Qué vendedor da más descuento?" |
| I6 | Dead stock | 5.3M MXN without movement > 180 days | "¿Cuánto tengo en inventario sin movimiento?" |
| I7 | Receivables and late payers | 19.4M AR, DSO 52 days, 0.98M in 90+ | "¿Qué clientes me pagan más tarde?" |
| I8 | Churned key account | Materiales Arboledas stops 2026-06-15 (0.91M prior 6 months) | "¿Qué clientes dejaron de comprarme?" |
| I9 | Sales pacing vs. target | Monthly targets per salesperson (`data/targets/`) | "¿Cómo vamos contra la meta este mes?" |

**Answer-key definitions** (from `generator/plan_report.py`; reproduced by
`tests/metrics/test_metrics_answer_key.py`): DSO = open AR incl. IVA ÷
last-90-days invoiced incl. IVA × 90 (= 51.5); AR buckets Al corriente / 1-30
/ 31-60 / 61-90 / 90+ by days past due; stock age buckets 0-30 / 31-90 /
91-180 / 180+ by days since the last move; negative margin = products whose
margin over the last 90 days is < 0; Pareto = top 20% of products by gross
profit ÷ total positive gross profit.

---

## 7. Data pipeline reference

Commands and expected output: [user manual §3](user_manual.md#3-refresh-the-data-odoo--dashboards).
`run_pipeline.py --stage extract | transform | dq | publish | all | status`;
`all` stops at the first failure.

### 7.1 Extraction (`extract/`)

- **`OdooSource`** ([extract/sources.py](extract/sources.py)) refuses any
  non-read method. `Json2Source` (default; `POST /json/2/<model>/<method>`,
  bearer API key) and `XmlRpcSource` (same key as password; Odoo 14–19, so a
  client on 17/18 sets `ODOO_TRANSPORT=xmlrpc`). A `PostgresSource` may come
  later for clients who allow a read-only DB role.
- **Read-only API user** (`setup_extract_user.py`): group "KnowYourData -
  Extracción (solo lectura)" with read-only access on exactly the configured
  models and a 365-day key duration (Odoo 19 requires an expiry); user
  `kyd_extract`, no password. The first key is generated with `odoo shell` in
  the container (`--new-key` rotates it). **Client deployment:** `--skip-key`,
  and the client's admin creates the key in *Preferences → Account Security*.
- **Config per model** in [config/odoo_models.yaml](config/odoo_models.yaml)
  (21 models): fields, `optional_fields`, domain, batch size,
  `mode: snapshot` (`stock.quant`), `optional: true` (`product.value`, 19+).
  Incremental models may use only **stored** fields.
- Requests use `context={'lang': 'es_MX', 'active_test': False}`.
- **Incremental by `write_date`:** watermark = min(max write_date seen, run
  start − 15 min); Odoo stamps `write_date` with the transaction start, so the
  margin covers long transactions. Deletions: every run stores the full id
  list per model in `bronze/_ids/`; silver drops missing ids.
- **Output:** `data/bronze/<model>/run=<run_id>/part-00000.parquet` (raw,
  immutable, written to `.tmp` then renamed; `False` → null; many2one →
  `<field>` + `<field>_name`; datetimes UTC). `_source.json` refuses to mix
  Odoo instances in one data folder (a client uses its own `KYD_DATA_DIR`).
- Runs are logged in `data/warehouse/ops.duckdb` (`pipeline_runs`,
  `extract_log`, `watermarks`).

### 7.2 Silver and gold (`transform/`)

- **Silver** is generated from the extraction config
  ([transform/silver.py](transform/silver.py)): the latest version of each id
  across bronze runs, restricted to the latest id list; snapshot models take
  the latest run. `silver.meta_counts` holds rows vs. Odoo's id count.
- **Gold** = SQL files in [transform/sql/gold/](transform/sql/gold/), run in
  order by [transform/build.py](transform/build.py). UTC datetimes become
  local business dates through a session-only `local_date()` macro
  (`ODOO_TIMEZONE`). Parameters are filled by name.

| Table | Grain | Key columns / notes |
|---|---|---|
| `meta_freshness` | 1 row | `data_as_of` = last day with a posted customer invoice or confirmed order. **Every period resolves against it**, not the wall clock |
| `dim_date` | day | year, quarter, month, names ES/EN, `year_month`, `year_quarter`, ISO weekday |
| `dim_product` | variant | code, name, category, list price, AVCO cost |
| `dim_customer` | commercial partner | city, state, **segment** (tag under "Segmento"), payment term, salesperson, first/last invoice |
| `dim_salesperson`, `dim_team`, `dim_warehouse`, `dim_vendor` | | names come from here only |
| `fact_sales_line` | posted customer invoice line (credit notes negative) | revenue = the line's GL balance; gross, discount; **cost per D-13**, `cost_source`; `gross_margin`; warehouse from the sales order |
| `fact_ar_invoice` | customer invoice / credit note | amounts incl. IVA; `paid_date`; days to pay / paid after due; `days_past_due` + `aging_bucket` as of `data_as_of` |
| `fact_inventory_snapshot` | product × warehouse × **month end**, plus the data date (`is_current`) | value = qty × company-wide AVCO; `last_move_date`, `aging_bucket` |
| `fact_purchase_line` | confirmed PO line | vendor, dates, warehouse, quantities, price |
| `targets_monthly` | month × salesperson | from `KYD_TARGETS_CSV`, matched by login |

Gold holds facts and dimensions only; ratios live in the semantic layer, so
they're always ratios of sums.

### 7.3 Data quality and publish

- **40 DQ checks** ([tests/dq/](tests/dq/)), results stored in `ops.duckdb`:
  - 32 source reconciliations, valid for any Odoo: silver = Odoo's id counts;
    keys unique and foreign keys resolve; **monthly revenue = posted invoice
    totals to the centavo**; cost = GL COGS lines; AR = open receivable
    lines; today's stock = Odoo's quants; margins within −100%…95%; target
    logins match users.
  - 8 answer-key checks (demo only; skipped without `data/scenario/`).
- **Build/swap:** silver and gold build into `kyd_build.duckdb`, swapped in as
  `kyd.duckdb` only after DQ passes. A failed build leaves the live file
  untouched; a Windows file lock stops the swap with a clear message.
- **Publish** ([metrics/publish.py](metrics/publish.py)): gold tables only
  into `data/publish/kyd_gold.duckdb` (~8 MB), keeping the `gold.` schema so
  the same SQL runs on both files; `meta_freshness` gains `published_at_utc`;
  `kyd_gold.manifest.json` has data date, row counts, size, sha256. The app
  finds it through `KYD_DUCKDB_PATH` (default: that path).

---

## 8. Semantic layer and agent design

### 8.1 Principles

- **Semantic layer first:** `metrics/` defines every metric (formula, grain,
  filters, units, ES/EN definition) and its dimensions. Dashboards, MCP tools
  and evals all use it. **No SQL in the dashboard pages.**
- **Tools generated from the semantic layer:** a new metric is a new
  capability without new tool code.
- **Small, typed outputs:** enums wherever possible (metrics, dimensions,
  periods, and the teams/categories/warehouses from gold injected at startup);
  the router's JSON schema is generated from the MCP tool list.
- **Numbers never pass through the LLM unchecked** (D-09).

### 8.2 `metrics/` (built)

```python
from metrics import MetricsEngine, Query, Insights
engine = MetricsEngine.open("data/publish/kyd_gold.duckdb")
r = engine.run(Query(metrics=["ingreso_neto", "margen_pct"], by=["vendedor"], period="ytd"))
r.rows, r.period, r.sql, r.params          # DataFrame, resolved period, the SQL and its parameters
Insights(engine).dead_stock().headline.es  # 'Tienes 5.34 M MXN (32% del inventario) sin movimiento ...'
```

- **Definitions** ([metrics/definitions/](metrics/definitions/), YAML, ES/EN):
  `facts.yaml` (6 facts; kind decides how a period applies: **flow** = rows
  dated inside it; **balance** (cxc) = rows open at its end; **snapshot**
  (inventario) = latest snapshot on or before its end), `dimensions.yaml`
  (producto, categoria, cliente, segmento, vendedor, equipo, almacen,
  proveedor, mes, trimestre, anio), `metrics.yaml` (27 metrics: **base** =
  fact + expr, optional where/window; **ratio** = [numerator, denominator] ×
  scale, may cross facts, e.g. `avance_meta_pct`, `dso`).
- **Engine** ([metrics/engine.py](metrics/engine.py)): a pydantic `Query`
  (metrics, `by` ≤ 3 dims, filters, period or start/end, top, sort, `compare`
  ∈ {periodo_anterior, anio_anterior}) is checked against the catalog, grouped
  into one CTE per (fact, window), joined on dimensions. **Only catalog names
  are written into SQL; every request value is a `?` parameter** (tested with
  injection text). The `Result` carries rows, column metadata, period,
  definitions, SQL, params. Comparisons add `_comp` and `_delta` columns
  (relative for MXN/qty/count; points or days for pct/days).
- **Periods** ([metrics/periods.py](metrics/periods.py)): `mes_actual`,
  `mes_anterior`, `trimestre_actual`, `trimestre_anterior`, `ytd`,
  `anio_anterior`, `ultimos_3m` (90 days), `ultimos_12m` (365 days), `todo`;
  resolved against `data_as_of`; "actual" periods run to the data date.
  Custom ranges (`custom_period`) exist for the dashboards' date picker only.
- **Insights** ([metrics/insights.py](metrics/insights.py)): one function per
  planted insight, each returning an `InsightResult` (table, `summary`, ES/EN
  headline, definition, every SQL run). Aggregates go through the engine;
  per-product/customer lists use parameterized SQL grouped by id.
  `pareto_products` and `negative_margin_products` also take a `Period` and
  dimension `filters`; `dead_stock` takes `filters` on the inventory fact
  (almacen, categoria, producto), which narrow its share's denominator too;
  `ar_aging` and `late_payers` take `filters` on the receivables fact
  (vendedor, equipo, segmento, cliente; DSO included), and
  `churned_customers` on the sales lines.

  | # | Function | Definition |
  |---|---|---|
  | I1 | `seasonality_yoy` | Closed months only. Dec–Jan average ÷ Sep–Nov average; YoY over the same closed months |
  | I2 | `margin_trend(grain, by)` | Margin % per period; the category with the biggest drop (pp), first to last period |
  | I3 | `pareto_products(period=todo)` | Top 20% of products by gross profit ÷ total positive gross profit (NaN when none is positive) |
  | I4 | `negative_margin_products(period=ultimos_3m)` | Products whose summed margin over the period is < 0 |
  | I5 | `discount_by_salesperson` | Revenue rank, discount %, margin %, margin gap vs. the rest (pp) |
  | I6 | `dead_stock(min_days=180, as_of)` | Stock value with no movement for more than `min_days` |
  | I7 | `ar_aging(by)`, `late_payers` | Aging buckets; late payers = amount-weighted days paid after due over 365 days (≥ 3 invoices), plus overdue balance |
  | I8 | `churned_customers(inactive_days=90, min_prior_revenue=100_000)` | No invoice in `inactive_days`; prior revenue = the 180 days before the last invoice |
  | I9 | `sales_pacing(by, month)` | MTD vs. target; projection = MTD ÷ working days elapsed × working days in the month (Mon–Sat) |

### 8.3 Tool catalog (MCP server, Phase 7)

| Tool | Kind | Arguments | Returns |
|---|---|---|---|
| `list_metrics` | generic | — | metrics and dimensions with definitions (ES/EN) |
| `query_metric` | generic, generated | metric(s), dimensions, filters, period, top N, sort; all enums | rows + definition + resolved period |
| `data_freshness` | generic | — | data as of, date range |
| `pareto_products` | I3 | period | cumulative profit share, SKUs for 80% |
| `margin_trend` | I2 | grain, period, category/team | time series |
| `negative_margin_lines` | I4 | period, top N | products sold below cost |
| `dead_stock` | I6 | min days ∈ {90, 180, 365}, top N | SKUs and value at risk |
| `ar_aging` | I7 | by ∈ {total, cliente, vendedor} | aging buckets |
| `churned_customers` | I8 | inactive days, min prior revenue | customers who stopped buying |
| `sales_pacing` | I9 | by ∈ {equipo, vendedor}, month | MTD vs. target, projected close |
| `run_sql` | sandboxed SQL | one SELECT over gold ([§8.4](#84-sandboxed-sql-tool)) | rows (capped) + the executed SQL |
| `clarify` | meta | missing ∈ {periodo, dimensión, cliente, métrica} | templated question |
| `fuera_de_alcance` | meta | reason ∈ {sin_datos, no_analítico, escritura, ofensivo} | templated refusal + suggestions |

The router prefers semantic and specialized tools; `run_sql` is the fallback,
and the evals measure how often it's used. **Router:** a static Spanish
system prompt, the tool catalog and 10–20 few-shot examples (ES/EN,
Monterrey phrasing, typos); output JSON constrained to the tool-call schema.
**Composer:** per-tool ES/EN templates and an ECharts spec from the rows;
optional narration ≤ 2 sentences, dropped if any number isn't in the tool
output. The answer language follows the UI toggle.

### 8.4 Sandboxed SQL tool

Free SQL is allowed in public **because the only thing it can reach is the
published gold file** (synthetic, a copy, read-only). The tool enforces:

- A **read-only connection** to `kyd_gold.duckdb`, separate from the dashboards'.
- **No external access:** `enable_external_access = false` (no files, URLs,
  `ATTACH`, `COPY ... TO`), extension autoload/autoinstall off,
  `lock_configuration = true` after setup.
- **Parsed and validated** with sqlglot (DuckDB dialect): exactly one `SELECT`
  (CTEs allowed); gold allowlist only; no file-reading table functions; no
  `PRAGMA`, `SET`, `INSTALL`, `LOAD`, `ATTACH`, `COPY`.
- **Limits:** forced `LIMIT` (e.g. 500), low `memory_limit` and `threads`,
  a query timeout.
- **Transparency:** the SQL is shown in "¿Cómo respondí?" and traced.
- **Red-team tests in CI:** reading files or env vars, `ATTACH`,
  multi-statements, writes, huge cross joins, injection hidden in product names.

Client deployments run it on the client's infrastructure, or disable it by flag.

### 8.5 Model selection and GPU exploration (Phase 8)

1. **GPU spike (Hostinger, hourly, on demand):** pinned inference server
   (llama.cpp `llama-server` or vLLM). Measure cold start to first token, warm
   p50/p95, cost per demo hour, and whether start/stop is scriptable via API.
   Candidates: 7–14B instruct models with good tool calling and SQL, plus 3–4B
   for comparison.
2. **Fallback:** a CPU VPS with a 2–4B GGUF Q4 model and grammar-constrained
   routing; then `run_sql` disabled or limited.
3. **Bake-off** on our eval set, Claude as an offline upper bound only:
   `agent/evals/golden_routes.yaml` (≥ 80 questions, ~70% ES), 
   `golden_answers.yaml` (gold numbers incl. I1–I9), `redteam.yaml` (≥ 30).
   Thresholds: tool selection ≥ 90%, exact arguments ≥ 85%, `run_sql` correct
   ≥ 80%, red-team 100%, schema-valid 100%, warm p50/p95 ≤ 6 s / 12 s.
   Results in `docs/model-bakeoff.md` and the "Cómo funciona" page.

---

## 9. Dashboards

Run: [user manual §4](user_manual.md#4-open-the-dashboards). Reads only
`data/publish/kyd_gold.duckdb` (or `KYD_DUCKDB_PATH`), read-only.

**Design (approved 2026-12-11; charts changed to ECharts 2026-12-14, D-15):**
- Streamlit 1.68.0 (pinned), `st.navigation` with pages in `nav.PAGES`.
- Filters sit in one row at the top of each page. The sidebar holds only the
  language toggle, the navigation and the "data as of" stamp.
- Every chart has a table view and a "¿Cómo se calcula?" panel (definition,
  period, the exact SQL and parameters).
- Hallazgos has no filter row: its cards use each insight's default period, as
  in the answer key.

**Code** ([dashboards/](dashboards/)):
- `app.py`: shell (wide layout, sidebar, navigation). No global `page_title`,
  so each page names its browser tab.
- `core/data.py` (cached read-only connection; `query()`, `insight()`),
  `i18n.py` (all UI strings as (es, en) pairs; `t()`, `tx()`), `fmt.py`
  (money $19.38 M, %, pp, dates), `theme.py` (palette roles),
  `charts.py` (`hbar`, `columns`, `emphasis_lines`, `pareto` → `Chart(spec,
  height)`), `filters.py`, `widgets.py` (page header, KPI tile, `show_chart`,
  `chart_card`, `table_card`, how-computed panel), `nav.py`.
- `pages/hallazgos.py` (4 KPIs + the I1–I9 cards), `pages/margen.py`,
  `pages/inventario.py` and `pages/cobranza.py` (snapshot / balance at the
  data date: no period selector).

**Chart rules (dataviz method):**
1. Pick the form first; a single number is a KPI tile, not a chart.
2. Colour by job. Ranked bars in one hue; emphasis = accent + gray
   (`deemph`); ordinal ramps (`ar_ramp`, `stock_ramp`) for aging buckets.
   No dual axes, no pies.
3. **Where colours come from:** Streamlit's chart theme draws the chrome
   (text, axes, grid, tooltips) in the viewer's mode; a series without a
   colour takes the first slot of `chartCategoricalColors` in
   `.streamlit/config.toml`, which must equal `theme.LIGHT/DARK.series` (a
   test checks it). Only role colours are set in `charts.py`.
4. Validate any new palette with the dataviz skill's `validate_palette.js`,
   in light mode and in dark mode (on `#0e1117`); then update `theme.py` and
   `config.toml` together.
5. Bars ≤ 20 px, value label at the tip; 2 px lines; label only the values
   that matter.
6. Every chart gets `alt=` = its takeaway (Hallazgos: the insight's headline),
   never the chart type.
7. Have the owner look at the rendered page before calling it done.

**Tests** ([tests/dashboards/](tests/dashboards/), AppTest, no browser):
every page in ES and EN with no exceptions and no Spanish UI text in EN;
every chart has an `alt`; KPI tiles and chart data equal the engine (and
hand-checked fixture values); Margen filters and periods; the KPI check on the
published file (skipped if absent); `fmt` and `charts` unit tests. The fixture
gold ([tests/fixture_gold.py](tests/fixture_gold.py), shared with
`tests/metrics/`) is written to `temp_files/pytest/kyd_fixture_gold.duckdb`
and passed through `KYD_DUCKDB_PATH`.

---

## 10. Security and threat model

| Threat | Mitigation |
|---|---|
| Compute abuse on the LLM | GPU only on demand; per-session and daily caps; input ≤ 300 chars; one request at a time; timeouts |
| Unauthorized use of the GPU endpoint | HTTPS + API key in the hosting secret store; server torn down after each demo; optionally a Cloudflare Tunnel |
| Prompt injection / jailbreak | Schema-constrained output; read-only tools; templated answers; narration off by default + number grounding; red-team suite in CI |
| SQL abuse via `run_sql` | The sandbox in [§8.4](#84-sandboxed-sql-tool) |
| Data exposure | The public host holds only the synthetic gold file: no Odoo, bronze, silver or credentials |
| Odoo exposure | Local only (ports bound to 127.0.0.1); never published |
| Secrets in the public repo | `.env` git-ignored; `.env.example` only; `gitleaks` pre-commit + CI; separate keys per service |
| Reputational outputs | Templates; narration feature-flagged; offensive requests → `fuera_de_alcance`; traces reviewed |
| Client data privacy | Client deployments run model and data on the client's infrastructure |

---

## 11. Infrastructure and cost

| Item | Option | Cost model | Status |
|---|---|---|---|
| Always-on dashboards + agent | Streamlit Community Cloud (free) or a small VPS | €0 / ~€5–12 a month | Phase 6 |
| LLM inference | Hostinger GPU server, hourly, on demand | Per hour while a demo runs | Phase 8; re-check prices first |
| LLM fallback | CPU VPS (e.g. Hetzner CX33 / CAX21, ~€8–11/month), 2–4B model | Monthly | Only if the GPU option fails |
| Odoo + pipeline | Local PC | €0 | — |
| Backups | Local `backups/` (+ optional R2 free tier) | €0 | Local backups exist |
| Domain | `knowyourdata.<tld>` (optional) | ~$10–20 a year | Open question |

- **On-demand GPU procedure** (scripted in Phase 8): start the server via the
  Hostinger API or panel → it pulls the pinned image and model → health check
  → update the app's endpoint secret → demo → stop or destroy. Document cold
  start and cost per demo.
- **CI/CD (Phase 10):** GitHub Actions with ruff, mypy, unit tests, DQ tests on
  the fixture gold, the SQL red-team suite, gitleaks. Router evals manual or
  nightly while the GPU is up.

---

## 12. Roadmap

Each phase ends with runnable code, a README update and its known limitations.

**Done:** Phase 1 (2026-12-09), Phase 2 (2026-12-10), Phase 3 (2026-12-10),
Phase 4 (2026-12-11), Phase 5 (2026-12-16). See [§17](#17-session-log).

Phase 5 delivered Hallazgos (landing), Margen, Inventario and Cobranza, each
running on the published gold file with numbers equal to the `metrics/`
tests. The owner closed its scope there: Avance vs meta moves to Phase 10
(optional) and the Asistente page is built in Phase 9; both specs are in
[docs/phase5-deferred-pages.md](docs/phase5-deferred-pages.md).

### Phase 6 — Publish and hosting (plan proposed)

Choose the always-on host; publish `kyd_gold.duckdb` with its "data as of";
deploy. Steps 6.1–6.5 and the decisions D6-a…c are in [§2.1](#21-resume-here).
**Done when:** a public URL serves the dashboards with the PC off.

### Phase 7 — MCP server

Tools generated from `metrics/`, specialized tools, the sandboxed `run_sql`;
in-process and streamable-HTTP transports; the private profile works from
Claude Desktop. **Done when:** MCP Inspector lists the tools; each tool's
output equals the dashboard number (pytest); the SQL red-team suite passes.

### Phase 8 — LLM: GPU exploration, router, bake-off

[§8.5](#85-model-selection-and-gpu-exploration-phase-8), ending with a GPU vs.
CPU decision. **Done when:** the chosen model meets the thresholds, and
start/stop is scripted and documented with its cost per demo.

### Phase 9 — Asistente, agent API, guardrails, observability

The Asistente page (chip design in
[docs/phase5-deferred-pages.md](docs/phase5-deferred-pages.md)): "¿Cómo respondí?",
charts, suggested questions, an offline state; rate limits, traces, an
Observabilidad page. **Done when:** the hosted app answers I1–I9 correctly
while the GPU server is up; red-team pass rate 100%; traces visible.

### Phase 10 — Launch polish

"Cómo funciona" page (architecture, security, bake-off), demo scripts (draft
in the [user manual §9](user_manual.md#9-presenting-the-demo)), CI
workflows, a backup restore drill. Optional: the Avance vs meta page (I9),
spec in [docs/phase5-deferred-pages.md](docs/phase5-deferred-pages.md).

### Phase 11 — Extras (in order)

1. A weekly "Hallazgos" batch agent (changes and anomalies).
2. LoRA distillation of a smaller router model.
3. "Living company": a daily generator plus incremental pipeline (needs Odoo hosted).
4. Lakehouse touches: bronze on object storage; dbt-duckdb lineage.
5. AWS migration as a documented exercise.

---

## 13. Version facts

Verify each pending item at the start of its phase and record it in the
session log.

**Verified:** Odoo 19.0-20261203 Community (Docker `odoo:19.0`); Python 3.14;
DuckDB 2.0.1, pyarrow 26.0.1, pydantic 2.14.4, Streamlit 1.68.0 (ECharts 6.1
inside; `st.echarts_chart`, `st.navigation`, `AppTest` with
`at.echarts_chart`, agent API `--server.enableAgentApi`).

**Odoo 19 specifics (portability):**
- No `stock.valuation.layer` (Odoo ≤ 18 has it): valuation lives on
  `stock.move` (`value`, `remaining_value`), `stock.quant.value` and
  `product.product`; cost history in `product.value`, whose zero-cost anchors
  are dated year 1 (returned as `'1-01-01 00:00:00'`).
- JSON-2 API: `POST /json/2/<model>/<method>`, `Authorization: bearer <key>`,
  `X-Odoo-Database`; body = method kwargs + `ids` + `context`; unknown model
  → 404. The API key also works as the XML-RPC password (Odoo 14+). XML-RPC
  and JSON-RPC are deprecated in 19.
- Non-admin API keys **must expire**, capped by the max
  `res.groups.api_key_duration` of the user's groups (1 day if unset).
- Renamed fields: `res.users.group_ids` (was `groups_id`),
  `res.groups.privilege_id` (was `category_id`).
- Anglo-saxon COGS: customer invoices carry `display_type = 'cogs'` line
  pairs ("perpetual at invoicing").
- Translatable fields are stored per language; a write without `lang` changes
  only en_US.

**Pending:**

| Item | Current understanding | Phase |
|---|---|---|
| Streamlit Community Cloud | Free tier limits, private apps, secrets, file size for `kyd_gold.duckdb` | 6 |
| MCP Python tooling | `fastmcp` / `mcp` change quickly: pin exact versions, read changelogs | 7 |
| DuckDB sandbox settings | `enable_external_access`, `lock_configuration`, `autoload_known_extensions`, `memory_limit` behave as described in the pinned version | 7 |
| Inference server | llama.cpp `llama-server` (OpenAI-compatible, JSON-schema output, prompt cache) or vLLM; pin the release/image digest | 8 |
| Hostinger GPU servers | Hourly billing confirmed (2026-12-10); check GPU types, prices, region, API start/stop, cold start | 8 |

---

## 14. Project layout

```
common/            settings (.env), logging, XML-RPC Odoo client (read-only by default)
config/            odoo_models.yaml (models/fields to extract)
docker/            docker-compose + entrypoint that writes odoo.conf from .env
generator/         synthetic data: config, catalog, planners, Odoo loaders, verification
extract/           OdooSource (json2 / xmlrpc), bronze writer, ops log, runner
transform/         silver builder, gold SQL (sql/gold/*.sql), build/swap, DQ runner
metrics/           semantic layer: definitions/*.yaml, catalog, periods, engine, insights, publish
dashboards/        Streamlit app: app.py, core/ (data, i18n, fmt, theme, charts, filters,
                   widgets, nav), pages/ (hallazgos, margen, inventario, cobranza)
.streamlit/        config.toml (no usage stats, minimal toolbar, chart palettes per mode)
tests/             fixture_gold.py (shared hand-checked gold); test_extract.py;
                   dq/ (checks on the built warehouse); metrics/ (fixture + answer key);
                   dashboards/ (AppTest pages, fmt, charts)
docs/              design notes (backdating findings, ADRs)
bootstrap_odoo.py, check_odoo.py, run_generator.py, setup_extract_user.py,
run_pipeline.py, reset_demo_db.py, backup_demo_db.py   CLIs (see user_manual.md §11)
user_manual.md     the owner's runbook: Odoo → pipeline → dashboards, demo scripts
data/, backups/, temp_files/   generated data, dumps, scratch (git-ignored)
```

Planned: `agent/` (mcp_server/, router/, composer/, evals/). Databases:
`kyd_demo` is the demo; `kyd_spike` is a scratch database.

---

## 15. Working agreements

These apply to everyone working on the repo, including AI assistants.

- **Before writing large amounts of code**, propose the approach and
  tradeoffs and wait for confirmation.
- **Flag anything Odoo-version-dependent** and say how to verify it; **call
  out portability impacts** for Odoo 17, 18 and 19.
- **Give the commands to run and the expected output** for each step, in the
  `python <script>.py` form (env `env_kyd` active), and keep [user_manual.md](user_manual.md)
  current when a command or expected output changes.
- Respect the [hard constraints](#3-hard-constraints). Never add a paid API to
  the public path; the only free-SQL capability is the sandboxed `run_sql`.
- Small increments; every session ends runnable. Update Status, §2.1, Known
  limitations and the Session log.
- **Environment:** Python from conda env `env_kyd`; scratch files in
  `temp_files/`; no personal or machine-specific paths in committed files.
- **Streamlit work:** invoke `developing-with-streamlit` first (§2.1), read
  the reference its routing table names, and check changes in the running app
  with the agent API before reporting them done.
- **Code style:** Python 3.11+, type hints, docstrings; `logging`, not prints,
  in library code; ruff-clean; pytest. Prefer simple, explainable logic:
  prospects' technical staff and hiring managers will read this code.
- Conventional commits. Never commit secrets or generated data (`data/`,
  `*.duckdb`, `*.parquet`, `backups/` are git-ignored).
- UI text: Spanish by default with an English toggle; code, comments, docs in
  English.
- Pin versions: requirements, image digests, inference-server release, model
  file hashes.

---

## 16. Known limitations

**Odoo data and generator (demo only)**
- No returns, partial deliveries or inter-warehouse transfers; short lines ship
  the available quantity (lost sales in `lost_sales.csv`).
- The opening stock posts no journal entry (Odoo 19 perpetual-at-invoicing
  valuation), so the inventory GL account starts at 0; stock value comes from
  quants/moves, which are correct.
- Vendor bills are per vendor and receipt day (one bill can span POs) and are
  paid in full 30 days later. Payments share the default Bank journal.
- The loader takes ~20–30 s per working day (4 hours for the full history).
- Salespeople are users without passwords. `res.partner.team_id` needs CRM, so
  customers carry only the salesperson.
- Odoo's own records ("60 Days" payment term) come back in English even with
  `lang=es_MX`; it shows in `late_payers.plazo`.
- Re-running `plan-master` from the fixed config isn't checked for
  byte-identical output (§2.1 open item).

**Extraction**
- Single company: a multi-company client needs `allowed_company_ids` in the
  context and the companies on the user.
- `stock.quant.value` is hidden from the extraction user: inventory value =
  qty × AVCO (matches Odoo for AVCO products).
- The 15-minute lookback assumes no transaction runs longer and clocks within
  a few minutes.
- Bronze grows by one folder per model and run (id lists ~1.2 MB per run);
  compaction is a later task.
- `setup_extract_user.py` generates the key through `docker compose exec`, so
  it only works with this repo's Docker setup; clients use `--skip-key`.

**Silver / gold / semantic layer**
- **Inventory value is Odoo 19-specific** (`stock.move.value`): a client on
  17/18 needs an alternative `40_fact_inventory_snapshot.sql`.
- Single currency, single company.
- AR "as of" a past date and the AR balance (`amount_total` of open invoices)
  are exact only without partial payments (true in the demo).
- Team: `fact_sales_line.team_id` is historical (per invoice); targets use the
  salesperson's current team, so `avance_meta_pct` by equipo mixes the two
  after a team change. `dim_team` includes Odoo's own teams ("Sitio web");
  pages list only teams with sales.
- Lines without a sales order get no warehouse and today's product cost (none
  in the demo).
- Targets count the months that **start** inside a period: `mes_actual`
  compares month-to-date sales with the full month's target (pacing is I9);
  rolling periods can leave out a partial month's target.
- Cross-fact joins match on dimension values; NULL on both sides doesn't pair.
  Fixed windows (`dso`, `dias_inventario`) can't be split by time.
- **The engine groups by display name**, so duplicate names in a client's
  Odoo would merge (unique in the demo; insight lists group by id). Fix: a
  code+name dimension.
- I9 working days are Mon–Sat without holidays (`config/holidays.csv` later).
  I5's default period is `ytd` (the answer key uses `todo`). I8 measures to
  the last invoice (Arboledas 0.909M vs. the plan's 0.91M). Late payers need
  ≥ 3 paid invoices in 365 days (a defaulter shows in `ar_aging` instead).
- Answer-key tests are skipped when gold's data date differs from
  `plan_report.txt`; regenerate it with `run_generator.py report --as-of`.
- `kyd.duckdb` and `ops.duckdb` must not be open in another program during a
  run (Windows file locks).

**Dashboards**
- AppTest and the agent API don't render: layout, colours and dark mode are
  checked by the owner in the browser.
- Role colours (gray, ramps, total line) are chosen on the server from
  `st.context.theme.type`, which can be stale on a session's first run or
  right after the viewer switches appearance, until the next rerun. Chart
  chrome and the accent follow the mode immediately.
- ECharts can't run JavaScript formatters: tooltips and labels are pre-built
  strings, and the Pareto tooltip shows the cumulative % only (product names
  are in the table view).
- ruff, ty and mypy aren't installed in `env_kyd`, so the code isn't linted or
  type-checked yet.
- The published file isn't uploaded anywhere yet (Phase 6).
- Sales pacing vs target (I9) shows only as the Hallazgos card; it has no
  detail page (deferred, see Phase 10) and so no "Ver detalle" link.
- Inventario's filter lists show warehouses and categories with stock at the
  data date; one emptied since then can't be picked. Days of inventory with
  a warehouse filter use that warehouse's cost of sales (by the sales order's
  warehouse), so a warehouse that stocks but rarely ships shows a very high
  number (e.g. the fixture's Saltillo, 1,500 days).
- The engine returns NULL, not 0, for a filtered sum with no rows; Inventario
  and Cobranza show such tiles as $0 when the base (stock, balance) exists.
- Cobranza's filters cut receivables by the salesperson and team **on each
  invoice**; churned customers by those on each **sales line** (the same in
  the demo). Its filter lists come from sales, so a salesperson with open AR
  but no sales ever wouldn't be listed (none in the demo). With the default
  thresholds (3+ paid invoices, 100,000 MXN prior sales) a narrow filter can
  leave the late-payer and churn cards empty; they say "no data".

---

## 17. Session log

| Date | Phase | Done | Key facts / decisions |
|---|---|---|---|
| 2026-12-07 | Planning | Architecture and plan | — |
| 2026-12-09 | 1 | Docker Odoo 19 + Postgres, bootstrap, 23 readiness checks | Odoo 19 valuation layout; use 127.0.0.1 |
| 2026-12-09/10 | 2 | Generator: master data, transaction plan + answer key, loader, 20-check reconciliation, backup/restore; full load to 2026-12-08 | Backdating approach A; `round_globally`; fixed vendor bills and AVCO reset during the load |
| 2026-12-10 | Planning | README becomes the master plan | Hybrid deployment; on-demand GPU; tools from the semantic layer; sandboxed SQL over gold |
| 2026-12-10 | 3 | Read-only API user; 21-model config; JSON-2 + XML-RPC sources; watermarks, id lists, ops log | 551k rows in ~85 s; totals = answer key |
| 2026-12-11 | 4 | Silver, gold star schema, 40 DQ checks, build/swap (4a); `metrics/` engine, 27 metrics, periods, publish (4b-1); insights I1–I9 (4b-2) | D-13, D-14; fixed double-encoded names; every planted insight reproduced from gold |
| 2026-12-11 | 5a | Phase 5 design approved; app shell, shared core, Hallazgos, Margen; Streamlit agent skills installed; `tests/dashboards/` + shared fixture gold | AppTest calls `format_func` outside the run (fixed); Pareto 0/0 → NaN + "no data" |
| 2026-12-14 | 5a | Charts ported from Plotly to `st.echarts_chart` (D-15); palette in `config.toml` per mode; `alt` on every chart and table; tests check chart data = engine; agent-API check on real data (ES/EN, filter) clean; README trimmed for handoff; `user_manual.md` written for the owner. 174 tests pass | Global `page_title` removed (it overrode per-page tab titles); Plotly dropped from requirements |
| 2026-12-16 | 5a → 5b | Owner's visual review of Hallazgos and Margen passed (no changes). 5b plan approved: Inventario → Cobranza → Avance vs meta → Asistente shell, with page contents, filters and the needed `filters` arguments on `dead_stock`, `ar_aging`, `late_payers` | The unbuilt pages' specs now live in `docs/phase5-deferred-pages.md` |
| 2026-12-16 | 5b | **Inventario** page: `dead_stock(filters=)` (generic `_fact_filters`), `filter_row` without a period, `table_card`; 9 new tests (183 pass); `--stage all` green; agent-API check on real data (ES/EN, León filter) clean: dead stock $5.34 M of $16.89 M | Snapshot pages read at `start = end = data_as_of`; filter values listed from `valor_inventario`, not sales |
| 2026-12-16 | 5b | Owner's visual check of Inventario passed. **Cobranza** page: `filters` on `ar_aging`, `late_payers`, `churned_customers` (empty results no longer crash `late_payers`; `ar_aging` builds its bucket table without `pivot_table`); 11 new tests (194 pass); `--stage all` green; agent-API check on real data (ES/EN, Norte filter) clean: AR $19.38 M, overdue $5.12 M, 90+ $0.98 M, DSO 52 = answer key | "Al corriente" translated in charts/tables (EN "Current"); churn filters added beyond the plan (see §2.1) |
| 2026-12-16 | 5 → 6 | Owner closed Phase 5 at four pages (Hallazgos, Margen, Inventario, Cobranza); Avance vs meta and the Asistente shell deferred with their specs in `docs/phase5-deferred-pages.md`. Phase 6 plan written in §2.1 (steps 6.1–6.5) | Awaiting the owner's approval and decisions D6-a host, D6-b gold-file delivery, D6-c repo visibility; Cobranza's visual check not yet confirmed |
| 2026-12-16 | 6 | Owner approved the Phase 6 plan: Community Cloud (D-16), gold file via GitHub Releases (D-17), public repo (D-18); repo created by the owner. First-commit file list (97 files) and secret scan clean; `.vscode/`, `.claude/` ignored; push commands given to the owner | Commits and pushes are done by the owner |

---

## 18. Open questions

1. Always-on host: Streamlit Community Cloud vs. a small VPS (Phase 6).
2. Domain TLD (`.com` / `.mx` / `.com.mx` / `.io`).
3. GPU type and inference server (llama.cpp vs. vLLM); whether Hostinger's API
   can script start/stop (Phase 8).
4. Is Odoo's native AI/MCP server available in Community 19? Positioning:
   "Odoo's MCP gives AI access to records; KnowYourData gives it access to
   business definitions."

---

## 19. References

- Odoo 19 external API (JSON-2): https://www.odoo.com/documentation/19.0/developer/reference/external_api.html
- Odoo Docker image: https://hub.docker.com/_/odoo
- Streamlit `st.echarts_chart`: https://docs.streamlit.io/develop/api-reference/charts/st.echarts_chart
- Streamlit agent skills: https://docs.streamlit.io/develop/api-reference/cli/skills
- FastMCP: https://gofastmcp.com · MCP Python SDK: https://pypi.org/project/mcp/
- llama.cpp server: https://github.com/ggml-org/llama.cpp/tree/master/tools/server
- DuckDB security: https://duckdb.org/docs/stable/operations_manual/securing_duckdb/overview
- sqlglot: https://github.com/tobymao/sqlglot
- Hostinger VPS / GPU: https://www.hostinger.com/vps-hosting
