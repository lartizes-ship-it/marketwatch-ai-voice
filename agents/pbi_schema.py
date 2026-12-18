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


def _norm_sin_tildes(texto: Any) -> str:
    import unicodedata

    return "".join(
        ch for ch in unicodedata.normalize("NFKD", str(texto or "").lower()) if not unicodedata.combining(ch)
    ).strip()


def resumen_subsectores_por_macrosector_polars(
    macrosector: str,
    top_n: int = 10,
) -> list[dict[str, Any]]:
    """
    Extrae del catálogo oficial SRI (`DimCIIU[Nivel4_Descripcion]`) los subsectores reales
    pertenecientes al macrosector especificado (drill-down determinista sin datos sintéticos).
    """
    df = cargar_catalogo_ciiu_polars()
    if df.is_empty() or "actividad" not in df.columns or not str(macrosector or "").strip():
        return []

    objetivo_alias = _norm_sin_tildes(alias_ciiu_corto(macrosector))
    objetivo_raw = _norm_sin_tildes(macrosector)

    actividades_match: list[str] = []
    for act in df["actividad"].drop_nulls().unique().to_list():
        act_str = str(act)
        act_alias = _norm_sin_tildes(alias_ciiu_corto(act_str))
        act_norm = _norm_sin_tildes(act_str)
        if (
            act_alias == objetivo_alias
            or (len(objetivo_alias) >= 5 and objetivo_alias in act_alias)
            or (len(objetivo_raw) >= 5 and (objetivo_raw in act_norm or act_norm in objetivo_raw))
        ):
            actividades_match.append(act_str)

    if not actividades_match:
        return []

    sub = df.filter(pl.col("actividad").is_in(actividades_match))
    if sub.is_empty():
        return []

    col_sub = "nivel_4" if sub["nivel_4"].n_unique() >= 4 else ("nivel_5" if sub["nivel_5"].n_unique() >= 2 else "nivel_4")
    agg = (
        sub.filter(pl.col(col_sub).is_not_null() & (pl.col(col_sub) != "Sin Info"))
        .group_by(col_sub)
        .agg(
            pl.col("total_referencial").sum().alias("total_usd"),
            pl.col("sociedades").sum().alias("sociedades_usd"),
            pl.col("personas_naturales").sum().alias("personas_naturales_usd"),
            pl.col("ciiu").n_unique().alias("codigos_ciiu"),
        )
        .sort("total_usd", descending=True)
    )
    if agg.is_empty():
        return []

    tot_sec = float(agg["total_usd"].sum() or 1.0)
    agg = agg.with_columns(
        ((pl.col("total_usd") / tot_sec) * 100.0).round(2).alias("participacion_pct"),
        (
            (pl.col("sociedades_usd") / pl.when(pl.col("total_usd") > 0).then(pl.col("total_usd")).otherwise(1.0))
            * 100.0
        )
        .round(1)
        .alias("peso_sociedades_pct"),
    )
    salida: list[dict[str, Any]] = []
    for r in agg.head(top_n).iter_rows(named=True):
        salida.append(
            {
                "subsector": str(r[col_sub]).rstrip("."),
                "macrosector": alias_ciiu_corto(actividades_match[0]),
                "actividad_completa": actividades_match[0],
                "total_usd": float(r["total_usd"] or 0.0),
                "sociedades_usd": float(r["sociedades_usd"] or 0.0),
                "personas_naturales_usd": float(r["personas_naturales_usd"] or 0.0),
                "participacion_pct": float(r["participacion_pct"] or 0.0),
                "peso_sociedades_pct": float(r["peso_sociedades_pct"] or 0.0),
                "codigos_ciiu": int(r["codigos_ciiu"] or 0),
            }
        )
    return salida


def detectar_unidad_metrica(
    df_cruce: Any = None,
    col_val: Optional[str] = None,
    pregunta: str = "",
) -> str:
    """
    Detector determinista de unidad métrica del cruce activo:
      - 'PCT': variaciones %, márgenes %, tasas, participación %, brechas.
      - 'RATIO': índices, ratios, coeficientes, multiplicadores.
      - 'CONTEO': conteos de empresas, RUCs, contribuyentes, cantidad.
      - 'USD_M': montos monetarios >= 1,000,000 USD.
      - 'USD': montos monetarios < 1,000,000 USD.
    """
    import pandas as pd

    col_norm = _norm_sin_tildes(col_val or "")
    preg_norm = _norm_sin_tildes(pregunta or "")

    vals: list[float] = []
    if df_cruce is not None:
        try:
            if isinstance(df_cruce, pl.DataFrame):
                cols_num = [c for c, dt in zip(df_cruce.columns, df_cruce.dtypes) if dt.is_numeric()]
                c_use = col_val if (col_val and col_val in df_cruce.columns) else (cols_num[0] if cols_num else None)
                if c_use:
                    col_norm = _norm_sin_tildes(c_use)
                    vals = [float(x) for x in df_cruce[c_use].drop_nulls().to_list() if isinstance(x, (int, float))]
            elif isinstance(df_cruce, pd.DataFrame) and not df_cruce.empty:
                cols_num = [c for c in df_cruce.columns if pd.api.types.is_numeric_dtype(df_cruce[c]) and not pd.api.types.is_bool_dtype(df_cruce[c])]
                c_use = col_val if (col_val and col_val in df_cruce.columns) else (cols_num[0] if cols_num else None)
                if c_use:
                    col_norm = _norm_sin_tildes(c_use)
                    ser = pd.to_numeric(df_cruce[c_use], errors="coerce").dropna()
                    vals = [float(x) for x in ser.tolist()]
        except Exception:
            vals = []

    tokens_pct = ("%", "pct", "porcent", "margen", "var", "dif ", "crec", "tasa", "brecha", "participa", "yo y", "yoy", "lytd")
    tokens_ratio = ("ratio", "indice", "coeficiente", "multiplicador", "rotacion", "eficiencia", "score")
    tokens_conteo = ("conteo", "cantidad", "numero", "nro", "empresas", "contribuyentes", "rucs", "clientes", "transacciones")

    if any(t in col_norm for t in tokens_pct):
        return "PCT"
    if any(t in col_norm for t in tokens_ratio):
        return "RATIO"
    if any(t in col_norm for t in tokens_conteo) and not any(m in col_norm for m in ("monto", "venta", "compra", "usd")):
        return "CONTEO"

    max_abs = max((abs(v) for v in vals), default=0.0)
    hay_negativos = any(v < 0 for v in vals)

    # Si los valores son pequeños/decimales y la pregunta pide variación/margen/tasa/porcentaje
    if max_abs <= 250.0 and any(t in preg_norm for t in ("%", "porcentaje", "variacion", "margen", "tasa", "crecimiento", "participacion", "brecha", "dif %")):
        if not any(m in col_norm for m in ("usd", "dolar", "millon")):
            return "PCT"
    if max_abs <= 100.0 and any(t in preg_norm for t in tokens_ratio):
        return "RATIO"
    if max_abs <= 1.5 and vals and (hay_negativos or "promedio nacional" in preg_norm):
        return "PCT"

    if max_abs >= 1_000_000.0:
        return "USD_M"
    return "USD"


def formatear_valor_unidad(valor: float, unidad: str, incluir_signo: bool = False) -> str:
    """Formatea un valor respetando estrictamente su unidad real (NUNCA `$` en porcentajes/ratios/conteos)."""
    v = float(valor or 0.0)
    if abs(v) < 1e-9:
        v = 0.0
    signo = "+" if (incluir_signo and v > 0) else ""
    if unidad == "PCT":
        return f"{signo}{v:,.1f}%"
    if unidad == "RATIO":
        return f"{signo}{v:,.2f}x"
    if unidad == "CONTEO":
        return f"{signo}{v:,.0f}"
    if unidad == "USD_M":
        return f"{signo}${v:,.1f} M"
    return f"{signo}${v:,.2f}"


def extraer_filtros_desde_consulta(
    pregunta: str = "",
    df_cruce: Any = None,
    filtros_base: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """
    Infiere de forma determinista el diccionario canónico `filtros_detectados` para una consulta:
      `macrosector`, `territorio`, `operacion`, `periodo`, `empresa`.
    """
    import re

    fb = dict(filtros_base or {})
    preg_norm = _norm_sin_tildes(pregunta)

    # 1. Macrosector CIIU (desde filtros_base, pregunta o filas del df_cruce)
    macrosector = ""
    if fb.get("macrosector"):
        macrosector = alias_ciiu_corto(str(fb["macrosector"]))
    elif fb.get("sectores_ciiu_n1"):
        s_list = fb["sectores_ciiu_n1"]
        if isinstance(s_list, list) and s_list:
            macrosector = alias_ciiu_corto(str(s_list[0]))
        elif isinstance(s_list, str) and s_list.strip():
            macrosector = alias_ciiu_corto(s_list)

    if not macrosector:
        alias_busqueda = [
            ("finanzas y seguros", "Finanzas y Seguros"),
            ("financieras y de seguros", "Finanzas y Seguros"),
            ("sector financiero", "Finanzas y Seguros"),
            ("banca y seguros", "Finanzas y Seguros"),
            ("comercio mayor/menor", "Comercio Mayor/Menor"),
            ("comercio al por mayor", "Comercio Mayor/Menor"),
            ("industrias manufactureras", "Industria Manufacturera"),
            ("manufactura", "Industria Manufacturera"),
            ("agropecuario", "Agropecuario y Pesca"),
            ("agricultura", "Agropecuario y Pesca"),
            ("construccion", "Construcción"),
            ("transporte y almacenamiento", "Transporte y Logística"),
            ("transporte y logistica", "Transporte y Logística"),
            ("minas y canteras", "Minas y Canteras"),
            ("mineria", "Minas y Canteras"),
            ("salud humana", "Salud Humana"),
            ("servicios profesionales", "Servicios Profesionales"),
            ("informacion y comunicacion", "Información y Com."),
            ("electricidad", "Electricidad y Gas"),
            ("alojamiento", "Alojamiento y Comidas"),
            ("inmobiliarias", "Inmobiliarias"),
            ("ensenanza", "Enseñanza"),
        ]
        for clave, alias_ok in alias_busqueda:
            if clave in preg_norm:
                macrosector = alias_ok
                break

    if not macrosector and df_cruce is not None:
        try:
            cols = list(df_cruce.columns)
            for c in cols:
                vals_c = [str(v) for v in (df_cruce[c].to_list() if hasattr(df_cruce[c], "to_list") else df_cruce[c].tolist())[:10]]
                for v in vals_c:
                    al = alias_ciiu_corto(v)
                    if al != str(v).strip().rstrip(".") and al != "Sector CIIU":
                        macrosector = al
                        break
                    v_norm = _norm_sin_tildes(v)
                    if "finanzas y seguros" in v_norm or "financier" in v_norm:
                        macrosector = "Finanzas y Seguros"
                        break
                if macrosector:
                    break
        except Exception:
            pass

    # 2. Territorio (Provincia / Cantón)
    territorio = str(fb.get("territorio") or "").strip()
    if not territorio:
        provs = fb.get("provincias") or []
        cants = fb.get("cantones") or []
        partes_t = [str(x) for x in (provs if isinstance(provs, list) else [provs]) if str(x).strip()]
        partes_t += [str(x) for x in (cants if isinstance(cants, list) else [cants]) if str(x).strip()]
        if partes_t:
            territorio = ", ".join(dict.fromkeys(partes_t))
    if not territorio:
        encontrados_t: list[str] = []
        ciudades_map = {
            "quito": "Quito (Pichincha)",
            "guayaquil": "Guayaquil (Guayas)",
            "cuenca": "Cuenca (Azuay)",
            "manta": "Manta (Manabí)",
            "ambato": "Ambato (Tungurahua)",
            "machala": "Machala (El Oro)",
        }
        for tok, etq in ciudades_map.items():
            if tok in preg_norm:
                encontrados_t.append(etq)
        for p in PROVINCIAS_PRINCIPALES_EC:
            if _norm_sin_tildes(p) in preg_norm and not any(p in e for e in encontrados_t):
                encontrados_t.append(p)
        territorio = ", ".join(encontrados_t) if encontrados_t else "Nacional (Ecuador · SRI)"

    # 3. Operación
    operacion = str(fb.get("operacion") or "").strip()
    if not operacion:
        if "exportacion" in preg_norm:
            operacion = "Total Exportaciones"
        elif "importacion" in preg_norm:
            operacion = "Total Importaciones"
        elif "compra" in preg_norm and "venta" not in preg_norm:
            operacion = "Total Compras"
        elif "margen" in preg_norm:
            operacion = "% Margen Operativo"
        elif "variacion" in preg_norm or "crecimiento" in preg_norm:
            operacion = "Variación % (Ult12 Ms)"
        else:
            operacion = "Total Ventas"

    # 4. Período
    periodo = str(fb.get("periodo") or "").strip()
    if not periodo:
        anios = fb.get("anios") or []
        if isinstance(anios, list) and anios:
            periodo = ", ".join(str(a) for a in anios)
        else:
            anios_preg = sorted(set(re.findall(r"\b(202[0-9])\b", str(pregunta or ""))))
            if anios_preg:
                periodo = "–".join([anios_preg[0], anios_preg[-1]]) if len(anios_preg) > 1 else anios_preg[0]
            elif "12" in preg_norm or "ult12" in preg_norm:
                periodo = "Últimos 12 Meses (Ult12 Ms)"
            elif "ytd" in preg_norm:
                periodo = "YTD vs. LYTD"
            else:
                periodo = "Corte Activo (2025–2026)"

    # 5. Empresa
    empresa = str(fb.get("empresa") or "").strip()
    if not empresa and df_cruce is not None:
        try:
            for c in df_cruce.columns:
                if "empresa" in str(c).lower() or "ruc" in str(c).lower():
                    n_emp = len(df_cruce)
                    empresa = f"Corte Empresas ({n_emp} firmas)"
                    break
        except Exception:
            pass

    return {
        "macrosector": macrosector or "Consolidado Multisectorial",
        "territorio": territorio,
        "operacion": operacion,
        "periodo": periodo,
        "empresa": empresa or "Todas las Empresas (SRI)",
        "anios": fb.get("anios") or [],
        "provincias": fb.get("provincias") or [],
        "cantones": fb.get("cantones") or [],
        "sectores_ciiu_n1": [macrosector] if macrosector else (fb.get("sectores_ciiu_n1") or []),
    }


def calcular_query_hash(
    pregunta_exacta: str,
    filtros_detectados: dict[str, Any],
    df_cruce: Any = None,
) -> str:
    """SHA-256 canónico de `(pregunta_exacta + str(filtros_detectados) + str(df_cruce.shape))`."""
    import hashlib

    shape_str = str(getattr(df_cruce, "shape", (0, 0)))
    base = f"{str(pregunta_exacta or '').strip()}|{str(filtros_detectados)}|{shape_str}"
    return hashlib.sha256(base.encode("utf-8")).hexdigest()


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
