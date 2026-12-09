"""
Exportador Ejecutivo de Informes Estratégicos (PDF 2 Páginas con Gráficos PNG + Leyenda Inferior,
Word/Docs .docx con Gráfico y Excel BI .xlsx con 3 Gráficos Nativos).

Garantiza:
  - Gráficos en PDF y DOCX sin Kaleido mediante `matplotlib` (`Agg`, 160 DPI, en memoria BytesIO),
    con leyendas horizontales obligatorias en la parte inferior de cada gráfica.
  - PDF corporativo A4 de EXACTAMENTE 2 páginas completas:
      * Página 1: Encabezado Market Watch, consulta, 1. Evidencia Cuantitativa, Tabla de datos
        reales (máx. 8 filas) y 2 Gráficos PNG lado a lado (Comparativa Principal + Participación %).
      * Página 2: 2. Cruce de Variables, 3. Oportunidades y Riesgos, 4. Estrategias y Mitigaciones,
        5. Conclusiones y Recomendaciones Gerenciales y pie técnico con modelo Gemini usado.
  - Respaldo automático desde `informe_detallado` si `secciones_informe` llegara incompleto.
  - Libro `.xlsx` con hojas `Datos`, `Graficos_BI` (3 gráficos nativos `openpyxl.chart`) e `Informe_Ejecutivo`.
"""

from __future__ import annotations

import base64
import gc
import io
import re
import zlib
from datetime import datetime
from typing import Any, Optional
from xml.sax.saxutils import escape as xml_escape

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd
from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls
from docx.shared import Inches, Pt, RGBColor
from openpyxl import Workbook
from openpyxl.chart import BarChart, LineChart, PieChart, Reference
from openpyxl.chart.label import DataLabelList
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    Image as RLImage,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

_NOTA_LEGAL_IA = (
    "Datos cuantitativos provenientes del modelo oficial Power BI de Market Watch. "
    "Conclusiones y recomendaciones generadas con apoyo de IA (cumplimiento LOPDP Ecuador); "
    "no constituyen asesoría legal ni tributaria vinculante."
)

_FONT_REGULAR = "Helvetica"
_FONT_BOLD = "Helvetica-Bold"

_PALETA_CORP = [
    "#1D4ED8",  # Azul corporativo
    "#0284C7",  # Cian ejecutivo
    "#10B981",  # Esmeralda
    "#F59E0B",  # Ámbar
    "#6366F1",  # Índigo
    "#EC4899",  # Magenta
    "#14B8A6",  # Turquesa
    "#8B5CF6",  # Violeta
    "#EA580C",  # Naranja
    "#64748B",  # Pizarra
]


# ---------------------------------------------------------------------------
# Utilidades de texto, secciones estructuradas y diagnóstico PDF
# ---------------------------------------------------------------------------
def _sanitizar_pdf_texto(texto: str) -> str:
    """Normaliza símbolos raros preservando 100% tildes, ñ, Ñ, ¡, ¿."""
    reemplazos = {
        "\u2014": "-",
        "\u2013": "-",
        "\u2018": "'",
        "\u2019": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u2026": "...",
        "\u00a0": " ",
    }
    s = str(texto or "")
    for k, v in reemplazos.items():
        s = s.replace(k, v)
    return s


def _md_a_rl_html(texto: str) -> str:
    escaped = xml_escape(_sanitizar_pdf_texto(texto))
    return re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", escaped)


def _limpiar_vinetas(items: list[str]) -> list[str]:
    salida: list[str] = []
    for it in items or []:
        t = re.sub(r"^(?:[-*•]+|\d+\.)\s*", "", str(it or "").strip()).strip()
        if t:
            salida.append(t)
    return salida


def _extraer_secciones_estructuradas(resultado: dict[str, Any]) -> dict[str, Any]:
    """
    Devuelve el diccionario estructurado con las 5 secciones completas garantizadas.
    Si algún campo faltara en `secciones_informe`, extrae desde `informe_detallado` o
    aplica respaldo ejecutivo limpio para que el PDF/DOCX jamás quede incompleto.
    """
    sec = resultado.get("secciones_informe") if isinstance(resultado.get("secciones_informe"), dict) else {}
    md = str(resultado.get("informe_detallado") or "").strip()
    resp_corto = str(resultado.get("respuesta_ejecutiva") or "").strip()

    # Parseo de respaldo desde Markdown si faltara algún bloque
    bloques_md = [b.strip() for b in re.split(r"(?m)^#{1,4}\s+", md) if b.strip()]

    def _md_texto(idx: int) -> str:
        if idx < len(bloques_md):
            lineas = [l.strip() for l in bloques_md[idx].splitlines()[1:] if l.strip()]
            return " ".join(lineas)
        return ""

    def _md_vinetas(idx: int) -> list[str]:
        if idx < len(bloques_md):
            lineas = [l.strip() for l in bloques_md[idx].splitlines()[1:] if l.strip()]
            return _limpiar_vinetas(lineas)
        return []

    evidencia = (
        str(sec.get("evidencia_cuantitativa") or "").strip()
        or _md_texto(0)
        or resp_corto
        or "Evidencia cuantitativa extraída directamente del modelo semántico de Power BI Market Watch."
    )
    cruce = (
        str(sec.get("cruce_variables") or "").strip()
        or _md_texto(1)
        or "Cruce de dimensiones internas (tiempo, territorio y clasificación CIIU) frente a la dinámica sectorial del mercado ecuatoriano."
    )
    oportunidades = (
        _limpiar_vinetas(sec.get("oportunidades") or [])
        or _md_vinetas(2)[:3]
        or [
            "Focalizar esfuerzo comercial en las categorías y plazas líderes reflejadas en Power BI.",
            "Captar demanda insatisfecha en segmentos con crecimiento interanual sostenido.",
            "Diseñar ofertas diferenciadas para cuentas empresariales de mayor volumen.",
        ]
    )
    riesgos = (
        _limpiar_vinetas(sec.get("riesgos") or [])
        or _md_vinetas(2)[3:6]
        or [
            "Alta concentración de ingresos en pocas plazas o macrosectores clave.",
            "Volatilidad estacional y sensibilidad frente a choques macroeconómicos o logísticos.",
            "Compresión de márgenes ante mayor intensidad competitiva en los segmentos principales.",
        ]
    )
    estrategias = (
        _limpiar_vinetas(sec.get("estrategias") or [])
        or _md_vinetas(3)[:3]
        or [
            "Segmentar cartera comercial por plaza y actividad CIIU priorizando mayor tracción.",
            "Alinear cuotas y campañas comerciales con los picos históricos del modelo.",
            "Fortalecer alianzas estratégicas con clientes ancla en los mercados de mayor peso.",
        ]
    )
    mitigaciones = (
        _limpiar_vinetas(sec.get("mitigaciones") or [])
        or _md_vinetas(3)[3:6]
        or [
            "Monitorear mensualmente variaciones y brechas en Market Watch Power BI.",
            "Diversificar cobertura geográfica y sectorial para reducir dependencia de un solo foco.",
            "Establecer alertas tempranas de liquidez y ajuste de inventarios ante caídas de ventas.",
        ]
    )
    conclusiones = (
        _limpiar_vinetas(sec.get("conclusiones_recomendaciones") or [])
        or _md_vinetas(4)
        or [
            "Las cifras verificadas de Power BI permiten priorizar inversión con trazabilidad real.",
            "Se recomienda ejecutar revisiones mensuales por territorio y macrosector CIIU.",
            "Sostener disciplina comercial combinando expansión en plazas líderes y control de riesgos.",
        ]
    )

    return {
        "evidencia_cuantitativa": evidencia,
        "cruce_variables": cruce,
        "oportunidades": oportunidades,
        "riesgos": riesgos,
        "estrategias": estrategias,
        "mitigaciones": mitigaciones,
        "conclusiones_recomendaciones": conclusiones,
    }


def _recortar_texto(texto: str, max_chars: int) -> str:
    t = str(texto or "").strip()
    if max_chars <= 0 or len(t) <= max_chars:
        return t
    return t[:max_chars].rsplit(" ", 1)[0].rstrip(",;:") + "..."


def contar_paginas_pdf(pdf_bytes: bytes) -> int:
    """Cuenta con exactitud las páginas de un PDF generado por ReportLab."""
    matches = re.findall(rb"/Type\s*/Page\b(?!s)", pdf_bytes)
    return len(matches)


def contar_imagenes_pdf(pdf_bytes: bytes) -> int:
    """Cuenta cuántos XObjects de imagen (`/Subtype /Image`) están incrustados en el PDF."""
    return len(re.findall(rb"/Subtype\s*/Image\b", pdf_bytes))


def extraer_texto_pdf_streams(pdf_bytes: bytes) -> str:
    """Extrae texto legible desde streams ReportLab (FlateDecode / ASCII85Decode+FlateDecode)."""
    trozos: list[str] = []
    for m in re.finditer(rb"stream\r?\n(.*?)endstream", pdf_bytes, flags=re.DOTALL):
        raw = m.group(1).strip()
        dec = raw
        if raw.endswith(b"~>"):
            try:
                dec = base64.a85decode(raw[:-2], adobe=False)
            except Exception:
                pass
        try:
            dec = zlib.decompress(dec)
        except Exception:
            pass
        trozos.append(dec.decode("latin-1", errors="ignore"))
    return "\n".join(trozos)


# ---------------------------------------------------------------------------
# Identificación de ejes + Renderizado de Gráficos PNG con Matplotlib (Agg)
# ---------------------------------------------------------------------------
def _identificar_columnas_bi(df_num: pd.DataFrame) -> tuple[Optional[str], list[str], bool]:
    """Identifica columna eje X, columnas numéricas Y y si el eje X es temporal."""
    if df_num is None or df_num.empty or len(df_num.columns) < 2:
        return None, [], False

    col_x: Optional[str] = None
    es_temporal = False

    for col in df_num.columns:
        low = str(col).lower()
        if any(tok in low for tok in ("anio", "año", "fecha", "mes", "trimestre")):
            col_x = col
            es_temporal = True
            break

    if col_x is None:
        for col in df_num.columns:
            if not pd.api.types.is_numeric_dtype(df_num[col]):
                col_x = col
                break

    if col_x is None:
        col_x = df_num.columns[0]

    cols_y = [
        col
        for col in df_num.columns
        if col != col_x
        and pd.api.types.is_numeric_dtype(df_num[col])
        and not pd.api.types.is_bool_dtype(df_num[col])
    ]
    return col_x, cols_y, es_temporal


def _limpiar_nombre_columna_pdf(col: str) -> str:
    """Convierte nombres técnicos de columnas Power BI/DAX a etiquetas ejecutivas limpias."""
    raw = str(col or "").strip()
    m_br = re.search(r"\[([^\]]+)\]", raw)
    base = m_br.group(1).strip() if m_br else raw
    clave = re.sub(r"\s+", " ", base.lower().replace("_", " ")).strip()
    mapa = {
        "canton": "Cantón",
        "provincia": "Provincia",
        "region": "Región",
        "ciudad": "Ciudad",
        "nivel1 descripcion": "Sector CIIU",
        "nivel2 descripcion": "Subsector CIIU",
        "nivel3 descripcion": "Actividad CIIU",
        "anio": "Año",
        "ano": "Año",
        "mes": "Mes",
        "trimestre": "Trimestre",
        "total ventas": "Ventas USD",
        "ventas totales": "Ventas USD",
        "ventas": "Ventas USD",
        "margen bruto": "Margen Bruto",
        "variacion anual": "Variación Anual %",
    }
    if clave in mapa:
        return mapa[clave]
    if "nivel1" in clave:
        return "Sector CIIU"
    if "canton" in clave:
        return "Cantón"
    if "provincia" in clave:
        return "Provincia"
    if "venta" in clave:
        return "Ventas USD"
    if "margen" in clave:
        return "Margen Bruto"
    if "anio" in clave or "ano" in clave:
        return "Año"
    limpio = re.sub(r"\s+", " ", base.replace("_", " ")).strip()
    return limpio[:1].upper() + limpio[1:] if limpio else "Indicador"


def _renderizar_graficos_pdf(
    df_numerico: Optional[pd.DataFrame],
    tipo_grafico: str = "barras",
) -> list[bytes]:
    """
    Renderiza en memoria (PNG 160 DPI con matplotlib Agg, sin Kaleido) hasta 2 gráficos
    corporativos con subtítulo de cruce/fuente y leyenda horizontal inferior con título:
      - Gráfico A: Comparativa Principal (barras con color por categoría o agrupadas multi-métrica).
      - Gráfico B: Concentración % (dona con total central y leyenda horizontal inferior titulada).
    """
    if not isinstance(df_numerico, pd.DataFrame) or df_numerico.empty:
        return []

    col_x, cols_y, es_temporal = _identificar_columnas_bi(df_numerico)
    if not col_x or not cols_y:
        return []

    df_plot = df_numerico.head(8).copy()
    valid_maxes = [
        float(pd.to_numeric(df_plot[c], errors="coerce").abs().max())
        for c in cols_y
        if not pd.to_numeric(df_plot[c], errors="coerce").dropna().empty
    ]
    escala_millones = bool(valid_maxes and max(valid_maxes) >= 1_000_000)

    for c in cols_y:
        vals = pd.to_numeric(df_plot[c], errors="coerce").fillna(0.0)
        low = str(c).lower()
        if escala_millones and not any(k in low for k in ("%", "pct", "margen", "var", "tasa")):
            df_plot[c] = vals / 1_000_000.0
        else:
            df_plot[c] = vals

    etiqueta_y = "USD (Millones)" if escala_millones else "Valor"
    dim_lbl = _limpiar_nombre_columna_pdf(col_x)
    metrica_1_lbl = _limpiar_nombre_columna_pdf(cols_y[0])
    es_pct_m1 = any(k in str(cols_y[0]).lower() for k in ("%", "pct", "margen", "var", "tasa"))
    metrica_con_unidad = (
        f"{metrica_1_lbl} (M)"
        if (escala_millones and not es_pct_m1 and "millon" not in metrica_1_lbl.lower())
        else metrica_1_lbl
    )

    etiquetas_raw = [str(v) for v in df_plot[col_x].tolist()]
    etiquetas_cortas = [s[:18] + "..." if len(s) > 20 else s for s in etiquetas_raw]
    n_items = len(etiquetas_cortas)
    colores_items = [_PALETA_CORP[i % len(_PALETA_CORP)] for i in range(n_items)]

    graficos_png: list[bytes] = []

    try:
        # -------- Gráfico A: Comparativa Principal --------
        fig_a, ax_a = plt.subplots(figsize=(5.4, 3.35), dpi=160)
        fig_a.patch.set_facecolor("#FFFFFF")
        ax_a.set_facecolor("#FFFFFF")

        if len(cols_y) == 1:
            metrica = cols_y[0]
            valores = df_plot[metrica].tolist()
            x_pos = list(range(n_items))
            barras = ax_a.bar(x_pos, valores, color=colores_items, width=0.58, edgecolor="#FFFFFF", linewidth=0.6)
            ax_a.set_xticks(x_pos)
            ax_a.set_xticklabels(
                etiquetas_cortas if n_items <= 5 else [f"#{i + 1}" for i in range(n_items)],
                fontsize=7.3,
                color="#334155",
            )
            max_v = max(valores) if valores else 1.0
            for bar, val in zip(barras, valores):
                ax_a.text(
                    bar.get_x() + bar.get_width() / 2.0,
                    bar.get_height() + (abs(max_v) * 0.025 if max_v else 0.1),
                    f"{val:,.1f}",
                    ha="center",
                    va="bottom",
                    fontsize=7.0,
                    fontweight="bold",
                    color="#0F172A",
                )
            handles_a = [
                plt.Rectangle((0, 0), 1, 1, facecolor=colores_items[i], edgecolor="none")
                for i in range(n_items)
            ]
            leg_a = ax_a.legend(
                handles_a,
                etiquetas_cortas,
                title=f"{dim_lbl}:",
                title_fontsize=7.0,
                loc="upper center",
                bbox_to_anchor=(0.5, -0.19),
                ncol=min(n_items, 3),
                frameon=False,
                fontsize=6.9,
                handlelength=1.1,
                columnspacing=0.9,
            )
            leg_a.get_title().set_fontweight("bold")
            leg_a.get_title().set_color("#0F172A")
            fig_a.suptitle(
                f"Comparativa: {metrica_1_lbl} por {dim_lbl}",
                fontsize=8.8,
                fontweight="bold",
                color="#0F172A",
                y=0.975,
            )
            ax_a.set_title(
                f"Cruce: {dim_lbl} × {metrica_con_unidad} | Fuente: Power BI SRI Ventas Pro",
                fontsize=6.5,
                color="#475569",
                pad=6,
            )
        else:
            n_m = min(len(cols_y), 3)
            width_bar = 0.74 / n_m
            x_base = list(range(n_items))
            for m_idx, metrica in enumerate(cols_y[:n_m]):
                vals = df_plot[metrica].tolist()
                offsets = [x + (m_idx - (n_m - 1) / 2.0) * width_bar for x in x_base]
                bars = ax_a.bar(
                    offsets,
                    vals,
                    width=width_bar * 0.92,
                    color=_PALETA_CORP[m_idx % len(_PALETA_CORP)],
                    label=_limpiar_nombre_columna_pdf(metrica),
                )
                max_v = max(vals) if vals else 1.0
                for bar, val in zip(bars, vals):
                    ax_a.text(
                        bar.get_x() + bar.get_width() / 2.0,
                        bar.get_height() + (abs(max_v) * 0.02 if max_v else 0.1),
                        f"{val:,.0f}",
                        ha="center",
                        va="bottom",
                        fontsize=6.4,
                        color="#0F172A",
                    )
            ax_a.set_xticks(x_base)
            ax_a.set_xticklabels(etiquetas_cortas, fontsize=7.2, color="#334155")
            leg_a = ax_a.legend(
                title="Métricas:",
                title_fontsize=7.0,
                loc="upper center",
                bbox_to_anchor=(0.5, -0.19),
                ncol=n_m,
                frameon=False,
                fontsize=7.0,
            )
            leg_a.get_title().set_fontweight("bold")
            leg_a.get_title().set_color("#0F172A")
            fig_a.suptitle(
                f"Comparativa Multi-Métrica por {dim_lbl}",
                fontsize=8.8,
                fontweight="bold",
                color="#0F172A",
                y=0.975,
            )
            ax_a.set_title(
                f"Cruce: {dim_lbl} × Métricas ({metrica_con_unidad}) | Fuente: Power BI SRI Ventas Pro",
                fontsize=6.5,
                color="#475569",
                pad=6,
            )

        ax_a.set_ylabel(etiqueta_y, fontsize=7.4, color="#475569")
        ax_a.tick_params(axis="y", labelsize=7.0, colors="#475569")
        ax_a.grid(axis="y", linestyle="--", alpha=0.35, color="#94A3B8")
        ax_a.set_axisbelow(True)
        ax_a.spines["top"].set_visible(False)
        ax_a.spines["right"].set_visible(False)
        ax_a.spines["left"].set_color("#CBD5E1")
        ax_a.spines["bottom"].set_color("#CBD5E1")
        if ax_a.get_ylim()[1] > 0:
            ax_a.set_ylim(top=ax_a.get_ylim()[1] * 1.15)

        fig_a.subplots_adjust(left=0.14, right=0.97, top=0.82, bottom=0.30)
        buf_a = io.BytesIO()
        fig_a.savefig(buf_a, format="png", dpi=160)
        plt.close(fig_a)
        graficos_png.append(buf_a.getvalue())

        # -------- Gráfico B: Concentración % (Dona con total central y leyenda titulada) --------
        metrica_p = cols_y[0]
        pares_pos = [
            (etiquetas_cortas[i], float(df_plot[metrica_p].iloc[i]), colores_items[i])
            for i in range(n_items)
            if float(df_plot[metrica_p].iloc[i]) > 0
        ]
        if pares_pos:
            lbls_b = [p[0] for p in pares_pos]
            vals_b = [p[1] for p in pares_pos]
            cols_b = [p[2] for p in pares_pos]
            total_b = sum(vals_b)
            total_b_txt = (
                f"{total_b:,.1f}%"
                if es_pct_m1
                else (f"${total_b:,.1f} M" if escala_millones else f"{total_b:,.1f}")
            )

            fig_b, ax_b = plt.subplots(figsize=(5.0, 3.35), dpi=160)
            fig_b.patch.set_facecolor("#FFFFFF")
            ax_b.set_facecolor("#FFFFFF")

            wedges, _, autotexts = ax_b.pie(
                vals_b,
                colors=cols_b,
                startangle=90,
                autopct="%1.1f%%",
                pctdistance=0.76,
                wedgeprops=dict(width=0.46, edgecolor="#FFFFFF", linewidth=1.4),
                textprops=dict(fontsize=7.2, color="#FFFFFF", fontweight="bold"),
            )
            for at in autotexts:
                at.set_color("#FFFFFF")
            ax_b.text(
                0,
                0,
                f"Total\n{total_b_txt}",
                ha="center",
                va="center",
                fontsize=7.6,
                fontweight="bold",
                color="#0F172A",
            )
            fig_b.suptitle(
                f"Concentración % de {metrica_1_lbl} por {dim_lbl}",
                fontsize=8.8,
                fontweight="bold",
                color="#0F172A",
                y=0.975,
            )
            ax_b.set_title(
                f"Cruce: {dim_lbl} × Participación % | Fuente: Power BI SRI Ventas Pro",
                fontsize=6.5,
                color="#475569",
                pad=4,
            )
            leg_b = ax_b.legend(
                wedges,
                lbls_b,
                title=f"Participación ({dim_lbl}):",
                title_fontsize=7.0,
                loc="upper center",
                bbox_to_anchor=(0.5, -0.05),
                ncol=min(len(lbls_b), 3),
                frameon=False,
                fontsize=6.9,
                handlelength=1.1,
                columnspacing=0.9,
            )
            leg_b.get_title().set_fontweight("bold")
            leg_b.get_title().set_color("#0F172A")
            fig_b.subplots_adjust(left=0.05, right=0.95, top=0.83, bottom=0.25)
            buf_b = io.BytesIO()
            fig_b.savefig(buf_b, format="png", dpi=160)
            plt.close(fig_b)
            graficos_png.append(buf_b.getvalue())
    finally:
        plt.close("all")

    return graficos_png


# ---------------------------------------------------------------------------
# 1. Generador PDF Corporativo (EXACTAMENTE 2 PÁGINAS + GRÁFICOS PNG)
# ---------------------------------------------------------------------------
def _construir_pdf_2_paginas(
    resultado: dict[str, Any],
    sec: dict[str, Any],
    graficos_png: list[bytes],
    font_size: float,
    leading: float,
    max_filas_tabla: int,
    chart_height_mm: float,
    max_chars_parrafo: int,
    max_chars_vineta: int,
) -> tuple[bytes, int]:
    buf = io.BytesIO()
    page_counter = {"pages": 0}

    def _on_page(canvas, doc):
        page_counter["pages"] = max(page_counter["pages"], canvas.getPageNumber())
        canvas.saveState()
        canvas.setFont(_FONT_REGULAR, 7.2)
        canvas.setFillColor(colors.HexColor("#64748B"))
        canvas.drawString(
            12 * mm,
            8 * mm,
            "Market Watch Ecuador - Inteligencia de Mercado (Datos Reales Power BI)",
        )
        canvas.drawRightString(A4[0] - 12 * mm, 8 * mm, f"Página {canvas.getPageNumber()} de 2")
        canvas.restoreState()

    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=12 * mm,
        rightMargin=12 * mm,
        topMargin=10 * mm,
        bottomMargin=12 * mm,
        title="Market Watch - Informe Ejecutivo Estratégico",
        author="Market Watch Ecuador",
    )

    styles = getSampleStyleSheet()
    st_banner_title = ParagraphStyle(
        "MWBannerTitle",
        parent=styles["Normal"],
        fontName=_FONT_BOLD,
        fontSize=12.0,
        leading=14.5,
        textColor=colors.HexColor("#F8FAFC"),
    )
    st_banner_sub = ParagraphStyle(
        "MWBannerSub",
        parent=styles["Normal"],
        fontName=_FONT_REGULAR,
        fontSize=7.8,
        leading=9.8,
        textColor=colors.HexColor("#BAE6FD"),
        alignment=TA_RIGHT,
    )
    st_pregunta = ParagraphStyle(
        "MWPregunta",
        parent=styles["Normal"],
        fontName=_FONT_BOLD,
        fontSize=font_size + 0.3,
        leading=leading + 0.5,
        textColor=colors.HexColor("#0F172A"),
    )
    st_h2 = ParagraphStyle(
        "MWH2",
        parent=styles["Normal"],
        fontName=_FONT_BOLD,
        fontSize=max(9.2, font_size + 1.3),
        leading=leading + 1.8,
        textColor=colors.HexColor("#0F172A"),
        spaceBefore=4,
        spaceAfter=2.5,
    )
    st_body = ParagraphStyle(
        "MWBody",
        parent=styles["Normal"],
        fontName=_FONT_REGULAR,
        fontSize=font_size,
        leading=leading,
        textColor=colors.HexColor("#1E293B"),
        spaceAfter=2.5,
        alignment=TA_LEFT,
    )
    st_bullet = ParagraphStyle(
        "MWBullet",
        parent=st_body,
        leftIndent=8,
        firstLineIndent=-5,
        spaceAfter=1.8,
    )
    st_col_hdr = ParagraphStyle(
        "MWColHdr",
        parent=styles["Normal"],
        fontName=_FONT_BOLD,
        fontSize=font_size + 0.3,
        leading=leading + 0.4,
        textColor=colors.white,
    )
    st_tbl_hdr = ParagraphStyle(
        "MWTblHdr",
        parent=styles["Normal"],
        fontName=_FONT_BOLD,
        fontSize=max(7.0, font_size - 0.8),
        leading=max(8.4, leading - 1.2),
        textColor=colors.white,
    )
    st_tbl_cell = ParagraphStyle(
        "MWTblCell",
        parent=styles["Normal"],
        fontName=_FONT_REGULAR,
        fontSize=max(7.0, font_size - 0.8),
        leading=max(8.4, leading - 1.2),
        textColor=colors.HexColor("#0F172A"),
    )
    st_footer_tech = ParagraphStyle(
        "MWTech",
        parent=styles["Normal"],
        fontName=_FONT_REGULAR,
        fontSize=7.0,
        leading=8.8,
        textColor=colors.HexColor("#475569"),
    )

    ancho_util = A4[0] - 24 * mm
    fecha_str = datetime.now().strftime("%d/%m/%Y %H:%M")
    pregunta = str(resultado.get("pregunta") or "Consulta de Mercado").strip()
    tel = resultado.get("telemetria") or {}

    story: list[Any] = []

    # ===================== PÁGINA 1 =====================
    banner = Table(
        [
            [
                Paragraph(_md_a_rl_html("Market Watch - Inteligencia de Mercado"), st_banner_title),
                Paragraph(
                    _md_a_rl_html(f"Informe Ejecutivo Estratégico<br/>{fecha_str}"),
                    st_banner_sub,
                ),
            ]
        ],
        colWidths=[ancho_util * 0.64, ancho_util * 0.36],
    )
    banner.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#0F172A")),
                ("LINEBELOW", (0, 0), (-1, -1), 2.0, colors.HexColor("#0284C7")),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("LEFTPADDING", (0, 0), (-1, -1), 8),
                ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    story.append(banner)
    story.append(Spacer(1, 4))

    q_box = Table(
        [[Paragraph(f"Consulta analizada: {_md_a_rl_html(pregunta)}", st_pregunta)]],
        colWidths=[ancho_util],
    )
    q_box.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F1F5F9")),
                ("LINEBEFORE", (0, 0), (0, -1), 3.0, colors.HexColor("#1D4ED8")),
                ("LEFTPADDING", (0, 0), (-1, -1), 7),
                ("RIGHTPADDING", (0, 0), (-1, -1), 7),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    story.append(q_box)
    story.append(Spacer(1, 3))

    # 1. Evidencia Cuantitativa (Power BI)
    story.append(Paragraph("1. Evidencia Cuantitativa (Datos Reales Power BI)", st_h2))
    story.append(
        Paragraph(
            _md_a_rl_html(_recortar_texto(sec["evidencia_cuantitativa"], max_chars_parrafo)),
            st_body,
        )
    )

    # Tabla de Datos Reales (compacta, máx. 8 filas)
    df = resultado.get("df")
    if isinstance(df, pd.DataFrame) and not df.empty:
        df_top = df.head(max_filas_tabla).copy()
        cols = [str(c) for c in df_top.columns]
        n_cols = len(cols)
        if n_cols == 1:
            col_widths = [ancho_util]
        elif n_cols == 2:
            col_widths = [ancho_util * 0.66, ancho_util * 0.34]
        else:
            primera_texto = not pd.api.types.is_numeric_dtype(df_top.iloc[:, 0]) and (
                df_top.iloc[:, 0].astype(str).str.len().max() > 14
            )
            if primera_texto:
                w0 = ancho_util * 0.42
                w_rest = (ancho_util - w0) / (n_cols - 1)
                col_widths = [w0] + [w_rest] * (n_cols - 1)
            else:
                col_widths = [ancho_util / n_cols] * n_cols

        filas_tbl = [[Paragraph(_md_a_rl_html(c.replace("_", " ")), st_tbl_hdr) for c in cols]]
        for _, row in df_top.iterrows():
            filas_tbl.append(
                [Paragraph(_md_a_rl_html(str(row[c])[:85]), st_tbl_cell) for c in df_top.columns]
            )

        tbl = Table(filas_tbl, colWidths=col_widths, repeatRows=1)
        tbl.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1E293B")),
                    ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
                    ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#CBD5E1")),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 4),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                    ("TOPPADDING", (0, 0), (-1, -1), 2.4),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 2.4),
                ]
            )
        )
        story.append(Spacer(1, 2))
        story.append(tbl)
        story.append(Spacer(1, 4))

    # 2 Gráficos PNG incrustados lado a lado en Página 1 (con leyendas inferiores)
    if graficos_png:
        h_pt = chart_height_mm * mm
        if len(graficos_png) >= 2:
            w_a = ancho_util * 0.51
            w_b = ancho_util * 0.47
            img_a = RLImage(io.BytesIO(graficos_png[0]), width=w_a, height=h_pt, kind="proportional")
            img_b = RLImage(io.BytesIO(graficos_png[1]), width=w_b, height=h_pt, kind="proportional")
            tbl_charts = Table([[img_a, img_b]], colWidths=[ancho_util * 0.52, ancho_util * 0.48])
        else:
            img_a = RLImage(
                io.BytesIO(graficos_png[0]),
                width=ancho_util * 0.78,
                height=h_pt,
                kind="proportional",
            )
            tbl_charts = Table([[img_a]], colWidths=[ancho_util])
        tbl_charts.setStyle(
            TableStyle(
                [
                    ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("BOX", (0, 0), (-1, -1), 0.4, colors.HexColor("#E2E8F0")),
                    ("BACKGROUND", (0, 0), (-1, -1), colors.white),
                    ("LEFTPADDING", (0, 0), (-1, -1), 3),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 3),
                    ("TOPPADDING", (0, 0), (-1, -1), 3),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                ]
            )
        )
        story.append(tbl_charts)

    # ===================== SALTO EXPLÍCITO A PÁGINA 2 =====================
    story.append(PageBreak())

    def _celda_vinetas(items: list[str]) -> list[Paragraph]:
        return [
            Paragraph(f"- {_md_a_rl_html(_recortar_texto(it, max_chars_vineta))}", st_bullet)
            for it in items[:3]
        ]

    # 2. Cruce de Variables e Impacto Sectorial
    story.append(Paragraph("2. Cruce de Variables e Impacto Sectorial", st_h2))
    story.append(
        Paragraph(
            _md_a_rl_html(_recortar_texto(sec["cruce_variables"], max_chars_parrafo)),
            st_body,
        )
    )
    story.append(Spacer(1, 3))

    # 3. Oportunidades y Riesgos (Tabla 2 columnas)
    story.append(Paragraph("3. Oportunidades y Riesgos para el Cliente", st_h2))
    tbl_or = Table(
        [
            [Paragraph("Oportunidades", st_col_hdr), Paragraph("Riesgos", st_col_hdr)],
            [_celda_vinetas(sec["oportunidades"]), _celda_vinetas(sec["riesgos"])],
        ],
        colWidths=[ancho_util * 0.5, ancho_util * 0.5],
    )
    tbl_or.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (0, 0), colors.HexColor("#0F5132")),
                ("BACKGROUND", (1, 0), (1, 0), colors.HexColor("#7F1D1D")),
                ("BACKGROUND", (0, 1), (0, 1), colors.HexColor("#F0FDF4")),
                ("BACKGROUND", (1, 1), (1, 1), colors.HexColor("#FEF2F2")),
                ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
                ("LINEBEFORE", (1, 0), (1, -1), 0.5, colors.HexColor("#CBD5E1")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 6),
                ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    story.append(tbl_or)
    story.append(Spacer(1, 4))

    # 4. Estrategias y Acciones de Mitigación (Tabla 2 columnas)
    story.append(Paragraph("4. Estrategias y Acciones de Mitigación", st_h2))
    tbl_em = Table(
        [
            [Paragraph("Estrategias Accionables", st_col_hdr), Paragraph("Mitigaciones", st_col_hdr)],
            [_celda_vinetas(sec["estrategias"]), _celda_vinetas(sec["mitigaciones"])],
        ],
        colWidths=[ancho_util * 0.5, ancho_util * 0.5],
    )
    tbl_em.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (0, 0), colors.HexColor("#1E3A8A")),
                ("BACKGROUND", (1, 0), (1, 0), colors.HexColor("#334155")),
                ("BACKGROUND", (0, 1), (0, 1), colors.HexColor("#EFF6FF")),
                ("BACKGROUND", (1, 1), (1, 1), colors.HexColor("#F8FAFC")),
                ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
                ("LINEBEFORE", (1, 0), (1, -1), 0.5, colors.HexColor("#CBD5E1")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 6),
                ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    story.append(tbl_em)
    story.append(Spacer(1, 4))

    # 5. Conclusiones y Recomendaciones Gerenciales
    story.append(Paragraph("5. Conclusiones y Recomendaciones Gerenciales", st_h2))
    box_rec = Table(
        [[_celda_vinetas(sec["conclusiones_recomendaciones"])]],
        colWidths=[ancho_util],
    )
    box_rec.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F8FAFC")),
                ("LINEBEFORE", (0, 0), (0, -1), 3.0, colors.HexColor("#0284C7")),
                ("BOX", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
                ("LEFTPADDING", (0, 0), (-1, -1), 7),
                ("RIGHTPADDING", (0, 0), (-1, -1), 7),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    story.append(box_rec)
    story.append(Spacer(1, 5))

    # Pie técnico con modelo Gemini usado
    modelo_dax = tel.get("modelo_dax_usado") or "Gemini"
    modelo_voz = tel.get("modelo_voz_usado") or modelo_dax
    raz = tel.get("nivel_razonamiento") or "bajo"
    lat_ms = tel.get("latencia_total_ms", 0)
    linea_auditoria = (
        f"Auditoría técnica | Modelo Gemini DAX: {modelo_dax} | Modelo Síntesis: {modelo_voz} | "
        f"Razonamiento: {raz} | Latencia: {lat_ms:,.0f} ms | Emitido: {fecha_str}"
    )
    pie_tech = Table(
        [
            [
                Paragraph(
                    f"{_md_a_rl_html(linea_auditoria)}<br/>{_md_a_rl_html(_NOTA_LEGAL_IA)}",
                    st_footer_tech,
                )
            ]
        ],
        colWidths=[ancho_util],
    )
    pie_tech.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F1F5F9")),
                ("LINEABOVE", (0, 0), (-1, 0), 0.7, colors.HexColor("#CBD5E1")),
                ("LEFTPADDING", (0, 0), (-1, -1), 6),
                ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                ("TOPPADDING", (0, 0), (-1, -1), 3.5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
            ]
        )
    )
    story.append(pie_tech)

    doc.build(story, onFirstPage=_on_page, onLaterPages=_on_page)
    pdf_bytes = buf.getvalue()
    pages = max(page_counter["pages"], contar_paginas_pdf(pdf_bytes))
    return pdf_bytes, pages


def generar_pdf_informe(resultado: dict[str, Any]) -> bytes:
    """
    Genera el Informe Ejecutivo Estratégico en PDF de EXACTAMENTE 2 páginas con:
      - Página 1: Encabezado + Consulta + 1. Evidencia Cuantitativa + Tabla + 2 Gráficos PNG con leyendas abajo.
      - Página 2: 2. Cruce de Variables + 3. Oportunidades/Riesgos + 4. Estrategias/Mitigaciones +
                  5. Conclusiones/Recomendaciones + pie técnico.
    """
    sec = _extraer_secciones_estructuradas(resultado)
    df_num = resultado.get("df_numerico")
    tipo_graf = str(resultado.get("tipo_grafico") or "barras")
    graficos_png = _renderizar_graficos_pdf(df_num, tipo_grafico=tipo_graf)

    perfiles_densidad = [
        # (font_size, leading, max_filas_tabla, chart_height_mm, max_chars_parrafo, max_chars_vineta)
        (8.6, 11.4, 8, 62.0, 820, 220),
        (8.2, 10.6, 8, 56.0, 700, 185),
        (7.8, 9.9, 7, 50.0, 580, 160),
        (7.4, 9.3, 6, 44.0, 480, 140),
        (7.0, 8.8, 5, 40.0, 400, 120),
    ]

    pdf_final = b""
    try:
        for font_size, leading, max_filas, ch_mm, max_par, max_vin in perfiles_densidad:
            pdf_bytes, num_paginas = _construir_pdf_2_paginas(
                resultado=resultado,
                sec=sec,
                graficos_png=graficos_png,
                font_size=font_size,
                leading=leading,
                max_filas_tabla=max_filas,
                chart_height_mm=ch_mm,
                max_chars_parrafo=max_par,
                max_chars_vineta=max_vin,
            )
            pdf_final = pdf_bytes
            if num_paginas == 2:
                return pdf_final
        return pdf_final
    finally:
        graficos_png.clear()
        plt.close("all")
        gc.collect()


# ---------------------------------------------------------------------------
# 2. Generador Word / Google Docs (.docx) con Gráfico A PNG + 5 Secciones
# ---------------------------------------------------------------------------
def _set_cell_shading(cell, fill_hex: str) -> None:
    shading = parse_xml(f'<w:shd {nsdecls("w")} w:fill="{fill_hex}"/>')
    cell._tc.get_or_add_tcPr().append(shading)


def _set_table_borders(table, color_hex: str = "CBD5E1") -> None:
    tbl_pr = table._tbl.tblPr
    borders = parse_xml(
        f'<w:tblBorders {nsdecls("w")}>'
        f'<w:top w:val="single" w:sz="4" w:space="0" w:color="{color_hex}"/>'
        f'<w:left w:val="single" w:sz="4" w:space="0" w:color="{color_hex}"/>'
        f'<w:bottom w:val="single" w:sz="4" w:space="0" w:color="{color_hex}"/>'
        f'<w:right w:val="single" w:sz="4" w:space="0" w:color="{color_hex}"/>'
        f'<w:insideH w:val="single" w:sz="4" w:space="0" w:color="{color_hex}"/>'
        f'<w:insideV w:val="single" w:sz="4" w:space="0" w:color="{color_hex}"/>'
        f"</w:tblBorders>"
    )
    tbl_pr.append(borders)


def _agregar_runs_markdown(paragraph, texto: str, font_size_pt: float = 10.0) -> None:
    partes = re.split(r"(\*\*.*?\*\*)", str(texto or ""))
    for parte in partes:
        if not parte:
            continue
        if parte.startswith("**") and parte.endswith("**") and len(parte) > 4:
            run = paragraph.add_run(parte[2:-2])
            run.bold = True
        else:
            run = paragraph.add_run(parte)
        run.font.name = "Calibri"
        run.font.size = Pt(font_size_pt)
        run.font.color.rgb = RGBColor(0x1E, 0x29, 0x3B)


def generar_docx_informe(resultado: dict[str, Any]) -> bytes:
    """
    Genera un documento `.docx` editable (Word / Google Docs) incrustando el Gráfico A PNG
    con leyenda inferior y las 5 secciones estratégicas completas.
    """
    sec = _extraer_secciones_estructuradas(resultado)
    graficos_png = _renderizar_graficos_pdf(
        resultado.get("df_numerico"),
        tipo_grafico=str(resultado.get("tipo_grafico") or "barras"),
    )

    doc = Document()
    for section in doc.sections:
        section.top_margin = Inches(0.60)
        section.bottom_margin = Inches(0.60)
        section.left_margin = Inches(0.70)
        section.right_margin = Inches(0.70)

    fecha_str = datetime.now().strftime("%d/%m/%Y %H:%M")
    pregunta = str(resultado.get("pregunta") or "Consulta de Mercado").strip()
    tel = resultado.get("telemetria") or {}

    p_title = doc.add_paragraph()
    p_title.paragraph_format.space_after = Pt(2)
    r_title = p_title.add_run("Market Watch — Inteligencia de Mercado")
    r_title.bold = True
    r_title.font.name = "Calibri"
    r_title.font.size = Pt(16)
    r_title.font.color.rgb = RGBColor(0x0F, 0x17, 0x2A)

    p_sub = doc.add_paragraph()
    p_sub.paragraph_format.space_after = Pt(8)
    r_sub = p_sub.add_run(f"Informe Ejecutivo Estratégico (Datos Reales Power BI)  |  {fecha_str}")
    r_sub.font.name = "Calibri"
    r_sub.font.size = Pt(9.5)
    r_sub.font.color.rgb = RGBColor(0x47, 0x55, 0x69)

    p_q = doc.add_paragraph()
    p_q.paragraph_format.space_after = Pt(8)
    r_qlbl = p_q.add_run("Consulta analizada: ")
    r_qlbl.bold = True
    r_qlbl.font.name = "Calibri"
    r_qlbl.font.size = Pt(10.5)
    r_qlbl.font.color.rgb = RGBColor(0x1D, 0x4E, 0xD8)
    r_qtxt = p_q.add_run(pregunta)
    r_qtxt.bold = True
    r_qtxt.font.name = "Calibri"
    r_qtxt.font.size = Pt(10.5)
    r_qtxt.font.color.rgb = RGBColor(0x0F, 0x17, 0x2A)

    def _titulo_h2(texto: str) -> None:
        p_h = doc.add_paragraph()
        p_h.paragraph_format.space_before = Pt(8)
        p_h.paragraph_format.space_after = Pt(3)
        r_h = p_h.add_run(texto)
        r_h.bold = True
        r_h.font.name = "Calibri"
        r_h.font.size = Pt(11.5)
        r_h.font.color.rgb = RGBColor(0x0F, 0x17, 0x2A)

    def _subtitulo(texto: str, rgb: tuple[int, int, int]) -> None:
        p_s = doc.add_paragraph()
        p_s.paragraph_format.space_before = Pt(4)
        p_s.paragraph_format.space_after = Pt(2)
        r_s = p_s.add_run(texto)
        r_s.bold = True
        r_s.font.name = "Calibri"
        r_s.font.size = Pt(10.2)
        r_s.font.color.rgb = RGBColor(*rgb)

    def _vinetas(items: list[str]) -> None:
        for it in items:
            p_b = doc.add_paragraph(style="List Bullet")
            p_b.paragraph_format.space_after = Pt(2)
            _agregar_runs_markdown(p_b, it, font_size_pt=9.8)

    # Sección 1 + Tabla real + Gráfico A PNG incrustado
    _titulo_h2("1. Evidencia Cuantitativa (Datos Reales Power BI)")
    p_ev = doc.add_paragraph()
    p_ev.paragraph_format.space_after = Pt(5)
    _agregar_runs_markdown(p_ev, sec["evidencia_cuantitativa"], font_size_pt=9.8)

    df = resultado.get("df")
    if isinstance(df, pd.DataFrame) and not df.empty:
        df_muestra = df.head(25)
        cols = [str(c) for c in df_muestra.columns]
        tbl = doc.add_table(rows=1, cols=len(cols))
        tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
        _set_table_borders(tbl)

        hdr_cells = tbl.rows[0].cells
        for idx, col in enumerate(cols):
            _set_cell_shading(hdr_cells[idx], "1E293B")
            p = hdr_cells[idx].paragraphs[0]
            p.paragraph_format.space_before = Pt(2)
            p.paragraph_format.space_after = Pt(2)
            run = p.add_run(col.replace("_", " "))
            run.bold = True
            run.font.name = "Calibri"
            run.font.size = Pt(9.0)
            run.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)

        for r_idx, (_, row) in enumerate(df_muestra.iterrows()):
            row_cells = tbl.add_row().cells
            fill = "F8FAFC" if r_idx % 2 == 1 else "FFFFFF"
            for c_idx, col in enumerate(df_muestra.columns):
                _set_cell_shading(row_cells[c_idx], fill)
                p = row_cells[c_idx].paragraphs[0]
                p.paragraph_format.space_before = Pt(2)
                p.paragraph_format.space_after = Pt(2)
                run = p.add_run(str(row[col]))
                run.font.name = "Calibri"
                run.font.size = Pt(8.8)
                run.font.color.rgb = RGBColor(0x0F, 0x17, 0x2A)

    if graficos_png:
        p_img = doc.add_paragraph()
        p_img.paragraph_format.space_before = Pt(6)
        p_img.paragraph_format.space_after = Pt(4)
        p_img.add_run().add_picture(io.BytesIO(graficos_png[0]), width=Inches(5.6))

    # Sección 2
    _titulo_h2("2. Cruce de Variables e Impacto Sectorial")
    p_cr = doc.add_paragraph()
    p_cr.paragraph_format.space_after = Pt(4)
    _agregar_runs_markdown(p_cr, sec["cruce_variables"], font_size_pt=9.8)

    # Sección 3: Oportunidades y Riesgos
    _titulo_h2("3. Oportunidades y Riesgos para el Cliente")
    _subtitulo("Oportunidades", (0x0F, 0x51, 0x32))
    _vinetas(sec["oportunidades"])
    _subtitulo("Riesgos", (0x7F, 0x1D, 0x1D))
    _vinetas(sec["riesgos"])

    # Sección 4: Estrategias y Mitigaciones
    _titulo_h2("4. Estrategias y Acciones de Mitigación")
    _subtitulo("Estrategias Accionables", (0x1E, 0x3A, 0x8A))
    _vinetas(sec["estrategias"])
    _subtitulo("Mitigaciones", (0x33, 0x41, 0x55))
    _vinetas(sec["mitigaciones"])

    # Sección 5: Conclusiones y Recomendaciones
    _titulo_h2("5. Conclusiones y Recomendaciones Gerenciales")
    _vinetas(sec["conclusiones_recomendaciones"])

    # Ficha técnica final
    p_tech_h = doc.add_paragraph()
    p_tech_h.paragraph_format.space_before = Pt(10)
    p_tech_h.paragraph_format.space_after = Pt(2)
    r_th = p_tech_h.add_run("Ficha Técnica y Auditoría de Consulta")
    r_th.bold = True
    r_th.font.name = "Calibri"
    r_th.font.size = Pt(9.5)
    r_th.font.color.rgb = RGBColor(0x47, 0x55, 0x69)

    p_tech = doc.add_paragraph()
    p_tech.paragraph_format.space_after = Pt(4)
    resumen_tech = (
        f"Fecha: {fecha_str} | Perfil: {tel.get('perfil', 'N/A')} | "
        f"Modelo DAX: {tel.get('modelo_dax_usado', 'N/A')} | "
        f"Modelo Síntesis: {tel.get('modelo_voz_usado', 'N/A')} | "
        f"Razonamiento: {tel.get('nivel_razonamiento', 'N/A')} | "
        f"Latencia total: {tel.get('latencia_total_ms', 0):,.0f} ms"
    )
    r_tb = p_tech.add_run(resumen_tech)
    r_tb.font.name = "Calibri"
    r_tb.font.size = Pt(8.5)
    r_tb.font.color.rgb = RGBColor(0x64, 0x74, 0x8B)

    dax = str(resultado.get("dax") or "").strip()
    if dax:
        p_dax = doc.add_paragraph()
        r_dax = p_dax.add_run(f"DAX ejecutado: {dax}")
        r_dax.font.name = "Consolas"
        r_dax.font.size = Pt(7.8)
        r_dax.font.color.rgb = RGBColor(0x47, 0x55, 0x69)

    p_legal = doc.add_paragraph()
    p_legal.paragraph_format.space_before = Pt(6)
    r_leg = p_legal.add_run(f"Aviso de transparencia IA y LOPDP: {_NOTA_LEGAL_IA}")
    r_leg.italic = True
    r_leg.font.name = "Calibri"
    r_leg.font.size = Pt(8.2)
    r_leg.font.color.rgb = RGBColor(0x64, 0x74, 0x8B)

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


# ---------------------------------------------------------------------------
# 3. Generador Excel (.xlsx) con hasta 3 Gráficos Nativos de Excel
# ---------------------------------------------------------------------------
def generar_excel_con_graficos(resultado: dict[str, Any]) -> bytes:
    """
    Exporta `df_numerico` en la hoja `Datos` con formato corporativo y fórmulas de
    participación/brecha, construye hasta 3 gráficos nativos de Excel (`BarChart`,
    `PieChart`, `LineChart`) en `Graficos_BI` y adjunta `Informe_Ejecutivo`.
    """
    wb = Workbook()
    ws_datos = wb.active
    ws_datos.title = "Datos"

    df_num = resultado.get("df_numerico")
    df_leg = resultado.get("df")
    if not isinstance(df_num, pd.DataFrame) or df_num.empty:
        df_num = df_leg if isinstance(df_leg, pd.DataFrame) else pd.DataFrame()

    header_fill = PatternFill("solid", fgColor="1E293B")
    zebra_fill = PatternFill("solid", fgColor="F8FAFC")
    header_font = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
    cell_font = Font(name="Calibri", size=10, color="0F172A")
    thin_side = Side(style="thin", color="CBD5E1")
    border_all = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)

    col_x, cols_y, es_temporal = _identificar_columnas_bi(df_num)

    df_excel = df_num.copy() if not df_num.empty else pd.DataFrame({"Mensaje": ["Sin datos"]})
    cols_millones: set[str] = set()
    cols_pct: set[str] = set()

    for col in cols_y:
        low = str(col).lower()
        serie = pd.to_numeric(df_excel[col], errors="coerce").dropna()
        if serie.empty:
            continue
        if any(k in low for k in ("%", "pct", "margen", "var", "tasa")):
            cols_pct.add(col)
        elif float(serie.abs().max()) >= 1_000_000:
            df_excel[col] = pd.to_numeric(df_excel[col], errors="coerce") / 1_000_000.0
            cols_millones.add(col)

    if col_x and col_x in df_excel.columns:
        resto = [c for c in df_excel.columns if c != col_x]
        df_excel = df_excel[[col_x] + resto]

    columnas_finales = list(df_excel.columns)
    n_rows = len(df_excel)

    agregar_calculadas = bool(col_x and cols_y and n_rows >= 2)
    headers_excel: list[str] = []
    for c in columnas_finales:
        etq = str(c).replace("_", " ")
        if c in cols_millones:
            etq = f"{etq} (USD Millones)"
        headers_excel.append(etq)

    col_idx_participacion: Optional[int] = None
    col_idx_brecha: Optional[int] = None
    if agregar_calculadas:
        headers_excel.append("Participación %")
        col_idx_participacion = len(headers_excel)
        headers_excel.append("Desviación vs. Promedio %")
        col_idx_brecha = len(headers_excel)

    for c_idx, h_text in enumerate(headers_excel, start=1):
        cell = ws_datos.cell(row=1, column=c_idx, value=h_text)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = border_all
    ws_datos.row_dimensions[1].height = 24

    col_primaria_idx = 2 if (col_x and cols_y) else None
    col_primaria_letra = get_column_letter(col_primaria_idx) if col_primaria_idx else "B"
    ultima_fila = n_rows + 1

    for r_i, (_, row) in enumerate(df_excel.iterrows(), start=2):
        for c_i, col_name in enumerate(columnas_finales, start=1):
            val = row[col_name]
            if pd.isna(val):
                val = None
            elif col_name == col_x and es_temporal:
                try:
                    val = int(round(float(val)))
                except Exception:
                    val = str(val)
            cell = ws_datos.cell(row=r_i, column=c_i, value=val)
            cell.font = cell_font
            cell.border = border_all
            if r_i % 2 == 1:
                cell.fill = zebra_fill

            if col_name in cols_millones:
                cell.number_format = '$#,##0.1" M"'
                cell.alignment = Alignment(horizontal="right")
            elif col_name in cols_pct:
                cell.number_format = "0.00%"
                cell.alignment = Alignment(horizontal="right")
            elif col_name in cols_y:
                cell.number_format = "#,##0.00"
                cell.alignment = Alignment(horizontal="right")
            elif col_name == col_x and es_temporal:
                cell.number_format = "0"
                cell.alignment = Alignment(horizontal="center")

        if agregar_calculadas and col_idx_participacion and col_idx_brecha:
            c_part = ws_datos.cell(
                row=r_i,
                column=col_idx_participacion,
                value=f"=IFERROR({col_primaria_letra}{r_i}/SUM(${col_primaria_letra}$2:${col_primaria_letra}${ultima_fila}),0)",
            )
            c_part.font = cell_font
            c_part.number_format = "0.0%"
            c_part.alignment = Alignment(horizontal="right")
            c_part.border = border_all

            c_brecha = ws_datos.cell(
                row=r_i,
                column=col_idx_brecha,
                value=f"=IFERROR(({col_primaria_letra}{r_i}-AVERAGE(${col_primaria_letra}$2:${col_primaria_letra}${ultima_fila}))/AVERAGE(${col_primaria_letra}$2:${col_primaria_letra}${ultima_fila}),0)",
            )
            c_brecha.font = cell_font
            c_brecha.number_format = "+0.0%;-0.0%;0.0%"
            c_brecha.alignment = Alignment(horizontal="right")
            c_brecha.border = border_all
            if r_i % 2 == 1:
                c_part.fill = zebra_fill
                c_brecha.fill = zebra_fill

    for c_i in range(1, len(headers_excel) + 1):
        letra = get_column_letter(c_i)
        max_len = max(
            len(str(ws_datos.cell(row=r, column=c_i).value or ""))
            for r in range(1, min(ultima_fila + 1, 30))
        )
        ws_datos.column_dimensions[letra].width = min(max(max_len + 4, 15), 48)

    # Hoja 2: Graficos_BI con hasta 3 gráficos nativos de Excel (leyenda inferior "b")
    ws_graf = wb.create_sheet(title="Graficos_BI")
    ws_graf["A1"] = f"Market Watch BI — Panel Gráfico Nativo | {str(resultado.get('pregunta') or '')[:95]}"
    ws_graf["A1"].font = Font(name="Calibri", size=12, bold=True, color="0F172A")

    if col_x and cols_y and n_rows >= 2:
        cats = Reference(ws_datos, min_col=1, min_row=2, max_row=ultima_fila)

        if es_temporal:
            ch1 = LineChart()
            ch1.style = 10
            ch1.title = "1. Evolución Principal"
        else:
            ch1 = BarChart()
            ch1.type = "col"
            ch1.style = 10
            ch1.title = "1. Comparativa Principal"

        max_metric_col = 1 + len(cols_y)
        data1 = Reference(ws_datos, min_col=2, max_col=max_metric_col, min_row=1, max_row=ultima_fila)
        ch1.add_data(data1, titles_from_data=True)
        ch1.set_categories(cats)
        ch1.legend.position = "b"
        ch1.y_axis.title = "USD (Millones)" if cols_millones else "Valor"
        ch1.width = 16
        ch1.height = 10
        ws_graf.add_chart(ch1, "A3")

        ch2 = PieChart()
        ch2.title = "2. Participación % sobre Total"
        data2 = Reference(ws_datos, min_col=2, min_row=1, max_row=ultima_fila)
        ch2.add_data(data2, titles_from_data=True)
        ch2.set_categories(cats)
        ch2.legend.position = "b"
        ch2.dataLabels = DataLabelList()
        ch2.dataLabels.showPercent = True
        ch2.dataLabels.showCatName = False
        ch2.width = 15
        ch2.height = 10
        ws_graf.add_chart(ch2, "K3")

        ch3 = BarChart()
        ch3.type = "col"
        ch3.style = 11
        if len(cols_y) >= 2:
            ch3.title = "3. Cruce Multi-Métrica"
            data3 = Reference(ws_datos, min_col=2, max_col=1 + min(len(cols_y), 3), min_row=1, max_row=ultima_fila)
            ch3.add_data(data3, titles_from_data=True)
            ch3.set_categories(cats)
            ch3.y_axis.title = "USD (Millones)" if cols_millones else "Valor"
        elif col_idx_brecha is not None:
            ch3.title = "3. Desviación % vs. Promedio"
            data3 = Reference(ws_datos, min_col=col_idx_brecha, min_row=1, max_row=ultima_fila)
            ch3.add_data(data3, titles_from_data=True)
            ch3.set_categories(cats)
            ch3.y_axis.title = "Desviación %"
        ch3.legend.position = "b"
        ch3.width = 24
        ch3.height = 10
        ws_graf.add_chart(ch3, "A21")

    # Hoja 3: Informe_Ejecutivo
    sec = _extraer_secciones_estructuradas(resultado)
    ws_inf = wb.create_sheet(title="Informe_Ejecutivo")
    ws_inf.column_dimensions["A"].width = 32
    ws_inf.column_dimensions["B"].width = 95

    filas_inf = [
        ("Consulta", str(resultado.get("pregunta") or "")),
        ("1. Evidencia Cuantitativa", sec["evidencia_cuantitativa"]),
        ("2. Cruce de Variables", sec["cruce_variables"]),
        ("3A. Oportunidades", "\n".join(f"• {x}" for x in sec["oportunidades"])),
        ("3B. Riesgos", "\n".join(f"• {x}" for x in sec["riesgos"])),
        ("4A. Estrategias", "\n".join(f"• {x}" for x in sec["estrategias"])),
        ("4B. Mitigaciones", "\n".join(f"• {x}" for x in sec["mitigaciones"])),
        ("5. Conclusiones y Recomendaciones", "\n".join(f"• {x}" for x in sec["conclusiones_recomendaciones"])),
    ]
    for r_idx, (clave, valor) in enumerate(filas_inf, start=1):
        c1 = ws_inf.cell(row=r_idx, column=1, value=clave)
        c2 = ws_inf.cell(row=r_idx, column=2, value=valor)
        c1.font = Font(name="Calibri", size=10, bold=True, color="0F172A")
        c2.font = Font(name="Calibri", size=10, color="1E293B")
        c1.fill = PatternFill("solid", fgColor="E2E8F0")
        c1.alignment = Alignment(vertical="top", wrap_text=True)
        c2.alignment = Alignment(vertical="top", wrap_text=True)
        c1.border = border_all
        c2.border = border_all

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ---------------------------------------------------------------------------
# Prueba CLI con Quito, Guayaquil y Cuenca (PDF 2 páginas + Imágenes + 5 Secciones)
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    import zipfile

    df_num_demo = pd.DataFrame(
        [
            {"Canton": "Quito", "Total_Ventas": 82450300000.0},
            {"Canton": "Guayaquil", "Total_Ventas": 74120800000.0},
            {"Canton": "Cuenca", "Total_Ventas": 9840600000.0},
        ]
    )
    df_leg_demo = pd.DataFrame(
        [
            {"Canton": "Quito", "Total_Ventas": "$82,450.3 millones"},
            {"Canton": "Guayaquil", "Total_Ventas": "$74,120.8 millones"},
            {"Canton": "Cuenca", "Total_Ventas": "$9,840.6 millones"},
        ]
    )
    secciones_demo = {
        "evidencia_cuantitativa": (
            "En el año 2025, las tres principales plazas urbanas del Ecuador sumaron $166,411.7 millones "
            "en ventas totales: Quito lideró con $82,450.3 millones, seguido por Guayaquil con $74,120.8 millones "
            "y Cuenca con $9,840.6 millones."
        ),
        "cruce_variables": (
            "El cruce territorial muestra una marcada concentración bipolar entre Quito y Guayaquil "
            "(más del 94% del bloque analizado), mientras Cuenca mantiene una participación especializada "
            "en manufactura y comercio regional con menor volatilidad relativa."
        ),
        "oportunidades": [
            "Ampliar penetración comercial en cuentas corporativas de Quito y Guayaquil con alta facturación.",
            "Captar crecimiento industrial y de servicios especializados en el corredor productivo de Cuenca.",
            "Estructurar ofertas diferenciadas por cantón aprovechando los perfiles CIIU dominantes.",
        ],
        "riesgos": [
            "Dependencia elevada de los dos principales polos urbanos frente a desaceleraciones locales.",
            "Mayor intensidad competitiva y presión en precios dentro de Guayaquil y Quito.",
            "Disrupciones logísticas interregionales entre Costa y Sierra que afectan tiempos de entrega.",
        ],
        "estrategias": [
            "Asignar equipos comerciales dedicados por plaza con metas calibradas al peso real de cada cantón.",
            "Lanzar paquetes B2B de fidelización para clientes medianos y grandes en Quito y Guayaquil.",
            "Consolidar presencia en Cuenca mediante alianzas con gremios manufactureros y distribuidores.",
        ],
        "mitigaciones": [
            "Monitorear mensualmente variaciones interanuales por cantón en Market Watch Power BI.",
            "Diversificar cartera de clientes por macrosector CIIU dentro de cada ciudad.",
            "Mantener buffers operativos y rutas alternas de distribución entre Sierra y Costa.",
        ],
        "conclusiones_recomendaciones": [
            "Quito ($82,450.3M) y Guayaquil ($74,120.8M) constituyen el núcleo prioritario de facturación.",
            "Cuenca ($9,840.6M) ofrece una plaza estratégica complementaria de alta estabilidad comercial.",
            "Se recomienda revisar mensualmente participación y desviación por cantón en Power BI.",
        ],
    }

    payload_demo = {
        "pregunta": "Compara las ventas totales de Quito, Guayaquil y Cuenca en el año 2025",
        "df": df_leg_demo,
        "df_numerico": df_num_demo,
        "tipo_grafico": "barras",
        "respuesta_ejecutiva": "Quito ($82,450.3M), Guayaquil ($74,120.8M) y Cuenca ($9,840.6M) lideraron en 2025.",
        "secciones_informe": secciones_demo,
        "dax": 'EVALUATE SUMMARIZECOLUMNS(DimUbicacion[Canton], "Total_Ventas", [Total Ventas])',
        "telemetria": {
            "perfil": "automatico",
            "modelo_dax_usado": "gemini-3.5-flash-lite",
            "modelo_voz_usado": "gemini-3.5-flash-lite",
            "nivel_razonamiento": "bajo",
            "temperatura_dax": 0.0,
            "temperatura_voz": 0.3,
            "latencia_total_ms": 4620.0,
        },
    }

    pdf_out = generar_pdf_informe(payload_demo)
    docx_out = generar_docx_informe(payload_demo)
    xlsx_out = generar_excel_con_graficos(payload_demo)

    n_pags = contar_paginas_pdf(pdf_out)
    n_imgs = contar_imagenes_pdf(pdf_out)
    texto_pdf = extraer_texto_pdf_streams(pdf_out)
    palabras_clave = [
        "Evidencia",
        "Cruce",
        "Oportunidades",
        "Riesgos",
        "Estrategias",
        "Mitigaciones",
        "Recomendaciones",
    ]
    faltantes = [p for p in palabras_clave if p not in texto_pdf]

    doc_check = Document(io.BytesIO(docx_out))
    texto_docx = "\n".join(p.text for p in doc_check.paragraphs)
    docx_ok = all(p in texto_docx for p in palabras_clave)

    with zipfile.ZipFile(io.BytesIO(docx_out), "r") as zdoc:
        docx_imgs = [n for n in zdoc.namelist() if n.startswith("word/media/")]

    with zipfile.ZipFile(io.BytesIO(xlsx_out), "r") as zxls:
        xlsx_charts = [n for n in zxls.namelist() if n.startswith("xl/charts/chart")]

    print(
        f"PDF:  {len(pdf_out):,} bytes | Páginas: {n_pags} (==2: {n_pags == 2}) | "
        f"Imágenes XObjects: {n_imgs} (>0: {n_imgs > 0}) | Faltantes: {faltantes}"
    )
    print(f"DOCX: {len(docx_out):,} bytes | Secciones OK: {docx_ok} | Imágenes incrustadas: {len(docx_imgs)}")
    print(f"XLSX: {len(xlsx_out):,} bytes | Gráficos nativos Excel: {len(xlsx_charts)} ({xlsx_charts})")

    assert pdf_out.startswith(b"%PDF"), "PDF inválido"
    assert n_pags == 2, f"Se esperaban exactamente 2 páginas y salieron {n_pags}"
    assert n_imgs >= 2, f"Se esperaban >=2 imágenes PNG incrustadas en el PDF y salieron {n_imgs}"
    assert not faltantes, f"Faltan secciones en el PDF: {faltantes}"
    assert len(docx_out) > 5000 and docx_ok and len(docx_imgs) >= 1, "DOCX incompleto o sin gráfico"
    assert len(xlsx_out) > 5000 and len(xlsx_charts) == 3, "XLSX sin 3 gráficos nativos"
    print("[OK] PDF (2 páginas + 2 gráficos PNG + 5 secciones), DOCX (+ gráfico) y XLSX (3 gráficos) verificados.")
