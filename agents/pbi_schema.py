"""
Fuente única de verdad del esquema real Power BI (Ventas SRI Pro) y utilidades Polars/Gemini.

Todo nombre de página, tabla de hechos, dimensión y medida DAX coincide exactamente con
`01_insumos.pbit`, `02_schema_extraido/` y `03_config/catalogo_ciiu_limpio.csv`.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Optional

import polars as pl
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
RADAR_DIR = DATA_DIR / "radar"
CATALOGO_CIIU_PATH = BASE_DIR / "03_config" / "catalogo_ciiu_limpio.csv"
EXCEL_VARIABLES_PATH = BASE_DIR / "01_insumos" / "Estructura Base variables Dic 2026.xlsx"
LAYOUT_PBIR_PATH = BASE_DIR / "02_schema_extraido" / "Layout_PBIR.json"

PAGINAS_VISIBLES_PBI: tuple[str, ...] = (
    "Consolidado",
    "YTD",
    "Principal",
    "Categorías",
    "Variación Anual",
    "VariaciónAnual 12Ult Meses",
    "Top 20",
    "Top 20 Ult 12 Meses",
    "Margen Bruto Mensual",
    "Margen Bruto AE",
    "Análisis Por Sector CIIU 1",
    "Análisis Por Sector CIIU 4",
    "Por Empresa",
)

TABLAS_HECHOS: dict[str, list[str]] = {
    "Fact_Ventas": [
        "VentasKey",
        "TiempoKey",
        "TipoContribuyenteKey",
        "CIIUKey",
        "UbicacionKey",
        "OperacionDetalleKey",
        "Monto",
    ],
    "Fact_Compras": [
        "ComprasKey",
        "TiempoKey",
        "TipoContribuyenteKey",
        "CIIUKey",
        "UbicacionKey",
        "OperacionDetalleKey",
        "Monto",
    ],
    "Fact_VentasReales": ["VentasRealesKey", "EmpresaKey", "TiempoKey", "MontoVentas"],
    "Fact_Pronosticos": [
        "PronosticoKey",
        "EmpresaKey",
        "TiempoKey",
        "MontoPronosticado",
        "FechaCargaPronostico",
    ],
}

OPERACIONES_PBI: dict[int, str] = {
    1: "Total Ventas",
    2: "Total Exportaciones",
    3: "Ventas Activos Fijos",
    4: "Total Compras",
    5: "Total Importaciones",
    6: "Compras Activos Fijos",
}

MEDIDAS_DAX_CLAVE: tuple[str, ...] = (
    "Monto Dinámico",
    "Ult12 Ms",
    "Ult12 Ventas",
    "Ult12 Exportaciones",
    "YTD Total",
    "LYTD Total",
    "Dif % YTD vs LYTD",
    "Variacion Anual %",
    "Variacion%Ult12",
    "Total Ventas Exportaciones",
    "Total Compras Importaciones",
    "% Margen Operativo",
    "Margen Bruto Scatter",
    "Tamaño Burbuja Scatter",
    "Total Ventas Reales",
    "Total Pronosticos",
    "Ventas Reales vs Pronosticos",
    "KPI Mes Valor",
    "KPI Mes Var",
    "KPI YTD Valor",
    "KPI YTD Var",
    "KPI 12M Valor",
    "KPI 12M Var",
)

PROVINCIAS_PRINCIPALES_EC: tuple[str, ...] = (
    "Pichincha",
    "Guayas",
    "Azuay",
    "Manabí",
    "El Oro",
    "Tungurahua",
    "Los Ríos",
    "Santo Domingo de los Tsáchilas",
    "Imbabura",
    "Loja",
)

# Diccionario de alias ejecutivos cortos para DimCIIU[Nivel1_Descripcion] (cero truncamientos '...')
ALIAS_CIIU_CORTO: dict[str, str] = {
    "comercio al por mayor y al por menor": "Comercio Mayor/Menor",
    "industrias manufactureras": "Industria Manufacturera",
    "agricultura, ganaderia, silvicultura y pesca": "Agropecuario y Pesca",
    "transporte y almacenamiento": "Transporte y Logística",
    "actividades profesionales, cientificas y tecnicas": "Servicios Profesionales",
    "actividades financieras y de seguros": "Finanzas y Seguros",
    "construccion": "Construcción",
    "actividades de atencion de la salud humana": "Salud Humana",
    "explotacion de minas y canteras": "Minas y Canteras",
    "informacion y comunicacion": "Información y Com.",
    "actividades de servicios administrativos": "Servicios Administrativos",
    "suministro de electricidad": "Electricidad y Gas",
    "actividades de alojamiento": "Alojamiento y Comidas",
    "otras actividades de servicios": "Otros Servicios",
    "actividades inmobiliarias": "Inmobiliarias",
    "ensenanza": "Enseñanza",
    "administracion publica": "Administración Pública",
    "distribucion de agua": "Agua y Saneamiento",
    "artes, entretenimiento": "Artes y Recreación",
}

# Lista blanca de medios económicos verificados Ecuador / LATAM / Finanzas Globales
_FUENTES_PERMITIDAS: tuple[str, ...] = (
    "primicias",
    "el universo",
    "el comercio",
    "expreso",
    "la hora",
    "diario la hora",
    "vistazo",
    "forbes ecuador",
    "forbes",
    "el diario",
    "lexis ecuador",
    "lexis",
    "teleamazonas",
    "ecuavisa",
    "plan v",
    "gk",
    "ekos",
    "gestión",
    "gestion",
    "el telégrafo",
    "el telegrafo",
    "metro ecuador",
    "radio pichincha",
    "confirmado",
    "ecuador",
    "quito",
    "guayaquil",
    "cuenca",
    "sri",
    "bce",
    "banco central",
    "banco mundial",
    "fmi",
    "cepal",
    "bid",
    "caf",
    "un news",
    "onu",
    "bloomberg",
    "reuters",
    "financial times",
    "efe",
    "infobae",
    "américa economía",
    "america economia",
    "portafolio",
    "el economista",
    "expansión",
    "expansion",
    "el país",
    "el pais",
    "bbc",
    "cnn",
    "la república",
    "la republica",
    "investing",
    "yahoo",
    "swissinfo",
    "dw",
    "france 24",
    "voz de américa",
)

_FUENTES_EXCLUIDAS: tuple[str, ...] = (
    "new haven register",
    "ct insider",
    "ctpost",
    "sfgate",
    "chron",
    "patch",
    "tmz",
    "daily mail",
    "the sun",
    "mirror",
    "local10",
    "click2houston",
    "miami herald",
    "ny post",
)


def alias_ciiu_corto(texto: str) -> str:
    """Devuelve alias ejecutivo corto para macrosectores CIIU eliminando textos largos y '...'."""
    import unicodedata

    raw = str(texto or "").strip().rstrip(".")
    if not raw:
        return "Sector CIIU"
    norm = "".join(
        ch for ch in unicodedata.normalize("NFKD", raw.lower()) if not unicodedata.combining(ch)
    )
    for pref, alias in ALIAS_CIIU_CORTO.items():
        if pref in norm:
            return alias
    return raw


def es_fuente_economica_valida(fuente: str, url: str = "") -> bool:
    """Filtra medios locales extranjeros irrelevantes y exige fuentes Ecuador/LATAM/finanzas globales."""
    f_low = str(fuente or "").strip().lower()
    u_low = str(url or "").strip().lower()
    if not f_low:
        return False
    if any(bad in f_low or bad in u_low for bad in _FUENTES_EXCLUIDAS):
        return False
    if ".ec/" in u_low or u_low.endswith(".ec") or ".gob.ec" in u_low:
        return True
    return any(ok in f_low for ok in _FUENTES_PERMITIDAS)


def cargar_catalogo_ciiu_polars() -> pl.DataFrame:
    """Carga el catálogo CIIU real en Polars (rendimiento sub-segundo)."""
    if not CATALOGO_CIIU_PATH.exists():
        return pl.DataFrame(
            schema={
                "actividad": pl.Utf8,
                "nivel_4": pl.Utf8,
                "nivel_5": pl.Utf8,
                "nivel_6": pl.Utf8,
                "ciiu": pl.Utf8,
                "personas_naturales": pl.Float64,
                "sociedades": pl.Float64,
                "total_referencial": pl.Float64,
            }
        )
    df = pl.read_csv(
        CATALOGO_CIIU_PATH,
        infer_schema_length=5000,
        null_values=["", "NA", "null", "None"],
    )
    for col in ("personas_naturales", "sociedades", "total_referencial"):
        if col in df.columns:
            df = df.with_columns(pl.col(col).cast(pl.Float64, strict=False).fill_null(0.0))
    return df


def resumen_macrosectores_polars(top_n: int = 12) -> list[dict[str, Any]]:
    """Agrega los macrosectores reales (Nivel1_Descripcion) por volumen referencial SRI con Polars."""
    df = cargar_catalogo_ciiu_polars()
    if df.is_empty() or "actividad" not in df.columns:
        return []
    agg = (
        df.filter(pl.col("actividad").is_not_null() & (pl.col("actividad") != "Sin Info"))
        .group_by("actividad")
        .agg(
            pl.col("total_referencial").sum().alias("total_usd"),
            pl.col("sociedades").sum().alias("sociedades_usd"),
            pl.col("personas_naturales").sum().alias("personas_naturales_usd"),
            pl.col("nivel_4").n_unique().alias("subsectores_n4"),
            pl.col("ciiu").n_unique().alias("codigos_ciiu"),
            pl.col("nivel_4").first().alias("subsector_principal"),
        )
        .sort("total_usd", descending=True)
    )
    total_mercado = float(agg["total_usd"].sum() or 1.0)
    agg = agg.with_columns(
        ((pl.col("total_usd") / total_mercado) * 100.0).round(2).alias("participacion_pct"),
        (
            (pl.col("sociedades_usd") / pl.when(pl.col("total_usd") > 0).then(pl.col("total_usd")).otherwise(1.0))
            * 100.0
        )
        .round(1)
        .alias("peso_sociedades_pct"),
    )
    return agg.head(top_n).to_dicts()


def obtener_macrosectores_reales() -> list[str]:
    """Retorna la lista ordenada de macrosectores reales de DimCIIU[Nivel1_Descripcion]."""
    return [r["actividad"] for r in resumen_macrosectores_polars(top_n=25)]


def crear_cliente_gemini() -> tuple[Optional[Any], str]:
    """Inicializa google.genai.Client usando GEMINI_API_KEY sin exponer secretos."""
    env_file = BASE_DIR / ".env"
    if env_file.exists():
        load_dotenv(env_file, override=False)
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    modelo = os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip() or "gemini-2.5-flash"
    if not api_key:
        return None, modelo
    try:
        from google import genai

        return genai.Client(api_key=api_key), modelo
    except Exception:
        return None, modelo
