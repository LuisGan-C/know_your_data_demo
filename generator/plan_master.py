"""Plan the master data of the fictitious company (pure Python, deterministic).

Output: one DataFrame per entity, written as CSV to data/scenario/master/.
Columns prefixed with `sim_` are hidden behaviour used by the transaction
simulation (e.g. payment behaviour). They are never loaded into Odoo: the
analytics layer has to discover these patterns from the transactions.
"""

from __future__ import annotations

import logging
import math
from pathlib import Path

import numpy as np
import pandas as pd

from generator import catalog
from generator.config import MASTER_DIR, PAYMENT_TERMS, ScenarioConfig

log = logging.getLogger(__name__)


def _nice_price(x: float) -> float:
    """Round a list price the way a distributor would (.00 / .50)."""
    return round(x) if x >= 1000 else round(x * 2) / 2


def plan_categories() -> pd.DataFrame:
    return pd.DataFrame(
        [
            {"category_code": c.code, "name": c.name, "target_margin": c.target_margin,
             "sim_margin_erosion": c.margin_erosion}
            for c in catalog.CATEGORIES
        ]
    )  # fmt: skip


def plan_vendors() -> pd.DataFrame:
    return pd.DataFrame(
        [
            {"vendor_key": v.key, "ref": f"P{i:03d}", "name": v.name, "city": v.city,
             "state_code": v.state_code, "lead_days": v.lead_days}
            for i, v in enumerate(catalog.VENDORS, start=1)
        ]
    )  # fmt: skip


def plan_products(cfg: ScenarioConfig, rng: np.random.Generator) -> pd.DataFrame:
    """Every item x presentation, with cost, price, vendor and popularity."""
    lead_by_vendor = {v.key: v.lead_days for v in catalog.VENDORS}
    variant_popularity = (1.0, 0.8, 0.6, 0.45, 0.35, 0.3)  # first presentation sells most
    rows = []
    for cat in catalog.CATEGORIES:
        seq = 0
        for item in cat.items:
            for v_idx, (label, mult) in enumerate(cat.variants):
                seq += 1
                cost = round(item.base_cost * mult * rng.uniform(0.9, 1.1), 2)
                margin = float(np.clip(cat.target_margin + rng.normal(0, 0.06), 0.05, 0.65))
                price = _nice_price(cost / (1 - margin))
                vendor = str(rng.choice(cat.vendor_keys))
                rows.append({
                    "product_key": f"{cat.code}-{seq:04d}",
                    "name": f"{item.name} {label}",
                    "category_code": cat.code,
                    "list_price": price,
                    "cost": cost,
                    "initial_margin": round(1 - cost / price, 4),
                    "vendor_key": vendor,
                    "lead_days": lead_by_vendor[vendor],
                    "sim_popularity": rng.lognormal(0, cfg.product_popularity_sigma)
                    * cat.demand_weight * variant_popularity[v_idx] / len(cat.items),
                    "sim_slow_mover": item.slow_mover,
                    "sim_margin_erosion": cat.margin_erosion,
                })  # fmt: skip
    df = pd.DataFrame(rows)
    df["sim_revenue_share"] = df["sim_popularity"] / df["sim_popularity"].sum()

    # Planted insight: price not updated after a supplier cost jump. Pick
    # mid-popularity products so they show up without dominating.
    eligible = df[~df["sim_slow_mover"] & ~df["sim_margin_erosion"]]
    mid = eligible[eligible["sim_revenue_share"].between(
        eligible["sim_revenue_share"].quantile(0.5), eligible["sim_revenue_share"].quantile(0.9))]
    trap_idx = rng.choice(mid.index.to_numpy(), size=cfg.price_trap_products, replace=False)
    df["sim_price_trap"] = df.index.isin(trap_idx)

    df["sim_daily_units"] = cfg.base_daily_revenue * df["sim_revenue_share"] / df["list_price"]
    return df.drop(columns="sim_popularity")


def plan_opening_stock(cfg: ScenarioConfig, products: pd.DataFrame) -> pd.DataFrame:
    """Units on hand per product and warehouse on the opening stock date."""
    rows = []
    for wh in cfg.warehouses:
        for p in products.itertuples():
            expected = p.sim_daily_units * wh.demand_share * cfg.opening_stock_days
            qty = 0 if expected < 0.3 else math.ceil(expected)
            if qty:
                rows.append({"product_key": p.product_key, "warehouse_key": wh.key, "qty": qty,
                             "unit_cost": p.cost})  # fmt: skip
    return pd.DataFrame(rows)


def _unique_company_names(rng: np.random.Generator, prefixes: list[str], used: set[str]) -> str:
    for _ in range(1000):
        prefix = str(rng.choice(prefixes))
        word = str(rng.choice(catalog.NAME_WORDS))
        name = f"{prefix} {word} {rng.choice(catalog.NAME_SUFFIXES)}"
        base = name.rsplit(" S.", 1)[0]
        if base not in used:
            used.add(base)
            return name
    raise RuntimeError("Could not generate a unique customer name; extend NAME_WORDS.")


def plan_customers(cfg: ScenarioConfig, rng: np.random.Generator) -> pd.DataFrame:
    industries = list(catalog.INDUSTRY_MIX)
    industry_p = np.array([catalog.INDUSTRY_MIX[i] for i in industries])
    industry_p = industry_p / industry_p.sum()
    team_by_key = {t.key: t for t in cfg.teams}
    used_names: set[str] = set()
    rows = []

    for seg in cfg.segments:
        # Exact team split per segment, then shuffled.
        team_keys = []
        for t in cfg.teams:
            team_keys += [t.key] * round(seg.count * t.customer_share)
        team_keys = (team_keys + [cfg.teams[0].key] * seg.count)[: seg.count]
        rng.shuffle(team_keys)
        term_keys = list(seg.payment_terms)
        term_p = np.array(list(seg.payment_terms.values()))

        for team_key in team_keys:
            team = team_by_key[team_key]
            sellers = [s for s in cfg.salespeople if s.team_key == team_key]
            w = np.array([s.customer_weight for s in sellers])
            seller = sellers[rng.choice(len(sellers), p=w / w.sum())]
            industry = industries[rng.choice(len(industries), p=industry_p)]
            prefixes, affinity = catalog.INDUSTRIES[industry]
            # Big cities appear more often than small ones.
            city_w = np.array([3.0 if i == 0 else 1.0 for i in range(len(team.cities))])
            city, state = team.cities[rng.choice(len(team.cities), p=city_w / city_w.sum())]
            full_affinity = {c.code: affinity.get(c.code, 0.2) for c in catalog.CATEGORIES}
            rows.append({
                "segment": seg.key,
                "name": _unique_company_names(rng, list(prefixes), used_names),
                "street": f"{rng.choice(catalog.STREET_NAMES)} {int(rng.integers(100, 4000))}",
                "city": city,
                "state_code": state,
                "team_key": team_key,
                "salesperson_key": seller.key,
                "payment_term_key": term_keys[rng.choice(len(term_keys), p=term_p)],
                "industry": industry,
                "sim_orders_per_month": round(rng.uniform(*seg.orders_per_month), 2),
                "sim_lines_min": seg.lines_per_order[0],
                "sim_lines_max": seg.lines_per_order[1],
                "sim_order_size": round(rng.lognormal(math.log(seg.size_mean), seg.size_sigma), 3),
                "sim_category_affinity": ";".join(f"{k}:{v}" for k, v in full_affinity.items()),
            })  # fmt: skip

    df = pd.DataFrame(rows)
    df.insert(0, "customer_key", [f"C{i:04d}" for i in range(1, len(df) + 1)])

    # Some regular/occasional customers are acquired during the history.
    df["sim_active_from"] = cfg.history_start.isoformat()
    newcomers = df[df["segment"] != "key"].sample(frac=0.15, random_state=int(rng.integers(1e9))).index
    span_days = 600
    df.loc[newcomers, "sim_active_from"] = [
        (pd.Timestamp(cfg.history_start) + pd.Timedelta(days=int(d))).date().isoformat()
        for d in rng.integers(60, span_days, size=len(newcomers))
    ]

    # Planted insight: payment behaviour.
    df["sim_payment_behavior"] = "on_time"
    pool = df[df["segment"].isin(["key", "regular"])].index.to_numpy()
    chronic = rng.choice(pool, size=cfg.chronic_late_payers, replace=False)
    df.loc[chronic, "sim_payment_behavior"] = "chronic_late"
    on_time = df["sim_payment_behavior"] == "on_time"
    key_pool = df[(df["segment"] == "key") & on_time].index.to_numpy()
    other_pool = df[df["segment"].isin(["regular", "occasional"]) & on_time].index.to_numpy()
    defaulters = np.concatenate([
        rng.choice(key_pool, size=cfg.key_account_defaulters, replace=False),
        rng.choice(other_pool, size=cfg.defaulters - cfg.key_account_defaulters, replace=False),
    ])  # fmt: skip
    df.loc[defaulters, "sim_payment_behavior"] = "defaulter"
    rest = df[df["sim_payment_behavior"] == "on_time"].index.to_numpy()
    slightly = rng.choice(rest, size=round(len(rest) * cfg.slightly_late_share), replace=False)
    df.loc[slightly, "sim_payment_behavior"] = "slightly_late"

    # Planted insight: a key account (good payer, sizeable) stops buying.
    df["sim_churn_date"] = ""
    key_good = df[(df["segment"] == "key") & (df["sim_payment_behavior"] == "on_time")]
    churned = key_good.nlargest(5, "sim_order_size").sample(
        n=cfg.churned_key_accounts, random_state=int(rng.integers(1e9))).index
    df.loc[churned, "sim_churn_date"] = cfg.churn_date.isoformat()
    return df


def plan_people(cfg: ScenarioConfig) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    warehouses = pd.DataFrame([vars(w) for w in cfg.warehouses]).rename(columns={"key": "warehouse_key"})
    teams = pd.DataFrame(
        [{"team_key": t.key, "name": t.name, "warehouse_key": t.warehouse_key} for t in cfg.teams]
    )
    salespeople = pd.DataFrame(
        [{"salesperson_key": s.key, "name": s.name, "login": s.login, "team_key": s.team_key,
          "is_leader": s.is_leader, "sim_discount_profile": s.discount_profile} for s in cfg.salespeople]
    )  # fmt: skip
    return warehouses, teams, salespeople


def plan_payment_terms() -> pd.DataFrame:
    return pd.DataFrame([{"payment_term_key": k, "name": n, "days": d} for k, (n, d) in PAYMENT_TERMS.items()])


def build_master(cfg: ScenarioConfig) -> dict[str, pd.DataFrame]:
    """Build every master-data table. Same seed -> identical output."""
    rng = np.random.default_rng(cfg.seed)
    warehouses, teams, salespeople = plan_people(cfg)
    products = plan_products(cfg, rng)
    return {
        "warehouses": warehouses,
        "teams": teams,
        "salespeople": salespeople,
        "payment_terms": plan_payment_terms(),
        "categories": plan_categories(),
        "vendors": plan_vendors(),
        "products": products,
        "customers": plan_customers(cfg, rng),
        "opening_stock": plan_opening_stock(cfg, products),
    }


def write_master(frames: dict[str, pd.DataFrame], out_dir: Path = MASTER_DIR) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    for name, df in frames.items():
        df.to_csv(out_dir / f"{name}.csv", index=False, encoding="utf-8")
    log.info("Wrote %d master tables to %s", len(frames), out_dir)


def read_master(in_dir: Path = MASTER_DIR) -> dict[str, pd.DataFrame]:
    names = ["warehouses", "teams", "salespeople", "payment_terms", "categories", "vendors",
             "products", "customers", "opening_stock"]  # fmt: skip
    missing = [n for n in names if not (in_dir / f"{n}.csv").exists()]
    if missing:
        raise FileNotFoundError(f"Missing master files {missing} in {in_dir}. Run the plan step first.")
    return {n: pd.read_csv(in_dir / f"{n}.csv", keep_default_na=False) for n in names}


def summarize_master(frames: dict[str, pd.DataFrame]) -> str:
    """Short human-readable summary, used by the CLI."""
    p, c, s = frames["products"], frames["customers"], frames["opening_stock"]
    lines = [
        f"Products: {len(p)} in {p['category_code'].nunique()} categories "
        f"(slow movers {int(p['sim_slow_mover'].sum())}, price traps {int(p['sim_price_trap'].sum())})",
        f"Customers: {len(c)} -> " + ", ".join(f"{k} {v}" for k, v in c['segment'].value_counts().items()),
        "Customers by salesperson: " + ", ".join(f"{k} {v}" for k, v in c['salesperson_key'].value_counts().items()),
        "Payment behaviour: " + ", ".join(f"{k} {v}" for k, v in c['sim_payment_behavior'].value_counts().items()),
        f"Vendors: {len(frames['vendors'])}",
        f"Opening stock: {len(s)} product-warehouse rows, value "
        f"{(s['qty'] * s['unit_cost']).sum():,.0f} MXN",
        "Initial margin by category: " + ", ".join(
            f"{k} {v:.0%}" for k, v in p.groupby('category_code')['initial_margin'].mean().items()),
    ]  # fmt: skip
    return "\n".join(lines)
