# KnowYourData demo: user manual

How to run the whole demo on your PC, from Odoo to the dashboards, and how to
present it. Every command runs from **Anaconda PowerShell Prompt** (Start
menu → Anaconda PowerShell Prompt) in the project folder, with the `env_kyd`
conda environment active.

Before your first command in a new window, run:

```powershell
conda activate env_kyd
cd <path to>\KnowYourData
```

After that, `python <script>.py` runs a script with the project's Python
(3.14). If you open a new window, run those two lines again. If `python`
isn't found, or an import fails with `ModuleNotFoundError`, the environment
isn't active: run `conda activate env_kyd`.

---

## Contents

1. [Quick start: show the demo (Odoo already loaded)](#1-quick-start-show-the-demo-odoo-already-loaded)
2. [Start and stop Odoo](#2-start-and-stop-odoo)
3. [Refresh the data: Odoo → dashboards](#3-refresh-the-data-odoo--dashboards)
4. [Open the dashboards](#4-open-the-dashboards)
5. [Check that everything is right](#5-check-that-everything-is-right)
6. [Move the demo forward to a later date](#6-move-the-demo-forward-to-a-later-date)
7. [Backups and restore](#7-backups-and-restore)
8. [Rebuild everything from zero (new PC)](#8-rebuild-everything-from-zero-new-pc)
9. [Presenting the demo](#9-presenting-the-demo)
10. [Troubleshooting](#10-troubleshooting)
11. [Command reference](#11-command-reference)

---

## 1. Quick start: show the demo (Odoo already loaded)

The usual case: the demo database is loaded, and you want fresh dashboards.

1. Start **Docker Desktop** and wait until it says it's running.
2. Start Odoo:
   ```powershell
   docker compose --env-file .env -f docker/docker-compose.yml up -d
   ```
3. Refresh the data and publish it (about 1 minute):
   ```powershell
   python run_pipeline.py --stage all
   ```
   Expect `21/21 models OK`, `DQ: 40 passed, 0 failed`, `Swapped in: ...`
   and `Published ...kyd_gold.duckdb: data as of 2026-12-08, 13 tables`.
4. Open the dashboards:
   ```powershell
   python -m streamlit run dashboards/app.py
   ```
   Your browser opens http://localhost:8501. Leave this window open while
   you use the dashboards; press **Ctrl+C** in it to stop them.

You can skip steps 1–3 if nothing changed in Odoo since the last refresh: the
dashboards read the published file `data/publish/kyd_gold.duckdb`, and they
don't need Odoo or Docker.

---

## 2. Start and stop Odoo

Odoo 19 and its PostgreSQL run in Docker. Docker Desktop must be running.

| Task | Command |
|---|---|
| Start | `docker compose --env-file .env -f docker/docker-compose.yml up -d` |
| Status | `docker compose --env-file .env -f docker/docker-compose.yml ps` (expect `db` "Up (healthy)" and `odoo` "Up") |
| Follow the log | `docker compose --env-file .env -f docker/docker-compose.yml logs -f odoo` (Ctrl+C to leave) |
| Stop, keep the data | `docker compose --env-file .env -f docker/docker-compose.yml stop` |

- **Open Odoo:** http://127.0.0.1:8069/odoo. Log in with `ODOO_USER` and
  `ODOO_PASSWORD` from your `.env` file. The database is `kyd_demo`.
- Use `127.0.0.1`, not `localhost`. On Windows, `localhost` tries IPv6 first
  and makes every call about 2 seconds slower.
- **Never run `docker compose ... down -v`** unless you mean to delete
  everything. It destroys the Odoo database; you'd need a backup
  ([§7](#7-backups-and-restore)) or a 4-hour reload.

---

## 3. Refresh the data: Odoo → dashboards

One command runs the whole pipeline:

```powershell
python run_pipeline.py --stage all
```

What it does, in order (it stops at the first failure):

| Stage | What happens | Expected output |
|---|---|---|
| extract | Reads Odoo through the read-only user `kyd_extract`, only what changed since the last run | `21/21 models OK, N rows` (about 1,500 rows when Odoo is idle: the stock snapshot is read every time) |
| transform | Builds silver and gold into `data/warehouse/kyd_build.duckdb` | — |
| dq | 40 data-quality checks; if all pass, the build replaces `kyd.duckdb` | `DQ: 40 passed, 0 failed, 0 skipped` and `Swapped in: ...` |
| publish | Copies the gold tables to `data/publish/kyd_gold.duckdb`, the file the dashboards read | `Published ...: data as of 2026-12-08, 13 tables, 7.9 MB` |

You can also run one stage at a time with `--stage extract`, `transform`,
`dq` or `publish`. `--stage status` shows the last runs.

**Restart the dashboards after a refresh** (Ctrl+C, then run them again):
they cache the published file while running.

---

## 4. Open the dashboards

```powershell
python -m streamlit run dashboards/app.py
```

- Opens http://localhost:8501. The sidebar holds the **Español / English**
  switch, the page list and the "Datos al" (data as of) date.
- Light or dark mode: menu **⋮ → Settings** in the top-right corner. The
  charts follow it.
- Pages available now:
  - **Hallazgos:** four headline KPIs and the nine findings (I1–I9), each
    with a mini chart and a "¿Cómo se calcula?" panel showing the
    definition and the exact SQL.
  - **Margen:** filters for period, team, salesperson and category; KPIs
    against last year; margin by month and category; discount and margin by
    salesperson; the 80/20 curve; products sold at a loss.
  - **Inventario:** filters for warehouse and category (no period: stock is
    shown at the "Datos al" date); KPIs for inventory value, stock without
    movement for 180+ days (and its share), days of inventory and average
    days without movement; value by age bucket; dead stock by warehouse and
    by category; the list of dead-stock products.
  - **Cobranza:** filters for salesperson, team and segment (no period:
    receivables are the balance at the "Datos al" date; amounts include
    IVA); KPIs for the balance, overdue (and its share), overdue 90+ days and
    DSO; the balance by days past due; overdue by salesperson; the customers
    who pay latest; customers who stopped buying.
- Later: the Asistente page (Phase 9). Sales pacing vs target (I9) shows on
  the Hallazgos card only.
- To show a different gold file (for example a test copy), set
  `$env:KYD_DUCKDB_PATH = "<path to a .duckdb file>"` before the run
  command. To go back to the default, close the window or run
  `Remove-Item Env:KYD_DUCKDB_PATH`.

---

## 5. Check that everything is right

```powershell
python -m pytest tests -q                 # expect: 194 passed
python run_generator.py verify-master     # expect: 19 OK, 0 WARN, 0 FAIL   (needs Odoo running)
python run_generator.py verify-tx         # expect: 20 OK, 0 WARN, 0 FAIL   (needs Odoo running)
python check_odoo.py                      # Odoo readiness checks, read-only: expect 0 FAIL
```

- The tests need neither Odoo nor Docker. They include the dashboards (every
  page in Spanish and English, KPIs and chart numbers equal the metrics
  engine).
- `verify-master` and `verify-tx` compare Odoo against the synthetic plan,
  to the centavo. Use them after loading or restoring data.

---

## 6. Move the demo forward to a later date

The data runs to **2026-12-08**. The plan already contains transactions up to
2027-03-31, so "advancing" the demo replays more of the same plan into Odoo.

1. Make a backup first ([§7](#7-backups-and-restore)).
2. Load the extra days (about 20–30 seconds per working day; resumable: if it
   stops, run the same command again):
   ```powershell
   python run_generator.py load-tx --until 2026-12-31
   ```
   It ends with its own check: `20 OK, 0 WARN, 0 FAIL`.
3. Write the answer key for the new date (the expected values of the nine
   findings):
   ```powershell
   python run_generator.py report --as-of 2026-12-31
   ```
4. Refresh the dashboards' data: `python run_pipeline.py --stage all`.
5. Back up again with a new label, e.g. `--label loaded-2026-12-31`.

If you skip step 3, the "answer key" tests are skipped (not failed), because
they only run when gold's data date equals the report's date.

---

## 7. Backups and restore

A full load takes hours, so keep backups. Odoo must be running.

```powershell
python backup_demo_db.py list
python backup_demo_db.py backup --label loaded-2026-12-08
python backup_demo_db.py restore backups\kyd_demo_loaded-2026-12-08-names-segments.dump --yes
```

- A backup is a database dump plus Odoo's filestore, in `backups/`.
- Restore stops Odoo, replaces the database, restores the filestore and
  restarts Odoo. Then run `--stage all` to refresh the dashboards.
- **The backups today:** `kyd_demo_loaded-2026-12-08-names-segments.dump`
  is the full demo; restore this one. `kyd_demo_master.dump` holds master
  data only, no transactions, and is useful only for a full reload. Each has
  a `.filestore.tgz` next to it.

---

## 8. Rebuild everything from zero (new PC)

Only needed on a new machine or after deleting the Docker data.

1. **Software:** Docker Desktop (WSL2 backend), Anaconda, and the env:
   ```powershell
   python -m pip install -r requirements.txt
   ```
   (Create `env_kyd` first with Anaconda Prompt if it doesn't exist:
   `conda create -n env_kyd python=3.14`.)
2. **Settings:** copy `.env.example` to `.env` and set every password:
   ```powershell
   copy .env.example .env
   notepad .env
   ```
3. **Start Odoo** ([§2](#2-start-and-stop-odoo)).
4. **Either restore a backup** (fast): copy your `backups/` folder over, then
   ```powershell
   python bootstrap_odoo.py
   python backup_demo_db.py restore backups\kyd_demo_loaded-2026-12-08-names-segments.dump --yes
   ```
   **or rebuild the data** (about 4 hours):
   ```powershell
   python bootstrap_odoo.py                                  # creates kyd_demo; expect "23 OK, 0 WARN, 0 FAIL" (~2 min)
   python run_generator.py master                            # master data; expect "19 OK, 0 WARN, 0 FAIL" (~45 s)
   python run_generator.py plan-tx                           # the transaction plan + answer key (~15 s, no Odoo)
   python run_generator.py load-tx --until 2026-12-08        # ~4 hours; resumable
   python backup_demo_db.py backup --label loaded-2026-12-08
   ```
5. **Read-only extraction user** (once per Odoo database; writes its API key
   into `.env`):
   ```powershell
   python setup_extract_user.py                              # expect "JSON-2 check: all models readable."
   python run_pipeline.py --stage extract --check            # expect "21/21 models OK"
   ```
6. **First pipeline run and dashboards:** [§3](#3-refresh-the-data-odoo--dashboards) and [§4](#4-open-the-dashboards).

To start over completely: `python reset_demo_db.py --yes` drops `kyd_demo`
(it only drops `kyd_*` databases), then repeat step 4.

---

## 9. Presenting the demo

### Client demo (10 min, Spanish, live meeting)

Before the meeting: Docker running, Odoo up, `--stage all` green, dashboards
open in the browser, Odoo open in a second tab.

1. **Hallazgos** (1 min): the key findings with money values.
2. **Margen** (2 min): the eroding category (I2), the heavy discounter (I5),
   products sold at a loss (I4). Open one "¿Cómo se calcula?" panel to show
   the definition and the SQL.
3. **Inventario** (2 min): dead stock (I6): $5.34 M, about a third of the
   inventory, idle for 180+ days. Show the age columns, then pick a warehouse
   in the filter; end on the product list (code, warehouse, last movement)
   and open one of those products in Odoo to show the same stock on hand.
4. **Cobranza** (1.5 min): $19.38 M receivable, $5.12 M overdue, DSO 52
   days (I7); the late-payer bars (hover shows what each one owes overdue);
   then Materiales Arboledas in "Clientes que dejaron de comprar" (I8), a key
   account that stopped buying in June. Pick a team in the filter to show
   every card follow it.
5. **Avance vs meta** (1 min): pacing against target (I9), on the Hallazgos
   I9 card.
6. **Asistente** (2 min): 2–3 suggested questions. *Comes with Phase 9;
   until then, skip it.*
7. **Odoo** (0.5 min): show an invoice or the sales report: "these numbers
   come from here." Close: "Con tus datos, esto en 2–4 semanas."

### Technical walkthrough (15 min, English)

Architecture → synthetic generator and reconciliation → extraction (read-only
API user) → silver/gold and the 40 data-quality checks → the semantic layer
(`metrics/`) and its tests → the dashboards' "¿Cómo se calcula?" panels.
Later phases add the MCP server, the self-hosted LLM, evals and red-teaming.

### What the numbers should be (data as of 2026-12-08)

| Finding | Expected |
|---|---|
| Revenue YTD | $96.41 M (+11.6% vs last year) |
| Gross margin YTD | 29.5% |
| I1 seasonality | Dec–Jan at 75% of Sep–Nov; +11% YoY |
| I2 margin erosion | Herramienta eléctrica 29.2% → 10.2% |
| I3 80/20 | 20% of products = 81% of gross profit |
| I4 sold at a loss | 13 products in the last 90 days |
| I5 heavy discounter | Jorge Cantú: #1 in revenue, 13.8% discount, margin 8 pp below the rest |
| I6 dead stock | $5.3 M with no movement for 180+ days |
| I7 receivables | $19.4 M AR, DSO 52 days, $0.98 M over 90 days |
| I8 churned account | Materiales Arboledas, stopped in June 2026 |
| I9 pacing | Month to date vs target per salesperson |

---

## 10. Troubleshooting

| Problem | Fix |
|---|---|
| `python` not found, or `ModuleNotFoundError` | The env isn't active in that window: `conda activate env_kyd` (and `cd` to the project folder). |
| `docker` errors or "cannot connect" | Start Docker Desktop and wait until it's running. |
| Extraction fails with 401 / "API key" | The `kyd_extract` key expired (it's valid until 2027-12-10) or `.env` lost it: `python setup_extract_user.py --new-key`. |
| Swap or publish says a file is in use | Close any program holding `data/warehouse/kyd.duckdb`, `ops.duckdb` or the published file (DBeaver, a Python shell, a running dashboard), then run `--stage all` again. Stop the dashboards (Ctrl+C) before refreshing. |
| Dashboards show old numbers | Restart them (Ctrl+C, run again): they cache the published file. |
| "No published gold file" on the dashboards | Run `python run_pipeline.py --stage publish` (or `--stage all`). |
| Port 8501 already in use | Another dashboard window is open; close it, or add `--server.port 8502`. |
| Some tests "skipped" | Normal: answer-key tests skip when the data date differs from the last `report --as-of` (see [§6](#6-move-the-demo-forward-to-a-later-date)). |
| A DQ check fails | Nothing was swapped in; the dashboards keep the last good data. Read the failing check's message, then ask your agent to investigate. |

---

## 11. Command reference

| Command | Does | Writes to Odoo? |
|---|---|---|
| `bootstrap_odoo.py` | Creates and configures `kyd_demo` (idempotent) | Yes (setup) |
| `check_odoo.py` | Readiness checks | No |
| `run_generator.py master` / `plan-master` / `load-master` / `verify-master` / `update-master` | Master data: plan + load + verify / CSVs only / load / check / push fixes | load, update: yes |
| `run_generator.py plan-tx` / `report --as-of D` | Transaction plan / answer key for a date | No |
| `run_generator.py load-tx --until D` / `verify-tx` | Replay transactions up to D / check them | load: yes |
| `setup_extract_user.py [--new-key]` | Read-only API user and key | Security records only |
| `run_pipeline.py --stage extract\|transform\|dq\|publish\|all\|status` | The data pipeline | No (read-only) |
| `run_pipeline.py --stage extract --check` / `--full-refresh` / `--models a b` | Validate the config / re-read everything / only some models | No |
| `backup_demo_db.py backup --label L` / `list` / `restore FILE --yes` | Backups | restore: replaces the database |
| `reset_demo_db.py --yes` | Drops `kyd_demo` | Deletes it |
| `-m streamlit run dashboards/app.py` | The dashboards | No |
| `-m pytest tests -q` | All tests | No |

The generator and every writing script refuse databases whose name doesn't
start with `kyd_`, so they can't touch a real client's Odoo.
