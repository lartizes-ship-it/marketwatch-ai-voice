"""
MOTOR EDITORIAL PDF EJECUTIVO — EXACTAMENTE 4 HOJAS (ESTÁNDAR MCKINSEY & COMPANY).

Estructura estricta verificada por conteo de páginas con `pypdf`:
  - HOJA 1 — Portada Ejecutiva, KPIs Maestros y Panorama Macro:
      * Cabecera co-branded en 3 columnas exclusivas (logo MarketWatch izq, título centrado sin
        solapamiento, logo AI Studio — Human Prime der + línea divisoria champán dorado `#C5A059`).
      * Cinta de metadatos del corte activo + 4 tarjetas KPI (subtítulos contextuales reales).
      * Gráficos 1 y 2 en 300 DPI + Síntesis Directiva vinculando Corte Activo y Universo SRI.
  - HOJA 2 — Radiografía Sectorial y Tabla Consolidada de Ponderaciones:
      * Cuadrícula limpia 2×2 con Gráficos 3, 4, 5 y 6 (300 DPI).
      * Tabla Consolidada de Ponderaciones y Priorización (100.0% por categoría, cero truncamientos '...').
  - HOJA 3 — Conclusiones y Recomendaciones Extensas (100% Completo, 0% Truncamiento):
      * Dos columnas editoriales amplias y aireadas con texto íntegro y marcadores limpios
        (`Base SRI:` y `Radar Económico:`).
  - HOJA 4 — Playbook Ponderado de 9 Estrategias (100% Completo, 0% Truncamiento):
      * Rejilla editorial 3×3 (Corto, Mediano y Largo Plazo) con todos los campos completos,
        pie institucional con fuentes económicas filtradas (Ecuador/LATAM/finanzas globales)
        y firma técnica: "Market Watch Inteligencia de Mercado · Powered by AI Studio — Human Prime".
"""

from __future__ import annotations

import io
import re
from pathlib import Path
from typing import Any, Optional
from xml.sax.saxutils import escape as xml_escape

from pypdf import PdfReader
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY, TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import (
    HRFlowable,
    Image as RLImage,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from agents.pbi_schema import alias_ciiu_corto, es_fuente_economica_valida
from agents.schemas import MatrizEstrategicaOutput

BASE_DIR = Path(__file__).resolve().parent.parent
ASSETS_DIR = BASE_DIR / "assets"
EXPORTS_DIR = BASE_DIR / "exports"
DEFAULT_PDF_OUTPUT_PATH = EXPORTS_DIR / "MarketWatch_AI_Reporte_Ejecutivo.pdf"
LOGO_MW_PATH = ASSETS_DIR / "logo_marketwatch.jpg"
LOGO_AI_PATH = ASSETS_DIR / "logo_ai_studio.jpg"
LOGO_AI_PNG_FALLBACK = ASSETS_DIR / "AI STUDIO LOGO.png"

CLR_VINO = colors.HexColor("#9E2A2B")
CLR_OBSIDIANA = colors.HexColor("#0D0E12")
CLR_CHAMPAN = colors.HexColor("#C5A059")
CLR_CHAMPAN_BG = colors.HexColor("#FBF7EE")
CLR_VERDE = colors.HexColor("#17804A")
CLR_VERDE_BG = colors.HexColor("#ECFDF5")
CLR_ROJO_BG = colors.HexColor("#FEF2F2")
CLR_AZUL_BG = colors.HexColor("#EFF6FF")
CLR_SLATE = colors.HexColor("#475569")
CLR_BORDER = colors.HexColor("#CBD5E1")
CLR_TEXTO = colors.HexColor("#0F172A")


def _limpiar_prosa_editorial(texto: Any, convertir_parrafos: bool = False) -> str:
    """
    Limpia etiquetas duplicadas o crudas sin truncar texto con '...':
      - Deduplica [DATO DURO PBI/SRI] y [CONTEXTO RADAR VERIFICADO] repetidos.
      - Elimina URLs crudas entre paréntesis en la prosa (trazabilidad queda en el pie).
      - Corrige palabras consecutivas duplicadas accidentales.
      - Convierte marcadores técnicos en etiquetas editoriales limpias en negrita:
        `Base SRI:` y `Radar Económico:`.
    """
    s = str(texto or "").strip()
    # Deduplicar marcadores repetidos
    s = re.sub(r"(\[CONTEXTO RADAR VERIFICADO\]\s*){2,}", "[CONTEXTO RADAR VERIFICADO] ", s)
    s = re.sub(r"(\[DATO DURO PBI/SRI\]\s*){2,}", "[DATO DURO PBI/SRI] ", s)
    # Limpiar URLs crudas embebidas entre paréntesis en la narrativa editorial
    s = re.sub(r"\s*\(https?://[^)]+\)", "", s)
    # Quitar elipsis residuales si vinieran de algún texto externo
    s = s.replace("...", "").replace("…", "")
    # Corregir duplicación accidental de palabras consecutivas (ej. "de de")
    s = re.sub(r"\b([A-Za-zÁÉÍÓÚáéíóúñÑ]{2,})\s+\1\b", r"\1", s, flags=re.IGNORECASE)

    # Normalizar saltos de párrafo antes de escapar XML
    if convertir_parrafos:
        parrafos = [re.sub(r"\s+", " ", p).strip() for p in re.split(r"\n\s*\n+", s) if p.strip()]
        esc_p = [xml_escape(p) for p in parrafos]
        out = "<br/><br/>".join(esc_p)
    else:
        out = xml_escape(re.sub(r"\s+", " ", s).strip())

    out = out.replace("[DATO DURO PBI/SRI]", "<b>Base SRI:</b>")
    out = out.replace("[CONTEXTO RADAR VERIFICADO]", "<b>Radar Económico:</b>")
    # Resaltar encabezados numerados/bloques en Hoja 3
    out = re.sub(r"(^|<br/><br/>)(\d+\.\s+[^:]+:)", r"\1<b>\2</b>", out)
    out = re.sub(r"(^|<br/><br/>)(Bloque\s+\d+\s+—\s+[^:]+:)", r"\1<b>\2</b>", out)
    return out


def _esc_plano(texto: Any) -> str:
    """Escapa texto plano sin truncar jamás con '...'."""
    s = re.sub(r"\s+", " ", str(texto or "").strip())
    s = s.replace("...", "").replace("…", "")
    return xml_escape(s)


def _imagen_proporcional(path: Path, max_w_mm: float, max_h_mm: float) -> Optional[RLImage]:
    if not path.exists():
        return None
    try:
        from PIL import Image as PILImage

        with PILImage.open(path) as im:
            w_px, h_px = im.size
        ratio = w_px / max(h_px, 1)
        w = max_w_mm * mm
        h = w / ratio
        if h > max_h_mm * mm:
            h = max_h_mm * mm
            w = h * ratio
        return RLImage(str(path), width=w, height=h)
    except Exception:
        return None


def _imagen_desde_bytes(png_bytes: bytes, width_mm: float, height_mm: float) -> RLImage:
    return RLImage(io.BytesIO(png_bytes), width=width_mm * mm, height=height_mm * mm)


def _subtitulo_kpi_limpio(valor_var: str, fallback_ctx: str) -> str:
    s = str(valor_var or "").strip()
    if not s or "0.0%" in s or s.upper() == "N/D":
        return fallback_ctx
    return s


def _construir_documento_pdf_4_hojas(
    matriz: MatrizEstrategicaOutput,
    graficos_png: dict[str, bytes],
    kpis: dict[str, str],
    filtros_corte: dict[str, Any],
    escala_tipografica: float = 1.0,
    consulta_activa: Optional[dict[str, Any]] = None,
) -> bytes:
    buf = io.BytesIO()
    margen_x = 11 * mm
    ancho_util = A4[0] - 2 * margen_x

    # Filtrar estrictamente fuentes económicas válidas (excluye medios locales extranjeros irrelevantes)
    citas_validas = [
        c for c in (matriz.trazabilidad_fuentes or []) if es_fuente_economica_valida(c.fuente, c.url)
    ]
    partes_fuentes: list[str] = []
    vistas_fuentes: set[str] = set()
    for c in citas_validas:
        nom_limpio = re.sub(r"\s*\([^)]*\)\s*", " ", str(c.fuente or "")).strip()
        if not nom_limpio or nom_limpio.lower() in vistas_fuentes:
            continue
        item = f"{nom_limpio} ({c.fecha_publicacion})"
        candidato = ", ".join(partes_fuentes + [item])
        if len(candidato) <= 122:
            partes_fuentes.append(item)
            vistas_fuentes.add(nom_limpio.lower())
        if len(partes_fuentes) >= 5:
            break
    fuentes_pie = ", ".join(partes_fuentes) or "Base SRI Oficial / Power BI Ventas SRI Pro"

    def _dibujar_pie(canvas, doc):
        pg = canvas.getPageNumber()
        canvas.saveState()
        canvas.setStrokeColor(CLR_CHAMPAN)
        canvas.setLineWidth(0.75)
        canvas.line(margen_x, 12.5 * mm, A4[0] - margen_x, 12.5 * mm)
        canvas.setFont("Helvetica-Bold", 6.8)
        canvas.setFillColor(CLR_OBSIDIANA)
        canvas.drawString(
            margen_x,
            8.5 * mm,
            "Market Watch Inteligencia de Mercado · Powered by AI Studio — Human Prime",
        )
        canvas.setFont("Helvetica", 6.2)
        canvas.setFillColor(CLR_SLATE)
        canvas.drawString(margen_x, 5.2 * mm, f"Fuentes Radar Verificadas: {fuentes_pie}")
        canvas.setFont("Helvetica-Bold", 7.0)
        canvas.setFillColor(CLR_VINO)
        canvas.drawRightString(A4[0] - margen_x, 8.5 * mm, f"Página {pg} de 4")
        canvas.restoreState()

    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=margen_x,
        rightMargin=margen_x,
        topMargin=9 * mm,
        bottomMargin=15 * mm,
        title="Market Watch — Informe Ejecutivo de Inteligencia Económica (4 Hojas)",
        author="AI Studio — Human Prime",
    )

    f = escala_tipografica
    st_hdr_title = ParagraphStyle(
        "HdrTitle",
        fontName="Helvetica-Bold",
        fontSize=10.4 * f,
        leading=12.4 * f,
        textColor=CLR_OBSIDIANA,
        alignment=TA_CENTER,
    )
    st_hdr_sub = ParagraphStyle(
        "HdrSub",
        fontName="Helvetica",
        fontSize=7.0 * f,
        leading=8.8 * f,
        textColor=CLR_SLATE,
        alignment=TA_CENTER,
    )
    st_h2 = ParagraphStyle(
        "H2",
        fontName="Helvetica-Bold",
        fontSize=8.6 * f,
        leading=10.2 * f,
        textColor=CLR_VINO,
        spaceBefore=1.5,
        spaceAfter=2,
    )
    st_meta = ParagraphStyle("Meta", fontName="Helvetica", fontSize=7.0 * f, leading=8.6 * f, textColor=CLR_SLATE)
    st_body = ParagraphStyle("Body", fontName="Helvetica", fontSize=7.1 * f, leading=9.0 * f, textColor=CLR_TEXTO)
    st_tbl_hdr = ParagraphStyle("TblHdr", fontName="Helvetica-Bold", fontSize=6.4 * f, leading=7.8 * f, textColor=colors.white)
    st_right = ParagraphStyle("Right", fontName="Helvetica-Bold", fontSize=6.6 * f, leading=8.0 * f, textColor=CLR_CHAMPAN, alignment=TA_RIGHT)

    story: list[Any] = []

    # =========================================================================
    # HOJA 1 — PORTADA EJECUTIVA, 4 KPIS MAESTROS Y GRÁFICOS 1–2 (300 DPI)
    # =========================================================================
    logo_mw = _imagen_proporcional(LOGO_MW_PATH, max_w_mm=38, max_h_mm=15)
    logo_ai_path = LOGO_AI_PATH if LOGO_AI_PATH.exists() else LOGO_AI_PNG_FALLBACK
    logo_ai = _imagen_proporcional(logo_ai_path, max_w_mm=17, max_h_mm=12.5)

    col_izq: Any = logo_mw or Paragraph("<b>MARKET WATCH</b>", st_hdr_title)
    col_cen_tbl = Table(
        [
            [Paragraph("INFORME EJECUTIVO DE INTELIGENCIA ECONÓMICA", st_hdr_title)],
            [Paragraph(f"Power BI (Ventas SRI Pro) × Radar Multi-Agente · Corte {matriz.fecha_corte}", st_hdr_sub)],
        ],
        colWidths=[ancho_util - 86 * mm],
    )
    col_cen_tbl.setStyle(
        TableStyle(
            [
                ("LEFTPADDING", (0, 0), (-1, -1), 4),
                ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                ("TOPPADDING", (0, 0), (-1, -1), 0),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 1),
            ]
        )
    )
    if logo_ai:
        col_der_tbl = Table(
            [[logo_ai], [Paragraph("AI Studio — Human Prime", st_right)]],
            colWidths=[42 * mm],
        )
        col_der_tbl.setStyle(
            TableStyle(
                [
                    ("ALIGN", (0, 0), (-1, -1), "RIGHT"),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 0),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                    ("TOPPADDING", (0, 0), (-1, -1), 0),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 1),
                ]
            )
        )
        col_der: Any = col_der_tbl
    else:
        col_der = Paragraph("AI Studio — Human Prime", st_right)

    hdr_tbl = Table(
        [[col_izq, col_cen_tbl, col_der]],
        colWidths=[44 * mm, ancho_util - 86 * mm, 42 * mm],
    )
    hdr_tbl.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("ALIGN", (0, 0), (0, 0), "LEFT"),
                ("ALIGN", (1, 0), (1, 0), "CENTER"),
                ("ALIGN", (2, 0), (2, 0), "RIGHT"),
                ("LEFTPADDING", (0, 0), (-1, -1), 1),
                ("RIGHTPADDING", (0, 0), (-1, -1), 1),
                ("TOPPADDING", (0, 0), (-1, -1), 1),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
            ]
        )
    )
    story.append(hdr_tbl)
    story.append(HRFlowable(width="100%", thickness=1.6, color=CLR_CHAMPAN, spaceBefore=2, spaceAfter=3.5))

    # Ficha del corte activo (priorizando filtros_detectados de consulta_activa si existe)
    ca = consulta_activa if isinstance(consulta_activa, dict) else None
    f_ca = dict(ca.get("filtros_detectados") or {}) if ca else {}
    anios_txt = str(f_ca.get("periodo") or "").strip() or (
        ", ".join(str(a) for a in (filtros_corte.get("anios") or [])) or "Consolidado 2021–2026"
    )
    mes_txt = str(filtros_corte.get("mes") or "Todos los meses")
    op_txt = str(f_ca.get("operacion") or filtros_corte.get("operacion") or "Total Ventas / Operación Activa")
    terr_txt = str(f_ca.get("territorio") or "").strip() or (
        ", ".join(str(x) for x in ((filtros_corte.get("provincias") or []) + (filtros_corte.get("cantones") or [])))
        or "Ecuador (Nacional)"
    )
    ciiu_txt = str(f_ca.get("macrosector") or "").strip() or (
        ", ".join(alias_ciiu_corto(str(x)) for x in (filtros_corte.get("sectores_ciiu_n1") or []))
        or "Todos los Macrosectores DimCIIU"
    )

    meta_tbl = Table(
        [
            [
                Paragraph(
                    f"<b>Período:</b> {_esc_plano(anios_txt)}  |  <b>Mes:</b> {_esc_plano(mes_txt)}  |  "
                    f"<b>Operación:</b> {_esc_plano(op_txt)}  |  <b>Territorio:</b> {_esc_plano(terr_txt)}  |  "
                    f"<b>CIIU:</b> {_esc_plano(ciiu_txt)}",
                    st_meta,
                )
            ]
        ],
        colWidths=[ancho_util],
    )
    meta_tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F8FAFC")),
                ("BOX", (0, 0), (-1, -1), 0.5, CLR_BORDER),
                ("LEFTPADDING", (0, 0), (-1, -1), 6),
                ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                ("TOPPADDING", (0, 0), (-1, -1), 2.5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
            ]
        )
    )
    story.append(meta_tbl)
    story.append(Spacer(1, 2.0 * mm))

    # Bloque destacado: CONSULTA EJECUTADA (VOZ / BIBLIOTECA DE PROMPTS / CONSULTA LIBRE)
    tiene_bloque_consulta = bool(ca and str(ca.get("pregunta_exacta") or "").strip())
    if tiene_bloque_consulta and ca is not None:
        origen_q = str(ca.get("origen") or "Consulta Libre").strip()
        preg_q = str(ca.get("pregunta_exacta") or "").strip()
        resp_cop_q = str(ca.get("respuesta_copiloto") or "").strip().replace("\n", " ")
        # Limpiar cualquier '...' en el hallazgo sin cortar oraciones con puntos suspensivos
        resp_cop_q = re.sub(r"\.{3,}|…", ".", resp_cop_q)
        if len(resp_cop_q) > 360:
            corte_r = resp_cop_q[:360]
            if ". " in corte_r[120:]:
                resp_cop_q = corte_r.rsplit(". ", 1)[0] + "."
            else:
                resp_cop_q = corte_r.rsplit(" ", 1)[0].rstrip(" ,;:-") + "."
        txt_consulta = (
            f"<b>CONSULTA EJECUTADA ({_esc_plano(origen_q.upper())}):</b> "
            f"\"{_esc_plano(preg_q)}\""
        )
        if resp_cop_q:
            txt_consulta += f"<br/><b>Hallazgo Central del Copiloto:</b> {_limpiar_prosa_editorial(resp_cop_q)}"
        consulta_tbl = Table([[Paragraph(txt_consulta, st_body)]], colWidths=[ancho_util])
        consulta_tbl.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F1F5F9")),
                    ("LINEBEFORE", (0, 0), (0, -1), 3.0, CLR_OBSIDIANA),
                    ("BOX", (0, 0), (-1, -1), 0.5, CLR_BORDER),
                    ("LEFTPADDING", (0, 0), (-1, -1), 6.5),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 6.5),
                    ("TOPPADDING", (0, 0), (-1, -1), 3.2),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 3.2),
                ]
            )
        )
        story.append(consulta_tbl)
        story.append(Spacer(1, 2.0 * mm))

    # Cinta de 4 tarjetas KPI (títulos y unidades adaptados estrictamente a `consulta_activa`)
    kpi_cards = [
        (
            kpis.get("kpi_1_titulo", "KPI MES"),
            kpis.get("kpi_mes_valor", "Dato no disponible"),
            _subtitulo_kpi_limpio(kpis.get("kpi_mes_var", ""), "Promedio Mensual"),
        ),
        (
            kpis.get("kpi_2_titulo", "KPI YTD"),
            kpis.get("kpi_ytd_valor", "Dato no disponible"),
            _subtitulo_kpi_limpio(kpis.get("kpi_ytd_var", ""), "Corte Consolidado"),
        ),
        (
            kpis.get("kpi_3_titulo", "KPI 12M (ULT12 MS)"),
            kpis.get("kpi_12m_valor", "Dato no disponible"),
            _subtitulo_kpi_limpio(kpis.get("kpi_12m_var", ""), "Base Top Activa"),
        ),
        (
            kpis.get("kpi_4_titulo", "% MARGEN OPERATIVO"),
            kpis.get("margen_operativo", "Dato no disponible"),
            _subtitulo_kpi_limpio(kpis.get("margen_sub", ""), "Modelo Power BI SRI Pro"),
        ),
    ]
    kpi_cells = [
        Paragraph(
            f"<font size='{6.0 * f:.1f}' color='#64748B'><b>{_esc_plano(tit)}</b></font><br/>"
            f"<font size='{10.8 * f:.1f}' color='#0D0E12'><b>{_esc_plano(val)}</b></font><br/>"
            f"<font size='{6.3 * f:.1f}' color='#9E2A2B'><b>{_esc_plano(sub)}</b></font>",
            st_body,
        )
        for tit, val, sub in kpi_cards
    ]
    kpi_tbl = Table([kpi_cells], colWidths=[ancho_util / 4.0] * 4)
    kpi_tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), CLR_CHAMPAN_BG),
                ("BOX", (0, 0), (-1, -1), 0.7, CLR_CHAMPAN),
                ("INNERGRID", (0, 0), (-1, -1), 0.5, CLR_BORDER),
                ("LEFTPADDING", (0, 0), (-1, -1), 5.5),
                ("RIGHTPADDING", (0, 0), (-1, -1), 5.5),
                ("TOPPADDING", (0, 0), (-1, -1), 4.0),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4.0),
            ]
        )
    )
    story.append(kpi_tbl)
    story.append(Spacer(1, 2.2 * mm))

    # Gráficos 1 y 2 en alta resolución (300 DPI) con altura ajustada si existe bloque de consulta
    h_g12 = 68.0 if tiene_bloque_consulta else 79.0
    story.append(
        Paragraph(
            f"PANORAMA DIRECTO Y BENCHMARK — {_esc_plano(ciiu_txt.upper())} (300 DPI)"
            if tiene_bloque_consulta
            else "PANORAMA MACRO Y CONCENTRACIÓN PARETO 80/20 (300 DPI)",
            st_h2,
        )
    )
    if "g1_cascada_yoy" in graficos_png:
        story.append(_imagen_desde_bytes(graficos_png["g1_cascada_yoy"], width_mm=184, height_mm=h_g12))
        story.append(Spacer(1, 1.6 * mm))
    if "g2_pareto_8020" in graficos_png:
        story.append(_imagen_desde_bytes(graficos_png["g2_pareto_8020"], width_mm=184, height_mm=h_g12))
        story.append(Spacer(1, 2.0 * mm))

    # Síntesis Directiva vinculando Corte Activo con Universo Nacional SRI ($230.22 B)
    corte_ref = kpis.get("kpi_mes_valor", "Corte Activo") if tiene_bloque_consulta else kpis.get("kpi_ytd_valor", "Corte Activo")
    puente_corte = (
        f"<b>Síntesis Directiva ({_esc_plano(ciiu_txt)}: {_esc_plano(corte_ref)} vs. Universo Nacional SRI $230.22 mil millones):</b> "
        f"{_limpiar_prosa_editorial(matriz.sintesis_directiva)}"
    )
    sint_tbl = Table([[Paragraph(puente_corte, st_body)]], colWidths=[ancho_util])
    sint_tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F8FAFC")),
                ("LINEBEFORE", (0, 0), (0, -1), 3.0, CLR_VINO),
                ("BOX", (0, 0), (-1, -1), 0.4, CLR_BORDER),
                ("LEFTPADDING", (0, 0), (-1, -1), 7),
                ("RIGHTPADDING", (0, 0), (-1, -1), 7),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    story.append(sint_tbl)

    # =========================================================================
    # HOJA 2 — RADIOGRAFÍA SECTORIAL (GRÁFICOS 3–6 EN 2×2) + TABLA CONSOLIDADA
    # =========================================================================
    story.append(PageBreak())
    story.append(Paragraph("HOJA 2 · RADIOGRAFÍA SECTORIAL (300 DPI) Y TABLA CONSOLIDADA DE PONDERACIONES", st_h2))
    story.append(HRFlowable(width="100%", thickness=1.0, color=CLR_CHAMPAN, spaceBefore=1, spaceAfter=2))

    w_q = 91.0
    h_q = 43.0
    c3 = _imagen_desde_bytes(graficos_png["g3_brecha_promedio"], w_q, h_q) if "g3_brecha_promedio" in graficos_png else Paragraph("Gráfico 3", st_meta)
    c4 = _imagen_desde_bytes(graficos_png["g4_matriz_bcg"], w_q, h_q) if "g4_matriz_bcg" in graficos_png else Paragraph("Gráfico 4", st_meta)
    c5 = _imagen_desde_bytes(graficos_png["g5_heatmap_ytd"], w_q, h_q) if "g5_heatmap_ytd" in graficos_png else Paragraph("Gráfico 5", st_meta)
    c6 = _imagen_desde_bytes(graficos_png["g6_serie_radar_overlay"], w_q, h_q) if "g6_serie_radar_overlay" in graficos_png else Paragraph("Gráfico 6", st_meta)

    grid_2x2 = Table([[c3, c4], [c5, c6]], colWidths=[ancho_util / 2.0, ancho_util / 2.0])
    grid_2x2.setStyle(
        TableStyle(
            [
                ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("LEFTPADDING", (0, 0), (-1, -1), 1.0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 1.0),
                ("TOPPADDING", (0, 0), (-1, -1), 1.0),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 1.5),
            ]
        )
    )
    story.append(grid_2x2)
    story.append(Spacer(1, 2.0 * mm))

    story.append(Paragraph("TABLA CONSOLIDADA DE PONDERACIONES Y PRIORIZACIÓN (SUMA 100.0% POR CATEGORÍA)", st_h2))
    st_ctbl = ParagraphStyle("CTbl", fontName="Helvetica", fontSize=5.55 * f, leading=6.6 * f, textColor=CLR_TEXTO)
    st_chdr = ParagraphStyle("CHdr", fontName="Helvetica-Bold", fontSize=5.8 * f, leading=6.8 * f, textColor=colors.white)

    def _prio_html(nivel: str) -> str:
        if nivel == "CRÍTICO":
            return "<font color='#9E2A2B'><b>CRÍTICO</b></font>"
        if nivel == "ALTO":
            return "<font color='#B45309'><b>ALTO</b></font>"
        return "<font color='#475569'><b>MEDIO</b></font>"

    filas_cons: list[list[Any]] = [
        [
            Paragraph("Categoría", st_chdr),
            Paragraph("Factor / Iniciativa", st_chdr),
            Paragraph("Peso %", st_chdr),
            Paragraph("Imp.", st_chdr),
            Paragraph("P./Urg.", st_chdr),
            Paragraph("Score", st_chdr),
            Paragraph("Prioridad", st_chdr),
        ]
    ]
    bloques_cons = [
        ("Oportunidad", sorted(matriz.oportunidades_alto_retorno, key=lambda x: -x.score_ponderado), lambda x: f"{x.id} · {alias_ciiu_corto(x.titulo)}"),
        ("Riesgo", sorted(matriz.riesgos_criticos, key=lambda x: -x.score_ponderado), lambda x: f"{x.id} · {alias_ciiu_corto(x.titulo)}"),
        ("Mitigación", sorted(matriz.mitigaciones_accionables, key=lambda x: -x.score_ponderado), lambda x: f"{x.id}→{x.riesgo_id} · {x.titulo}"),
        ("Estrategia", sorted(matriz.estrategias_profundas, key=lambda x: -x.score_ponderado), lambda x: f"{x.id} ({x.horizonte.split(' ')[0]}) · {x.titulo_ejecutivo}"),
    ]
    row_styles: list[tuple[Any, ...]] = [
        ("BACKGROUND", (0, 0), (-1, 0), CLR_OBSIDIANA),
        ("GRID", (0, 0), (-1, -1), 0.35, CLR_BORDER),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("ALIGN", (2, 0), (-1, -1), "CENTER"),
        ("LEFTPADDING", (0, 0), (-1, -1), 3),
        ("RIGHTPADDING", (0, 0), (-1, -1), 3),
        ("TOPPADDING", (0, 0), (-1, -1), 1.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 1.5),
    ]
    bg_cat = {
        "Oportunidad": CLR_VERDE_BG,
        "Riesgo": CLR_ROJO_BG,
        "Mitigación": CLR_AZUL_BG,
        "Estrategia": CLR_CHAMPAN_BG,
    }
    row_idx = 1
    for cat_lbl, lista_cat, fmt_fn in bloques_cons:
        for it in lista_cat:
            filas_cons.append(
                [
                    Paragraph(f"<b>{cat_lbl}</b>", st_ctbl),
                    Paragraph(_esc_plano(fmt_fn(it)), st_ctbl),
                    Paragraph(f"<b>{it.peso_pct:.1f}%</b>", st_ctbl),
                    Paragraph(f"{it.impacto_1_10:.1f}", st_ctbl),
                    Paragraph(f"{it.urgencia_o_probabilidad_1_10:.1f}", st_ctbl),
                    Paragraph(f"<b>{it.score_ponderado:.2f}</b>", st_ctbl),
                    Paragraph(_prio_html(it.nivel_prioridad), st_ctbl),
                ]
            )
            row_styles.append(("BACKGROUND", (0, row_idx), (-1, row_idx), bg_cat[cat_lbl]))
            row_idx += 1

    cons_tbl = Table(
        filas_cons,
        colWidths=[
            ancho_util * 0.12,
            ancho_util * 0.49,
            ancho_util * 0.08,
            ancho_util * 0.07,
            ancho_util * 0.07,
            ancho_util * 0.07,
            ancho_util * 0.10,
        ],
    )
    cons_tbl.setStyle(TableStyle(row_styles))
    story.append(cons_tbl)

    # =========================================================================
    # HOJA 3 — CONCLUSIONES Y RECOMENDACIONES EXTENSAS (100% ÍNTEGRO, 0% '...')
    # =========================================================================
    story.append(PageBreak())
    story.append(Paragraph("HOJA 3 · CONCLUSIONES EJECUTIVAS Y RECOMENDACIONES DIRECTIVAS EXTENSAS", st_h2))
    story.append(HRFlowable(width="100%", thickness=1.2, color=CLR_CHAMPAN, spaceBefore=1, spaceAfter=4))

    st_ext_col = ParagraphStyle(
        "ExtCol",
        fontName="Helvetica",
        fontSize=7.45 * f,
        leading=10.1 * f,
        textColor=CLR_TEXTO,
        alignment=TA_JUSTIFY,
    )
    st_ext_hdr = ParagraphStyle(
        "ExtHdr",
        fontName="Helvetica-Bold",
        fontSize=7.6 * f,
        leading=9.4 * f,
        textColor=colors.white,
    )

    ext_tbl = Table(
        [
            [
                Paragraph("CONCLUSIONES EJECUTIVAS EXTENSAS (ANÁLISIS CRUZADO PBI/SRI + RADAR)", st_ext_hdr),
                Paragraph("RECOMENDACIONES DIRECTIVAS EXTENSAS (GERENCIA GENERAL Y COMERCIAL)", st_ext_hdr),
            ],
            [
                Paragraph(_limpiar_prosa_editorial(matriz.conclusiones_ejecutivas_extensas, convertir_parrafos=True), st_ext_col),
                Paragraph(_limpiar_prosa_editorial(matriz.recomendaciones_directivas_extensas, convertir_parrafos=True), st_ext_col),
            ],
        ],
        colWidths=[ancho_util / 2.0, ancho_util / 2.0],
    )
    ext_tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (0, 0), CLR_OBSIDIANA),
                ("BACKGROUND", (1, 0), (1, 0), CLR_VINO),
                ("BACKGROUND", (0, 1), (-1, 1), colors.HexColor("#FAFCFF")),
                ("GRID", (0, 0), (-1, -1), 0.5, CLR_BORDER),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 7),
                ("RIGHTPADDING", (0, 0), (-1, -1), 7),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    story.append(ext_tbl)

    # =========================================================================
    # HOJA 4 — PLAYBOOK PONDERADO DE 9 ESTRATEGIAS (100% ÍNTEGRO, 0% '...')
    # =========================================================================
    story.append(PageBreak())
    story.append(
        Paragraph(
            "HOJA 4 · PLAYBOOK ESTRATÉGICO PONDERADO — 9 ESTRATEGIAS COMPLETAS (CORTO · MEDIANO · LARGO PLAZO)",
            st_h2,
        )
    )
    story.append(HRFlowable(width="100%", thickness=1.2, color=CLR_CHAMPAN, spaceBefore=1, spaceAfter=3))

    st_est_full = ParagraphStyle(
        "EstFull",
        fontName="Helvetica",
        fontSize=5.85 * f,
        leading=7.05 * f,
        textColor=CLR_TEXTO,
        alignment=TA_LEFT,
    )

    horizontes_orden = [
        ("Corto Plazo (0–90 días)", CLR_VINO, colors.HexColor("#FFF5F5")),
        ("Mediano Plazo (3–12 meses)", CLR_OBSIDIANA, colors.HexColor("#F8FAFC")),
        ("Largo Plazo (12–36 meses)", CLR_VERDE, colors.HexColor("#F0FDF4")),
    ]

    for hor_lbl, clr_hdr, clr_bg in horizontes_orden:
        ests = sorted(
            [e for e in matriz.estrategias_profundas if e.horizonte == hor_lbl],
            key=lambda x: -x.score_ponderado,
        )[:3]
        hdr_band = Table(
            [[Paragraph(f"HORIZONTE: {hor_lbl.upper()}", st_tbl_hdr)]],
            colWidths=[ancho_util],
        )
        hdr_band.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, -1), clr_hdr),
                    ("LEFTPADDING", (0, 0), (-1, -1), 5),
                    ("TOPPADDING", (0, 0), (-1, -1), 2),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
                ]
            )
        )
        story.append(hdr_band)

        cols_est = []
        for est in ests:
            celda = Paragraph(
                f"<b>#{est.ranking_importancia} {est.id} [{est.peso_pct:.1f}% · Score {est.score_ponderado:.2f} · {est.nivel_prioridad}] {_esc_plano(est.titulo_ejecutivo)}</b><br/>"
                f"<b>Qué y por qué:</b> {_limpiar_prosa_editorial(est.que_y_por_que_hacerlo)}<br/>"
                f"<b>Cómo:</b> {_limpiar_prosa_editorial(est.como_hacerlo)}<br/>"
                f"<b>Cuándo:</b> {_esc_plano(est.cuando_hacerlo)}<br/>"
                f"<b>Dónde:</b> {_esc_plano(est.donde_hacerlo)}<br/>"
                f"<b>KPI y Dueño:</b> {_esc_plano(est.kpi_y_responsable)}",
                st_est_full,
            )
            cols_est.append(celda)
        while len(cols_est) < 3:
            cols_est.append(Paragraph("Dato no disponible en el corte actual.", st_est_full))

        est_tbl = Table([cols_est], colWidths=[ancho_util / 3.0] * 3)
        est_tbl.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, -1), clr_bg),
                    ("GRID", (0, 0), (-1, -1), 0.45, CLR_BORDER),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 4),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                    ("TOPPADDING", (0, 0), (-1, -1), 3),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                ]
            )
        )
        story.append(est_tbl)
        story.append(Spacer(1, 2.2 * mm))

    doc.build(story, onFirstPage=_dibujar_pie, onLaterPages=_dibujar_pie)
    return buf.getvalue()


def generar_pdf_ejecutivo_4_hojas(
    matriz: MatrizEstrategicaOutput,
    graficos_png: dict[str, bytes],
    kpis: Optional[dict[str, str]] = None,
    filtros_corte: Optional[dict[str, Any]] = None,
    consulta_activa: Optional[dict[str, Any]] = None,
) -> bytes:
    """
    Genera el PDF Ejecutivo co-branded de EXACTAMENTE 4 páginas verificadas con `pypdf`
    con 0% de truncamiento de texto en Conclusiones, Recomendaciones y Playbook.
    """
    kpis_ef = kpis or {
        "kpi_mes_valor": "Dato no disponible",
        "kpi_mes_var": "Promedio Mensual",
        "kpi_ytd_valor": "Dato no disponible",
        "kpi_ytd_var": "Corte Consolidado",
        "kpi_12m_valor": "Dato no disponible",
        "kpi_12m_var": "Base Top Activa",
        "margen_operativo": "Dato no disponible",
    }
    filtros_ef = filtros_corte or {}

    perfiles = [1.00, 0.95, 0.90, 0.85, 0.80, 0.76, 0.72, 0.68]
    ultimo_pdf = b""
    for escala in perfiles:
        pdf_bytes = _construir_documento_pdf_4_hojas(
            matriz=matriz,
            graficos_png=graficos_png,
            kpis=kpis_ef,
            filtros_corte=filtros_ef,
            escala_tipografica=escala,
            consulta_activa=consulta_activa,
        )
        ultimo_pdf = pdf_bytes
        n_pages = len(PdfReader(io.BytesIO(pdf_bytes)).pages)
        if n_pages == 4:
            return pdf_bytes

    return ultimo_pdf


# Alias de retrocompatibilidad para módulos previos
generar_pdf_ejecutivo_3_hojas = generar_pdf_ejecutivo_4_hojas


def generar_y_guardar_pdf_ejecutivo(
    df_pbi: Any = None,
    filtros_corte: Optional[dict[str, Any]] = None,
    radar_dir: Optional[Path] = None,
    output_path: Optional[Path] = None,
    consulta_activa: Optional[dict[str, Any]] = None,
    usar_llm_contexto: bool = True,
    df_drilldown: Any = None,
) -> dict[str, Any]:
    """
    Pipeline infalible y reactivo usado por `05_app_marketwatch.py` y pruebas end-to-end:
      1. Carga `data/radar/*.json` desde ruta absoluta (o regenera determinísticamente si falta).
      2. Si `consulta_activa` está presente, contextualiza Hojas 2, 3 y 4 específicamente a ese cruce/sector.
      3. Construye los 6 gráficos de élite (respetando `unidad_metrica` y drill-down anti-gráficos planos)
         y los exporta a PNG 300 DPI.
      4. Compila el PDF co-branded de 4 hojas (0% truncamientos), valida con `pypdf` exactamente 4 páginas
         y guarda en `output_path` (por defecto `BASE_DIR / "exports" / "MarketWatch_AI_Reporte_Ejecutivo.pdf"`).
    """
    from agents.agent_04_estrategia import contextualizar_matriz_para_consulta
    from agents.orchestrator import cargar_estado_radar, ejecutar_pipeline_completo
    from visuals.elite_charts import construir_6_graficos_elite, exportar_6_graficos_png_300dpi

    rdir = Path(radar_dir) if radar_dir is not None else (BASE_DIR / "data" / "radar")
    out_p = Path(output_path) if output_path is not None else DEFAULT_PDF_OUTPUT_PATH

    df_ef = df_pbi if df_pbi is not None else (consulta_activa.get("df_cruce") if isinstance(consulta_activa, dict) else None)
    filtros_ef = dict(filtros_corte or {})
    if isinstance(consulta_activa, dict) and consulta_activa.get("filtros_detectados"):
        filtros_ef.update(consulta_activa["filtros_detectados"])

    estado = cargar_estado_radar(rdir)
    if not estado.get("disponible") or estado.get("matriz_estrategica") is None:
        estado = ejecutar_pipeline_completo(
            force_radar=False,
            df_pbi=df_ef,
            filtros_corte=filtros_ef,
            usar_llm=False,
            radar_dir=rdir,
        )

    matriz_efectiva = estado["matriz_estrategica"]
    if isinstance(consulta_activa, dict) and str(consulta_activa.get("pregunta_exacta") or "").strip():
        matriz_efectiva = contextualizar_matriz_para_consulta(
            consulta_activa=consulta_activa,
            matriz_base=matriz_efectiva,
            noticias_tamizadas=estado.get("radar_tamizado"),
            usar_llm=usar_llm_contexto,
        )

    pack = construir_6_graficos_elite(
        df_pbi=df_ef,
        radar_tamizado=estado.get("radar_tamizado"),
        consulta_activa=consulta_activa,
        df_drilldown=df_drilldown,
    )
    pngs_300 = exportar_6_graficos_png_300dpi(pack["figuras"])
    pdf_bytes = generar_pdf_ejecutivo_4_hojas(
        matriz=matriz_efectiva,
        graficos_png=pngs_300,
        kpis=pack["kpis"],
        filtros_corte=filtros_ef,
        consulta_activa=consulta_activa,
    )
    n_pages = len(PdfReader(io.BytesIO(pdf_bytes)).pages)
    if n_pages != 4:
        raise RuntimeError(f"El PDF ejecutivo debe tener exactamente 4 páginas, generado con {n_pages}.")

    out_p.parent.mkdir(parents=True, exist_ok=True)
    out_p.write_bytes(pdf_bytes)
    return {
        "pdf_bytes": pdf_bytes,
        "pdf_path": str(out_p),
        "pages": n_pages,
        "size_bytes": len(pdf_bytes),
        "pack_graficos": pack,
        "matriz_usada": matriz_efectiva,
    }
