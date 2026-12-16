"""Static word lists for the fictitious distributor: categories, products, vendors, names.

Product = base item x presentation. Base costs are in MXN for the first
presentation; other presentations multiply that cost.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Item:
    name: str
    base_cost: float
    slow_mover: bool = False  # planted insight: demand collapses, stock ages


@dataclass(frozen=True)
class VendorSpec:
    key: str
    name: str
    city: str
    state_code: str
    lead_days: int


@dataclass(frozen=True)
class CategorySpec:
    code: str
    name: str
    target_margin: float  # initial gross margin on list price
    vendor_keys: tuple[str, ...]
    variants: tuple[tuple[str, float], ...]  # (label, cost multiplier)
    items: tuple[Item, ...]
    demand_weight: float = 1.0  # relative share of revenue
    margin_erosion: bool = False  # planted insight: supplier cost rises, price lags


VENDORS: tuple[VendorSpec, ...] = (
    VendorSpec("v_quim", "Químicos Industriales Valtierra", "Monterrey", "NLE", 4),
    VendorSpec("v_quim2", "Soluciones de Limpieza Arteaga", "Saltillo", "COA", 6),
    VendorSpec("v_pap", "Papelera Sanitaria del Bajío Norte", "León", "GUA", 7),
    VendorSpec("v_eql", "Equipos de Aseo Profesional Lomasur", "Guadalajara", "JAL", 12),
    VendorSpec("v_epp", "Protección Laboral Anáhuac", "San Nicolás de los Garza", "NLE", 5),
    VendorSpec("v_epp2", "Seguridad Industrial Mirasierra", "Querétaro", "QUE", 9),
    VendorSpec("v_hma", "Herramientas Forjadas Cumbres", "Monterrey", "NLE", 6),
    VendorSpec("v_hel", "Importadora de Herramienta Eléctrica Pacífico Norte", "Nuevo Laredo", "TAM", 21),
    VendorSpec("v_tor", "Tornillos y Sujetadores Escobedo", "General Escobedo", "NLE", 3),
    VendorSpec("v_adh", "Adhesivos Técnicos del Valle Alto", "Querétaro", "QUE", 8),
    VendorSpec("v_lub", "Lubricantes Industriales Topo Chico", "Monterrey", "NLE", 5),
    VendorSpec("v_ele", "Material Eléctrico Linares", "Guadalupe", "NLE", 5),
    VendorSpec("v_plo", "Conexiones Hidráulicas Huasteca", "Santa Catarina", "NLE", 6),
    VendorSpec("v_emb", "Empaques Flexibles Ramos", "Ramos Arizpe", "COA", 4),
    VendorSpec("v_emb2", "Cartonera Industrial Mitras", "Monterrey", "NLE", 5),
)

_SIZES_LITERS = (("1 L", 1.0), ("4 L", 3.6), ("20 L", 16.0), ("200 L", 150.0))
_TIERS = (("Estándar", 1.0), ("Profesional", 1.6), ("Industrial", 2.3), ("Kit", 3.2))

CATEGORIES: tuple[CategorySpec, ...] = (
    CategorySpec(
        "QLI", "Químicos de limpieza", 0.38, ("v_quim", "v_quim2"), _SIZES_LITERS,
        (Item("Desengrasante industrial", 32), Item("Detergente multiusos", 24),
         Item("Limpiador desinfectante", 29), Item("Cloro concentrado", 14),
         Item("Jabón líquido para manos", 31), Item("Limpiador de vidrios", 22),
         Item("Aromatizante ambiental", 36), Item("Quitasarro", 41),
         Item("Cera para pisos", 47), Item("Removedor de cera", 44),
         Item("Gel antibacterial", 39), Item("Shampoo para alfombras", 52)),
        demand_weight=1.3,
    ),
    CategorySpec(
        "PAP", "Papel e higiénicos", 0.18, ("v_pap",),
        (("Económico caja", 0.8), ("Estándar caja", 1.0), ("Premium caja", 1.3), ("Hoja doble caja", 1.5)),
        (Item("Papel higiénico jumbo", 410), Item("Papel higiénico tradicional", 330),
         Item("Toalla interdoblada", 290), Item("Toalla en rollo para despachador", 360),
         Item("Servilleta", 240), Item("Pañuelo facial", 260),
         Item("Cubre asiento para WC", 310), Item("Papel para cocina", 280)),
        demand_weight=1.5,
    ),
    CategorySpec(
        "EQL", "Equipo de limpieza", 0.34, ("v_eql",),
        (("Básico", 1.0), ("Profesional", 1.6), ("Heavy duty", 2.4), ("Kit completo", 3.1)),
        (Item("Mop industrial", 95), Item("Cubeta exprimidora", 380), Item("Escoba industrial", 85),
         Item("Jalador de piso", 110), Item("Recogedor con mango", 70), Item("Señalamiento piso mojado", 120),
         Item("Carro de limpieza", 2400, slow_mover=True), Item("Aspiradora industrial", 5200, slow_mover=True),
         Item("Lavadora de pisos", 18500, slow_mover=True), Item("Pulidora de pisos", 12800, slow_mover=True),
         Item("Hidrolavadora", 8900, slow_mover=True)),
        demand_weight=0.9,
    ),
    CategorySpec(
        "EPP", "Equipo de protección personal", 0.35, ("v_epp", "v_epp2"),
        (("Estándar", 1.0), ("Industrial", 1.4), ("Premium", 2.0), ("Paquete 10", 8.0)),
        (Item("Guante de nitrilo", 48), Item("Guante de carnaza", 55), Item("Lentes de seguridad", 42),
         Item("Casco de seguridad", 120), Item("Tapón auditivo", 18), Item("Respirador media cara", 310),
         Item("Cubrebocas KN95", 12), Item("Chaleco reflejante", 75), Item("Botas de seguridad", 520),
         Item("Arnés de seguridad", 980), Item("Careta para esmerilar", 190), Item("Overol desechable", 85)),
        demand_weight=1.2,
    ),
    CategorySpec(
        "HMA", "Herramienta manual", 0.40, ("v_hma",), _TIERS,
        (Item("Desarmador", 45), Item("Pinza de electricista", 140), Item("Llave combinada", 85),
         Item("Martillo de uña", 160), Item("Juego de dados", 650), Item("Llave Stillson", 310),
         Item("Flexómetro", 95), Item("Nivel de burbuja", 180), Item("Arco con segueta", 150),
         Item("Pinza de presión", 170), Item("Cincel", 90), Item("Juego de llaves Allen", 130)),
        demand_weight=0.9,
    ),
    CategorySpec(
        "HEL", "Herramienta eléctrica", 0.30, ("v_hel",),
        (("Básico", 1.0), ("Profesional", 1.5), ("Inalámbrico 20V", 1.9), ("Kit con maletín", 2.6)),
        (Item("Taladro percutor", 1250), Item("Esmeriladora angular", 980), Item("Rotomartillo", 2600),
         Item("Sierra circular", 2100), Item("Atornillador de impacto", 1650), Item("Caladora", 1400),
         Item("Pulidora angular", 1900), Item("Lijadora orbital", 1150), Item("Sierra ingletadora", 4300)),
        demand_weight=1.0, margin_erosion=True,
    ),
    CategorySpec(
        "TOR", "Tornillería y fijación", 0.48, ("v_tor",),
        (('1/4" caja 100', 1.0), ('5/16" caja 100', 1.3), ('3/8" caja 100', 1.7),
         ('1/2" caja 50', 1.9), ('5/8" caja 25', 1.8), ('3/4" caja 25', 2.4)),
        (Item("Tornillo hexagonal grado 5", 145), Item("Tuerca hexagonal", 60), Item("Rondana plana", 35),
         Item("Taquete de plástico", 28), Item("Pija para lámina", 52), Item("Ancla expansiva", 210),
         Item("Tornillo allen", 165), Item("Remache pop", 48), Item("Birlo roscado", 190),
         Item("Tornillo de cabeza plana", 120)),
        demand_weight=0.8,
    ),
    CategorySpec(
        "ADH", "Adhesivos y selladores", 0.36, ("v_adh",),
        (("Chico", 1.0), ("Mediano", 1.7), ("Grande", 2.8)),
        (Item("Silicón acético", 62), Item("Sellador de poliuretano", 98), Item("Pegamento epóxico", 85),
         Item("Cinta de aislar", 18), Item("Cinta teflón", 9), Item("Cinta ducto", 45),
         Item("Adhesivo de contacto", 120), Item("Espuma de poliuretano", 110), Item("Pegamento para PVC", 55),
         Item("Cinta doble cara", 38)),
        demand_weight=0.5,
    ),
    CategorySpec(
        "LUB", "Lubricantes", 0.33, ("v_lub",), (("1 L", 1.0), ("4 L", 3.7), ("19 L", 16.5), ("208 L", 170.0)),
        (Item("Aceite hidráulico ISO 68", 58), Item("Grasa multipropósito", 72), Item("Aceite para motor 15W40", 85),
         Item("Lubricante en aerosol", 95), Item("Aceite para engranes", 92), Item("Aceite de corte soluble", 70),
         Item("Grasa grado alimenticio", 140), Item("Aceite dieléctrico", 110)),
        demand_weight=0.7,
    ),
    CategorySpec(
        "ELE", "Material eléctrico", 0.34, ("v_ele",),
        (("Estándar", 1.0), ("Industrial", 1.5), ("Premium", 2.0), ("Paquete 10", 8.5)),
        (Item("Cable THW calibre 12 (100 m)", 980), Item("Cable THW calibre 10 (100 m)", 1450),
         Item("Contacto dúplex", 38), Item("Apagador sencillo", 32), Item("Centro de carga", 420),
         Item("Interruptor termomagnético", 160), Item("Luminaria LED", 380), Item("Foco LED", 42),
         Item("Tubo conduit", 85), Item("Extensión eléctrica", 150), Item("Clavija industrial", 95)),
        demand_weight=0.8,
    ),
    CategorySpec(
        "PLO", "Plomería", 0.40, ("v_plo",), (('1/2"', 1.0), ('3/4"', 1.4), ('1"', 2.0), ('2"', 3.8)),
        (Item("Tubo PVC hidráulico (6 m)", 120), Item("Codo PVC 90°", 9), Item("Llave de paso", 85),
         Item("Válvula de esfera", 140), Item("Manguera reforzada (15 m)", 260), Item("Llave mezcladora", 520),
         Item("Céspol", 95), Item("Conector flexible", 55)),
        demand_weight=0.5,
    ),
    CategorySpec(
        "EMB", "Empaque y embalaje", 0.22, ("v_emb", "v_emb2"),
        (("Chico", 1.0), ("Mediano", 1.5), ("Grande", 2.2), ("Industrial", 3.5)),
        (Item("Playo stretch", 165), Item("Cinta canela", 22), Item("Caja de cartón corrugado", 18),
         Item("Fleje de polipropileno", 340), Item("Bolsa para basura", 95), Item("Esquinero de cartón", 6),
         Item("Etiqueta térmica (rollo)", 75), Item("Bolsa de plástico transparente", 60),
         Item("Plástico burbuja", 210), Item("Despachador de cinta", 140)),
        demand_weight=1.0,
    ),
)  # fmt: skip

# ---------- customers ----------

# Industry -> (name prefixes, category affinity weights by category code)
INDUSTRIES: dict[str, tuple[tuple[str, ...], dict[str, float]]] = {
    "manufactura": (
        ("Metalmecánica", "Plásticos", "Autopartes", "Manufacturas", "Maquiladora", "Troquelados"),
        {"EPP": 3, "HMA": 2, "HEL": 2, "TOR": 3, "LUB": 3, "EMB": 2, "QLI": 1, "PAP": 1, "ELE": 1},
    ),
    "servicios_limpieza": (
        ("Servicios de Limpieza", "Mantenimiento Integral", "Facility Services", "Limpieza Profesional"),
        {"QLI": 4, "PAP": 4, "EQL": 3, "EPP": 1},
    ),
    "hoteleria": (
        ("Hotel", "Restaurante", "Comedor Industrial", "Banquetes"),
        {"QLI": 3, "PAP": 4, "EQL": 1, "PLO": 1, "ELE": 1, "EMB": 1},
    ),
    "construccion": (
        ("Constructora", "Edificaciones", "Obras y Proyectos", "Desarrollos"),
        {"HEL": 3, "HMA": 3, "TOR": 2, "ADH": 2, "ELE": 2, "PLO": 2, "EPP": 2},
    ),
    "salud": (
        ("Clínica", "Laboratorio", "Hospital", "Consultorios"),
        {"QLI": 4, "PAP": 3, "EPP": 2, "EQL": 1},
    ),
    "logistica": (
        ("Logística", "Transportes", "Centro de Distribución", "Almacenadora"),
        {"EMB": 4, "EPP": 2, "LUB": 2, "TOR": 1, "PAP": 1},
    ),
    "ferreteria": (
        ("Ferretería", "Ferretera", "Materiales", "Tlapalería"),
        {c.code: 1.5 for c in CATEGORIES},
    ),
}

INDUSTRY_MIX: dict[str, float] = {
    "manufactura": 0.30, "servicios_limpieza": 0.14, "hoteleria": 0.12, "construccion": 0.14,
    "salud": 0.08, "logistica": 0.10, "ferreteria": 0.12,
}  # fmt: skip

NAME_WORDS: tuple[str, ...] = (
    "Garza", "Cantú", "Montemayor", "Elizondo", "Leal", "Zambrano", "Villarreal", "Treviño", "Salinas",
    "Lozano", "Cavazos", "Guajardo", "Sepúlveda", "Rangel", "Benavides", "Quiroga", "Tamez", "Escamilla",
    "Ancira", "Barragán", "Cerda", "Dávila", "Fuentes", "Hinojosa", "Ibarra", "Lara", "Medina", "Olivares",
    "Palacios", "Rocha", "Santos", "Tijerina", "Urdiales", "Valdez", "Zertuche", "Alanís", "Bernal",
    "Cumbres", "Mitras", "Anáhuac", "Linares", "Huasteca", "Chipinque", "Sierra Alta", "Valle Oriente",
    "Del Carmen", "Cerro Bravo", "Río Bravo", "La Silla", "Altavista", "Contry", "Obispado", "Loma Larga",
    "Bajío Verde", "Cañada", "Colinas", "Puerta Norte", "Nogalar", "Arboledas", "Los Altos",
)  # fmt: skip

NAME_SUFFIXES: tuple[str, ...] = ("S.A. de C.V.", "S.A. de C.V.", "S. de R.L. de C.V.", "S.A.P.I. de C.V.")

STREET_NAMES: tuple[str, ...] = (
    "Av. Industrial", "Calle Fundidores", "Av. Constitución Demo", "Calle Acero", "Av. Las Torres",
    "Calle Hidalgo", "Av. Juárez", "Calle Morelos", "Av. Universidad", "Calle Zaragoza", "Blvd. Norte",
    "Calle Aldama", "Av. Ruiz Cortines", "Calle Allende", "Av. Revolución", "Blvd. Industrial Sur",
)  # fmt: skip
