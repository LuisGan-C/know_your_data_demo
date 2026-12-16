"""Scenario parameters: the single place to tune the fictitious company.

Everything here is fictitious. Changing the seed produces a different but
statistically equivalent company.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from common.settings import PROJECT_ROOT

SCENARIO_DIR: Path = PROJECT_ROOT / "data" / "scenario"
MASTER_DIR: Path = SCENARIO_DIR / "master"
TRANSACTIONS_DIR: Path = SCENARIO_DIR / "transactions"
TARGETS_DIR: Path = PROJECT_ROOT / "data" / "targets"

# Odoo external-ID module used to tag every record the generator creates.
XMLID_MODULE = "kyd_demo"


@dataclass(frozen=True)
class CompanyProfile:
    name: str = "Distribuidora Norteña de Insumos (DEMO)"
    street: str = "Av. Parque Industrial Demo 100"
    city: str = "Apodaca"
    state_code: str = "NLE"
    zip: str = "66600"


@dataclass(frozen=True)
class WarehouseSpec:
    key: str  # stable id used in the plan and in external IDs
    code: str  # Odoo short code (max 5 chars)
    name: str
    city: str
    state_code: str
    demand_share: float  # share of company sales shipped from here


@dataclass(frozen=True)
class TeamSpec:
    key: str
    name: str
    warehouse_key: str
    customer_share: float
    cities: tuple[tuple[str, str], ...]  # (city, state_code)


@dataclass(frozen=True)
class SalespersonSpec:
    key: str
    name: str
    login: str
    team_key: str
    is_leader: bool = False
    customer_weight: float = 1.0  # relative share of the team's customers
    discount_profile: str = "normal"  # normal | heavy (planted insight)


@dataclass(frozen=True)
class SegmentSpec:
    key: str  # key | regular | occasional
    count: int
    orders_per_month: tuple[float, float]  # uniform range per customer
    lines_per_order: tuple[int, int]
    size_sigma: float  # lognormal spread of order value within the segment
    size_mean: float  # relative order value
    payment_terms: dict[str, float]  # term key -> probability


@dataclass(frozen=True)
class ScenarioConfig:
    seed: int = 20250101
    history_start: date = date(2025, 1, 2)
    opening_stock_date: date = date(2024, 12, 31)
    # Average revenue per working day at the start of the history (MXN, before tax).
    base_daily_revenue: float = 360_000.0
    opening_stock_days: int = 45  # days of expected demand on hand at the start
    product_popularity_sigma: float = 2.0  # lognormal spread -> drives the 80/20 curve (~81% of GP)

    company: CompanyProfile = field(default_factory=CompanyProfile)

    warehouses: tuple[WarehouseSpec, ...] = (
        WarehouseSpec("mty", "MTY", "CEDIS Monterrey", "Apodaca", "NLE", 0.50),
        WarehouseSpec("slw", "SLW", "Almacén Saltillo", "Saltillo", "COA", 0.30),
        WarehouseSpec("len", "LEN", "Almacén León", "León", "GUA", 0.20),
    )

    teams: tuple[TeamSpec, ...] = (
        TeamSpec("mty", "Monterrey Metro", "mty", 0.50, (
            ("Monterrey", "NLE"), ("San Nicolás de los Garza", "NLE"), ("Guadalupe", "NLE"),
            ("Apodaca", "NLE"), ("Santa Catarina", "NLE"), ("San Pedro Garza García", "NLE"),
            ("General Escobedo", "NLE"), ("García", "NLE"), ("Juárez", "NLE"),
        )),
        TeamSpec("nte", "Norte", "slw", 0.30, (
            ("Saltillo", "COA"), ("Ramos Arizpe", "COA"), ("Monclova", "COA"), ("Torreón", "COA"),
            ("Reynosa", "TAM"), ("Nuevo Laredo", "TAM"), ("Chihuahua", "CHH"),
        )),
        TeamSpec("baj", "Bajío", "len", 0.20, (
            ("León", "GUA"), ("Silao", "GUA"), ("Irapuato", "GUA"), ("Celaya", "GUA"),
            ("Querétaro", "QUE"), ("San Luis Potosí", "SLP"), ("Aguascalientes", "AGU"),
        )),
    )  # fmt: skip

    # Fictitious people. Logins use the non-routable demo.local domain.
    salespeople: tuple[SalespersonSpec, ...] = (
        SalespersonSpec("agarza", "Ana Sofía Garza", "ana.garza@demo.local", "mty", is_leader=True),
        SalespersonSpec("rtrevino", "Roberto Treviño", "roberto.trevino@demo.local", "mty"),
        SalespersonSpec("mvillarreal", "Mariana Villarreal", "mariana.villarreal@demo.local", "mty"),
        SalespersonSpec("jcantu", "Jorge Cantú", "jorge.cantu@demo.local", "nte",
                        customer_weight=1.9, discount_profile="heavy"),
        SalespersonSpec("dsaldivar", "Daniela Saldívar", "daniela.saldivar@demo.local", "nte", is_leader=True),
        SalespersonSpec("framirez", "Fernando Ramírez", "fernando.ramirez@demo.local", "baj", is_leader=True),
        SalespersonSpec("phernandez", "Paola Hernández", "paola.hernandez@demo.local", "baj"),
    )  # fmt: skip

    segments: tuple[SegmentSpec, ...] = (
        SegmentSpec("key", 40, (4.0, 7.0), (5, 10), 0.35, 2.2, {"30d": 0.6, "60d": 0.4}),
        SegmentSpec("regular", 120, (1.2, 2.5), (3, 7), 0.45, 1.0, {"immediate": 0.1, "15d": 0.3, "30d": 0.6}),
        SegmentSpec("occasional", 90, (0.2, 0.8), (1, 4), 0.55, 0.6, {"immediate": 0.6, "15d": 0.4}),
    )  # fmt: skip

    # Payment behaviour (planted insight: late payers / defaulters).
    chronic_late_payers: int = 12  # pay 40-110 days after due date
    defaulters: int = 4  # leave some invoices unpaid
    key_account_defaulters: int = 1  # ...of which key accounts (makes the 90+ bucket material)
    slightly_late_share: float = 0.25  # pay 1-15 days late; the rest pay on time

    # Planted insight: one key account stops buying.
    churned_key_accounts: int = 1
    churn_date: date = date(2026, 6, 15)

    # Planted insight: products whose list price is not updated after a cost jump.
    price_trap_products: int = 10

    sim: SimulationConfig = field(default_factory=lambda: SimulationConfig())


@dataclass(frozen=True)
class SimulationConfig:
    """Parameters of the day-by-day transaction simulation."""

    # Planned far enough ahead to keep "advancing to today" for months without
    # re-planning. The loader only loads up to the date it is given.
    horizon: date = date(2027, 3, 31)

    # Demand
    seasonality: tuple[float, ...] = (0.85, 0.95, 1.05, 0.95, 1.05, 1.00, 0.92, 1.00, 1.05, 1.10, 1.10, 0.80)
    annual_growth: float = 0.10
    saturday_factor: float = 0.45
    weekday_factor: float = 1.08
    working_days_per_month: float = 25.0
    line_value_sigma: float = 0.5  # lognormal noise on each line's value

    # Supplier costs and list prices
    annual_cost_inflation: float = 0.045
    price_revision_months: tuple[int, ...] = (2, 8)  # general list-price revisions (1st working day)
    erosion_start: date = date(2025, 6, 1)  # Herramienta eléctrica: supplier cost +1.5%/month...
    erosion_monthly: float = 0.015
    erosion_months: int = 16  # ...for this many months
    erosion_price_revision: date = date(2026, 2, 2)  # its only list-price increase
    erosion_price_increase: float = 0.05
    price_trap_window: tuple[date, date] = (date(2025, 7, 1), date(2026, 3, 31))

    # Slow movers: bulk purchase, then demand collapses
    slow_mover_bulk_date: date = date(2025, 8, 11)
    slow_mover_bulk_days: int = 150  # days of pre-collapse demand bought in bulk
    slow_mover_collapse: date = date(2025, 9, 1)
    slow_mover_demand_factor: float = 0.03

    # Replenishment (periodic review, order-up-to)
    safety_days: int = 3
    review_days: int = 7
    service_z: float = 2.05  # ~98% cycle service level
    demand_ewma_alpha: float = 0.03

    # Discounts (percent values and probability of no discount)
    normal_discounts: tuple[float, ...] = (2, 3, 5, 5, 7, 10)
    normal_no_discount: float = 0.65
    key_no_discount: float = 0.45
    heavy_discounts: tuple[float, ...] = (8, 10, 12, 15, 15, 18, 20, 25)
    heavy_no_discount: float = 0.10
    heavy_volume_uplift: float = 1.40  # discounting customers buy more often

    # Payment behaviour: days relative to the due date (inclusive ranges)
    on_time_days: tuple[int, int] = (-5, 3)
    slightly_late_days: tuple[int, int] = (1, 15)
    chronic_late_days: tuple[int, int] = (40, 110)
    defaulter_window: tuple[date, date] = (date(2025, 9, 1), date(2026, 6, 30))
    defaulter_unpaid_share: float = 0.75
    vendor_payment_days: int = 30

    # Monthly sales targets (kept outside Odoo)
    target_growth: float = 0.12
    target_rounding: int = 10_000


# Payment terms the generator uses: key -> (Odoo name, days). Missing ones are created.
PAYMENT_TERMS: dict[str, tuple[str, int]] = {
    "immediate": ("Immediate Payment", 0),
    "15d": ("15 Days", 15),
    "30d": ("30 Days", 30),
    "60d": ("60 Days", 60),
}
