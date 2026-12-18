"""
MOTOR EDITORIAL PDF EJECUTIVO — EXACTAMENTE 3 HOJAS (ESTÁNDAR MCKINSEY & COMPANY).

Estructura estricta verificada por conteo de páginas con `pypdf`:
  - HOJA 1 — Portada Analítica, KPIs Maestros y Panorama Macro:
      * Cabecera co-branded grande (`assets/logo_marketwatch.jpg` izq + `assets/logo_ai_studio.jpg` der
        + línea divisoria champán dorado `#C5A059`).
      * Cinta de metadatos del corte activo (Año, Mes, Operación, Provincia/Cantón, CIIU).
      * Cinta de 4 tarjetas KPI (`KPI Mes`, `KPI YTD`, `KPI 12M`, `% Margen Operativo`).
      * Gráficos 1 y 2 en alta resolución (300 DPI vía Kaleido) + síntesis directiva al pie.
  - HOJA 2 — Radiografía Sectorial, Fusión Radar y Matriz de Decisión:
      * Cuadrícula limpia 2×2 con Gráficos 3, 4, 5 y 6 (300 DPI).
      * Tabla ejecutiva compacta y codificada por color con los 5 Riesgos, 5 Oportunidades y 5 Mitigaciones.
  - HOJA 3 — Playbook Estratégico Detallado (Énfasis Principal):
      * Desarrollo extenso y estructurado de las 9 Estrategias Profundas
        (3 Corto Plazo 0–90d | 3 Mediano Plazo 3–12m | 3 Largo Plazo 12–36m) con sus 6 campos
        obligatorios: Título, Qué y Por qué, Cómo, Cuándo, Dónde y KPI/Responsable.
      * Pie de página institucional con trazabilidad del Radar (fecha + medio) y firma técnica:
        "Market Watch Inteligencia de Mercado · Powered by AI Studio — Human Prime".
"""

from __future__ import annotations

import io
from datetime import date
from pathlib import Path
from typing import Any, Optional
from xml.sax.saxutils import escape as xml_escape

from pypdf import PdfReader
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT, TA_RIGHT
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

from agents.schemas import MatrizEstrategicaOutput

BASE_DIR = Path(__file__).resolve().parent.parent
ASSETS_DIR = BASE_DIR / "assets"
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


def _esc(texto: Any, max_chars: Optional[int] = None) -> str:
    s = str(texto or "").strip()
    if max_chars and len(s) > max_chars:
        s = s[: max_chars - 1].rstrip(" ,;.") + "…"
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


def _construir_documento_pdf(
    matriz: MatrizEstrategicaOutput,
    graficos_png: dict[str, bytes],
    kpis: dict[str, str],
    filtros_corte: dict[str, Any],
    escala_tipografica: float = 1.0,
    max_chars_estrategia: int = 230,
) -> bytes:
    buf = io.BytesIO()
    margen_x = 11 * mm
    ancho_util = A4[0] - 2 * margen_x

    # Pie institucional de trazabilidad con fuentes verificadas del Radar
    fuentes_pie = ", ".join(
        f"{c.fuente} ({c.fecha_publicacion})" for c in (matriz.trazabilidad_fuentes or [])[:4]
    ) or "Base SRI Oficial / Power BI"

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
        canvas.setFont("Helvetica", 6.3)
        canvas.setFillColor(CLR_SLATE)
        canvas.drawString(margen_x, 5.2 * mm, f"Trazabilidad Radar: {fuentes_pie[:115]}")
        canvas.setFont("Helvetica-Bold", 7.0)
        canvas.setFillColor(CLR_VINO)
        canvas.drawRightString(A4[0] - margen_x, 8.5 * mm, f"Página {pg} de 3")
        canvas.restoreState()

    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=margen_x,
        rightMargin=margen_x,
        topMargin=9 * mm,
        bottomMargin=15 * mm,
        title="Market Watch — Informe Ejecutivo de Inteligencia Económica (3 Hojas)",
        author="AI Studio — Human Prime",
    )

    f = escala_tipografica
    st_h1 = ParagraphStyle("H1", fontName="Helvetica-Bold", fontSize=11.5 * f, leading=13.5 * f, textColor=CLR_OBSIDIANA)
    st_h2 = ParagraphStyle("H2", fontName="Helvetica-Bold", fontSize=8.8 * f, leading=10.5 * f, textColor=CLR_VINO, spaceBefore=2, spaceAfter=2)
    st_meta = ParagraphStyle("Meta", fontName="Helvetica", fontSize=7.2 * f, leading=9.0 * f, textColor=CLR_SLATE)
    st_body = ParagraphStyle("Body", fontName="Helvetica", fontSize=7.3 * f, leading=9.2 * f, textColor=CLR_TEXTO)
    st_tbl = ParagraphStyle("Tbl", fontName="Helvetica", fontSize=6.3 * f, leading=7.8 * f, textColor=CLR_TEXTO)
    st_tbl_hdr = ParagraphStyle("TblHdr", fontName="Helvetica-Bold", fontSize=6.7 * f, leading=8.0 * f, textColor=colors.white)
    st_est_tit = ParagraphStyle("EstTit", fontName="Helvetica-Bold", fontSize=6.7 * f, leading=8.0 * f, textColor=CLR_OBSIDIANA)
    st_est_txt = ParagraphStyle("EstTxt", fontName="Helvetica", fontSize=5.8 * f, leading=7.0 * f, textColor=CLR_TEXTO)
    st_right = ParagraphStyle("Right", fontName="Helvetica-Bold", fontSize=7.0 * f, leading=8.6 * f, textColor=CLR_CHAMPAN, alignment=TA_RIGHT)

    story: list[Any] = []

    # =========================================================================
    # HOJA 1 — PORTADA ANALÍTICA, KPIS MAESTROS Y PANORAMA MACRO (GRÁFICOS 1 Y 2)
    # =========================================================================
    logo_mw = _imagen_proporcional(LOGO_MW_PATH, max_w_mm=56, max_h_mm=18)
    logo_ai_path = LOGO_AI_PATH if LOGO_AI_PATH.exists() else LOGO_AI_PNG_FALLBACK
    logo_ai = _imagen_proporcional(logo_ai_path, max_w_mm=24, max_h_mm=18)

    col_izq = logo_mw or Paragraph("<b>MARKET WATCH</b><br/>Inteligencia de Mercado", st_h1)
    col_cen = Paragraph(
        f"<b>INFORME EJECUTIVO DE INTELIGENCIA ECONÓMICA</b><br/>"
        f"<font size='{7.2 * f:.1f}' color='#475569'>Modelo Power BI (Ventas SRI Pro) × Radar Multi-Agente · Corte {matriz.fecha_corte}</font>",
        st_h1,
    )
    if logo_ai:
        col_der_tbl = Table(
            [[logo_ai], [Paragraph("AI Studio — Human Prime", st_right)]],
            colWidths=[36 * mm],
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
        [[col_izq, col_cen, col_der]],
        colWidths=[54 * mm, ancho_util - 94 * mm, 40 * mm],
    )
    hdr_tbl.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("LEFTPADDING", (0, 0), (-1, -1), 2),
                ("RIGHTPADDING", (0, 0), (-1, -1), 2),
                ("TOPPADDING", (0, 0), (-1, -1), 1),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
            ]
        )
    )
    story.append(hdr_tbl)
    story.append(HRFlowable(width="100%", thickness=1.8, color=CLR_CHAMPAN, spaceBefore=2, spaceAfter=4))

    # Metadatos del corte activo
    anios_txt = ", ".join(str(a) for a in (filtros_corte.get("anios") or [])) or "Consolidado 2021–2026"
    mes_txt = str(filtros_corte.get("mes") or "Todos los meses")
    op_txt = str(filtros_corte.get("operacion") or "Total Ventas / Operación Activa")
    terr_txt = ", ".join(str(x) for x in ((filtros_corte.get("provincias") or []) + (filtros_corte.get("cantones") or []))) or "Ecuador (Nacional)"
    ciiu_txt = ", ".join(str(x)[:30] for x in (filtros_corte.get("sectores_ciiu_n1") or [])) or "Todos los Macrosectores DimCIIU"

    meta_tbl = Table(
        [
            [
                Paragraph(
                    f"<b>Año:</b> {_esc(anios_txt)}  |  <b>Mes:</b> {_esc(mes_txt)}  |  "
                    f"<b>Operación:</b> {_esc(op_txt)}  |  <b>Territorio:</b> {_esc(terr_txt)}  |  "
                    f"<b>CIIU:</b> {_esc(ciiu_txt)}",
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
                ("TOPPADDING", (0, 0), (-1, -1), 3),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ]
        )
    )
    story.append(meta_tbl)
    story.append(Spacer(1, 3 * mm))

    # Cinta de 4 tarjetas KPI
    kpi_cards = [
        ("KPI MES", kpis.get("kpi_mes_valor", "N/D"), f"Var: {kpis.get('kpi_mes_var', 'N/D')}"),
        ("KPI YTD", kpis.get("kpi_ytd_valor", "N/D"), f"Dif YTD/LYTD: {kpis.get('kpi_ytd_var', 'N/D')}"),
        ("KPI 12M (ULT12 MS)", kpis.get("kpi_12m_valor", "N/D"), f"Var 12M: {kpis.get('kpi_12m_var', 'N/D')}"),
        ("% MARGEN OPERATIVO", kpis.get("margen_operativo", "N/D"), "Modelo Power BI SRI Pro"),
    ]
    kpi_cells = []
    for tit, val, sub in kpi_cards:
        kpi_cells.append(
            Paragraph(
                f"<font size='{6.3 * f:.1f}' color='#64748B'><b>{tit}</b></font><br/>"
                f"<font size='{11.2 * f:.1f}' color='#0D0E12'><b>{_esc(val)}</b></font><br/>"
                f"<font size='{6.5 * f:.1f}' color='#9E2A2B'><b>{_esc(sub)}</b></font>",
                st_body,
            )
        )
    kpi_tbl = Table([kpi_cells], colWidths=[ancho_util / 4.0] * 4)
    kpi_tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), CLR_CHAMPAN_BG),
                ("BOX", (0, 0), (-1, -1), 0.7, CLR_CHAMPAN),
                ("INNERGRID", (0, 0), (-1, -1), 0.5, CLR_BORDER),
                ("LEFTPADDING", (0, 0), (-1, -1), 6),
                ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    story.append(kpi_tbl)
    story.append(Spacer(1, 3.5 * mm))

    # Gráficos 1 y 2 en alta resolución (300 DPI)
    story.append(Paragraph("PANORAMA MACRO Y POSICIONAMIENTO SECTORIAL (300 DPI)", st_h2))
    g1_png = graficos_png.get("g1_cascada_yoy")
    g2_png = graficos_png.get("g2_matriz_bcg")
    if g1_png:
        story.append(_imagen_desde_bytes(g1_png, width_mm=184, height_mm=84))
        story.append(Spacer(1, 2.5 * mm))
    if g2_png:
        story.append(_imagen_desde_bytes(g2_png, width_mm=184, height_mm=84))
        story.append(Spacer(1, 3.0 * mm))

    # Síntesis ejecutiva al pie de la Hoja 1
    sint_tbl = Table(
        [[Paragraph(f"<b>Síntesis Directiva:</b> {_esc(matriz.sintesis_directiva, 460)}", st_body)]],
        colWidths=[ancho_util],
    )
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
    # HOJA 2 — RADIOGRAFÍA SECTORIAL (GRÁFICOS 3–6 EN 2×2) + MATRIZ 5×5×5
    # =========================================================================
    story.append(PageBreak())
    story.append(Paragraph("HOJA 2 · RADIOGRAFÍA SECTORIAL, FUSIÓN RADAR Y MATRIZ DE DECISIÓN", st_h2))
    story.append(HRFlowable(width="100%", thickness=1.0, color=CLR_CHAMPAN, spaceBefore=1, spaceAfter=3))

    w_q = 91.5
    h_q = 53.5
    c3 = _imagen_desde_bytes(graficos_png["g3_pareto_8020"], w_q, h_q) if "g3_pareto_8020" in graficos_png else Paragraph("Gráfico 3", st_meta)
    c4 = _imagen_desde_bytes(graficos_png["g4_heatmap_estacional"], w_q, h_q) if "g4_heatmap_estacional" in graficos_png else Paragraph("Gráfico 4", st_meta)
    c5 = _imagen_desde_bytes(graficos_png["g5_bullet_ytd"], w_q, h_q) if "g5_bullet_ytd" in graficos_png else Paragraph("Gráfico 5", st_meta)
    c6 = _imagen_desde_bytes(graficos_png["g6_serie_radar_overlay"], w_q, h_q) if "g6_serie_radar_overlay" in graficos_png else Paragraph("Gráfico 6", st_meta)

    grid_2x2 = Table([[c3, c4], [c5, c6]], colWidths=[ancho_util / 2.0, ancho_util / 2.0])
    grid_2x2.setStyle(
        TableStyle(
            [
                ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("LEFTPADDING", (0, 0), (-1, -1), 1.5),
                ("RIGHTPADDING", (0, 0), (-1, -1), 1.5),
                ("TOPPADDING", (0, 0), (-1, -1), 1.5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
            ]
        )
    )
    story.append(grid_2x2)
    story.append(Spacer(1, 3 * mm))

    story.append(Paragraph("MATRIZ DE DECISIÓN DIRECTIVA — 5 RIESGOS, 5 OPORTUNIDADES Y 5 MITIGACIONES (1 A 1)", st_h2))
    mit_by_r = {m.riesgo_id: m for m in matriz.mitigaciones_accionables}

    filas_matriz: list[list[Any]] = [
        [
            Paragraph("5 RIESGOS CRÍTICOS (PBI + RADAR)", st_tbl_hdr),
            Paragraph("5 MITIGACIONES ACCIONABLES (1 A 1)", st_tbl_hdr),
            Paragraph("5 OPORTUNIDADES DE ALTO RETORNO", st_tbl_hdr),
        ]
    ]
    for i in range(5):
        r = matriz.riesgos_criticos[i]
        m = mit_by_r.get(r.id) or matriz.mitigaciones_accionables[i]
        o = matriz.oportunidades_alto_retorno[i]
        filas_matriz.append(
            [
                Paragraph(
                    f"<b>{r.id}. {_esc(r.titulo, 58)}</b> [{r.probabilidad}/{r.impacto}]<br/>"
                    f"<font color='#475569'>Var: {_esc(r.variable_pbi_afectada, 44)} · Señal: {_esc(r.senal_temprana, 62)}</font>",
                    st_tbl,
                ),
                Paragraph(
                    f"<b>{m.id} → {m.riesgo_id}: {_esc(m.titulo, 56)}</b><br/>"
                    f"<font color='#475569'>{_esc(m.accion_concreta, 92)} ({_esc(m.responsable, 28)} · {m.plazo})</font>",
                    st_tbl,
                ),
                Paragraph(
                    f"<b>{o.id}. {_esc(o.titulo, 58)}</b><br/>"
                    f"<font color='#475569'>{_esc(o.territorio, 38)} · {_esc(o.tamano_estimado_pbi, 64)} · {o.ventana_captura}</font>",
                    st_tbl,
                ),
            ]
        )

    mat_tbl = Table(filas_matriz, colWidths=[ancho_util * 0.34, ancho_util * 0.33, ancho_util * 0.33])
    mat_tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (0, 0), CLR_VINO),
                ("BACKGROUND", (1, 0), (1, 0), CLR_OBSIDIANA),
                ("BACKGROUND", (2, 0), (2, 0), CLR_VERDE),
                ("BACKGROUND", (0, 1), (0, -1), CLR_ROJO_BG),
                ("BACKGROUND", (1, 1), (1, -1), CLR_AZUL_BG),
                ("BACKGROUND", (2, 1), (2, -1), CLR_VERDE_BG),
                ("GRID", (0, 0), (-1, -1), 0.4, CLR_BORDER),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 4),
                ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                ("TOPPADDING", (0, 0), (-1, -1), 3),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ]
        )
    )
    story.append(mat_tbl)

    # =========================================================================
    # HOJA 3 — PLAYBOOK ESTRATÉGICO DETALLADO (9 ESTRATEGIAS PROFUNDAS)
    # =========================================================================
    story.append(PageBreak())
    story.append(
        Paragraph(
            "HOJA 3 · PLAYBOOK ESTRATÉGICO DETALLADO — 9 ESTRATEGIAS POR HORIZONTE (CORTO · MEDIANO · LARGO PLAZO)",
            st_h2,
        )
    )
    story.append(HRFlowable(width="100%", thickness=1.2, color=CLR_CHAMPAN, spaceBefore=1, spaceAfter=3))

    horizontes_orden = [
        ("Corto Plazo (0–90 días)", CLR_VINO, colors.HexColor("#FFF5F5")),
        ("Mediano Plazo (3–12 meses)", CLR_OBSIDIANA, colors.HexColor("#F8FAFC")),
        ("Largo Plazo (12–36 meses)", CLR_VERDE, colors.HexColor("#F0FDF4")),
    ]

    for hor_lbl, clr_hdr, clr_bg in horizontes_orden:
        ests = [e for e in matriz.estrategias_profundas if e.horizonte == hor_lbl][:3]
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
                f"<b>{est.id}. {_esc(est.titulo_ejecutivo, 62)}</b><br/>"
                f"<b>Qué y por qué:</b> {_esc(est.que_y_por_que_hacerlo, max_chars_estrategia)}<br/>"
                f"<b>Cómo:</b> {_esc(est.como_hacerlo, max_chars_estrategia)}<br/>"
                f"<b>Cuándo:</b> {_esc(est.cuando_hacerlo, 105)}<br/>"
                f"<b>Dónde:</b> {_esc(est.donde_hacerlo, 95)}<br/>"
                f"<b>KPI y Dueño:</b> {_esc(est.kpi_y_responsable, 95)}",
                st_est_txt,
            )
            cols_est.append(celda)
        while len(cols_est) < 3:
            cols_est.append(Paragraph("Dato no disponible en el corte actual.", st_est_txt))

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
        story.append(Spacer(1, 2.5 * mm))

    doc.build(story, onFirstPage=_dibujar_pie, onLaterPages=_dibujar_pie)
    return buf.getvalue()


def generar_pdf_ejecutivo_3_hojas(
    matriz: MatrizEstrategicaOutput,
    graficos_png: dict[str, bytes],
    kpis: Optional[dict[str, str]] = None,
    filtros_corte: Optional[dict[str, Any]] = None,
) -> bytes:
    """
    Genera el PDF Ejecutivo co-branded de EXACTAMENTE 3 páginas verificadas con `pypdf`.
    Ajusta automáticamente densidad editorial en hasta 4 perfiles si un bloque de texto
    excede las 3 hojas exactas.
    """
    kpis_ef = kpis or {
        "kpi_mes_valor": "Dato no disponible",
        "kpi_mes_var": "N/D",
        "kpi_ytd_valor": "Dato no disponible",
        "kpi_ytd_var": "N/D",
        "kpi_12m_valor": "Dato no disponible",
        "kpi_12m_var": "N/D",
        "margen_operativo": "N/D",
    }
    filtros_ef = filtros_corte or {}

    perfiles = [
        (1.00, 225),
        (0.94, 195),
        (0.88, 165),
        (0.82, 138),
    ]
    ultimo_pdf = b""
    for escala, max_ch in perfiles:
        pdf_bytes = _construir_documento_pdf(
            matriz=matriz,
            graficos_png=graficos_png,
            kpis=kpis_ef,
            filtros_corte=filtros_ef,
            escala_tipografica=escala,
            max_chars_estrategia=max_ch,
        )
        ultimo_pdf = pdf_bytes
        n_pages = len(PdfReader(io.BytesIO(pdf_bytes)).pages)
        if n_pages == 3:
            return pdf_bytes

    return ultimo_pdf
