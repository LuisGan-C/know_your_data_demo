"""UI language (Spanish by default, English toggle) and the app's own strings.

Metric and dimension labels and definitions come from the semantic-layer catalog
(metrics/definitions/*.yaml); this file only holds UI text.
"""

from __future__ import annotations

import streamlit as st

from metrics.catalog import Text

LANG_KEY = "lang"

STRINGS: dict[str, tuple[str, str]] = {
    # app shell
    "app_title": ("KnowYourData · Distribuidora Norteña de Insumos (DEMO)", "KnowYourData · Distribuidora Norteña de Insumos (DEMO)"),
    "language": ("Idioma", "Language"),
    "data_as_of": ("Datos al", "Data as of"),
    "synthetic_note": ("Empresa ficticia con datos sintéticos, cargados en Odoo 19.",
                       "Fictitious company with synthetic data, loaded into Odoo 19."),
    "nav_findings": ("Hallazgos", "Findings"),
    "nav_margin": ("Margen", "Margin"),
    "nav_inventory": ("Inventario", "Inventory"),
    "nav_collections": ("Cobranza", "Collections"),
    # filters
    "period": ("Periodo", "Period"),
    "custom_range": ("Rango personalizado", "Custom range"),
    "date_range": ("Fechas", "Dates"),
    "all": ("Todos", "All"),
    "compared_to": ("vs. mismo periodo del año anterior", "vs. same period last year"),
    # widgets
    "show_table": ("Ver tabla", "Show table"),
    "how_computed": ("¿Cómo se calcula?", "How is this computed?"),
    "definition": ("Definición", "Definition"),
    "period_used": ("Periodo", "Period"),
    "sql_run": ("SQL ejecutado (sobre el archivo gold publicado, solo lectura)",
                "SQL run (on the published gold file, read-only)"),
    "see_detail": ("Ver detalle", "See details"),
    "coming_soon": ("Página en construcción", "Page under construction"),
    "no_data": ("Sin datos para esta selección.", "No data for this selection."),
    # pages
    "findings_title": ("Hallazgos", "Findings"),
    "findings_sub": ("Lo que tus datos de Odoo dicen hoy: nueve hallazgos calculados de las facturas, el inventario "
                     "y la cobranza.",
                     "What your Odoo data says today: nine findings computed from invoices, inventory and "
                     "receivables."),
    "margin_title": ("Margen", "Margin"),
    "margin_sub": ("Ingreso, utilidad, margen y descuento; dónde se pierde margen.",
                   "Revenue, profit, margin and discount; where margin is lost."),
    "kpi_revenue_ytd": ("Ingreso neto (año a la fecha)", "Net revenue (year to date)"),
    "kpi_margin_ytd": ("Margen bruto (año a la fecha)", "Gross margin (year to date)"),
    "kpi_overdue": ("Cartera vencida", "Overdue receivables"),
    "kpi_dead_stock": ("Inventario sin movimiento +180 días", "Stock without movement 180+ days"),
    "of_inventory": ("del inventario", "of inventory"),
    "dso_short": ("DSO", "DSO"),
    "days": ("días", "days"),
    "total": ("Total", "Total"),
    "others": ("Otras", "Others"),
    "margin_by_month": ("Margen bruto por mes", "Gross margin by month"),
    "highlight_category": ("Categoría a resaltar", "Category to highlight"),
    "margin_by_category": ("Margen bruto por categoría", "Gross margin by category"),
    "discount_by_sp": ("Descuento promedio por vendedor", "Average discount by salesperson"),
    "margin_by_sp": ("Margen bruto por vendedor", "Gross margin by salesperson"),
    "pareto_title": ("Concentración de la utilidad (80/20)", "Profit concentration (80/20)"),
    "pareto_x": ("% de productos (ordenados por utilidad)", "% of products (ranked by profit)"),
    "pareto_y": ("% acumulado de la utilidad bruta", "Cumulative % of gross profit"),
    "loss_products": ("Productos vendidos con pérdida", "Products sold at a loss"),
    "lines_at_loss": ("renglones con pérdida", "lines at a loss"),
    "trend_needs_months": ("Elige un periodo de al menos dos meses para ver la tendencia.",
                           "Pick a period of at least two months to see the trend."),
    "inventory_title": ("Inventario", "Inventory"),
    "inventory_sub": ("Valor, antigüedad e inventario sin movimiento, a la fecha de los datos.",
                      "Value, age and stock without movement, at the data date."),
    "stock_by_age": ("Valor de inventario por antigüedad", "Inventory value by age"),
    "stock_age_caption": ("Días desde el último movimiento del producto en su almacén.",
                          "Days since the product's last movement in its warehouse."),
    "dead_by_category": ("Sin movimiento +180 días, por categoría", "No movement 180+ days, by category"),
    "dead_by_warehouse": ("Sin movimiento +180 días, por almacén", "No movement 180+ days, by warehouse"),
    "dead_products": ("Productos sin movimiento +180 días", "Products without movement 180+ days"),
    "of_stock": ("de {} en existencia", "of {} in stock"),
    "collections_title": ("Cobranza", "Collections"),
    "collections_sub": ("Cartera por cobrar, antigüedad, quién paga tarde y quién dejó de comprar.",
                        "Receivables, their age, who pays late and who stopped buying."),
    "ar_incl_iva": ("Los montos por cobrar incluyen IVA (lo que el cliente debe pagar), a diferencia del ingreso, "
                    "que se reporta sin IVA.",
                    "Receivable amounts include IVA (what the customer has to pay), unlike revenue, which is "
                    "reported before IVA."),
    "of_balance": ("del saldo", "of the balance"),
    "ar_by_age": ("Cartera por antigüedad", "Receivables by age"),
    "ar_age_caption": ("Días vencidos a la fecha de los datos.", "Days past due at the data date."),
    "bucket_current": ("Al corriente", "Current"),
    "overdue_by_sp": ("Saldo vencido por vendedor", "Overdue balance by salesperson"),
    "late_payers": ("Clientes que pagan más tarde", "Customers who pay latest"),
    "late_payers_caption": ("Días pagados después del vencimiento, promedio ponderado por monto (12 meses).",
                            "Days paid after the due date, amount-weighted (12 months)."),
    "churned": ("Clientes que dejaron de comprar", "Customers who stopped buying"),
    "overdue_word": ("vencido", "overdue"),
    "balance_word": ("saldo", "balance"),
    # accessible names (alt): each chart's takeaway, for screen readers
    "table_of": ("Tabla: {}", "Table: {}"),
    "alt_margin_month": ("Margen bruto por mes: {cat} cierra en {last}; el total, en {total}.",
                         "Gross margin by month: {cat} ends at {last}; the total at {total}."),
    "alt_margin_cat": ("Margen bruto por categoría: el más bajo es {low} ({lowv}) y el más alto {high} ({highv}).",
                       "Gross margin by category: lowest is {low} ({lowv}), highest is {high} ({highv})."),
    "alt_discount_sp": ("Descuento por vendedor: el mayor es de {name}, {v}.",
                        "Discount by salesperson: the highest is {name}, at {v}."),
    "alt_margin_sp": ("Margen bruto por vendedor: el más bajo es de {name}, {v}.",
                      "Gross margin by salesperson: the lowest is {name}, at {v}."),
    "alt_stock_age": ("Valor de inventario por antigüedad: {old} de {total} lleva más de 180 días sin movimiento.",
                      "Inventory value by age: {old} of {total} has had no movement for more than 180 days."),
    "alt_dead_cat": ("Inventario sin movimiento por categoría: la mayor es {name}, con {v}.",
                     "Stock without movement by category: the largest is {name}, at {v}."),
    "alt_dead_wh": ("Inventario sin movimiento por almacén: el mayor es {name}, con {v}.",
                    "Stock without movement by warehouse: the largest is {name}, at {v}."),
    "alt_ar_age": ("Cartera por antigüedad: {overdue} de {total} está vencido; {over90} a más de 90 días.",
                   "Receivables by age: {overdue} of {total} is overdue; {over90} more than 90 days."),
    "alt_overdue_sp": ("Saldo vencido por vendedor: el mayor es de {name}, con {v}.",
                       "Overdue balance by salesperson: the largest is {name}'s, at {v}."),
}


def lang() -> str:
    return st.session_state.get(LANG_KEY, "es")


def t(key: str) -> str:
    es, en = STRINGS[key]
    return es if lang() == "es" else en


def tx(text: Text) -> str:
    """Pick the current language from a bilingual catalog/insight Text."""
    return text.es if lang() == "es" else text.en
