"""
Suite de certificación Fase 2 — Market Watch AI Voice (Multi-Agente + 6 Gráficos Élite + PDF 4 Hojas).

Verifica:
  (a) Validación estricta de esquemas Pydantic JSON de los 4 agentes (descarte de ruido < 7.0 y medios extranjeros irrelevantes).
  (b) Renderizado sin errores de los 6 gráficos directivos Plotly (sin RUCs, headroom anti-colisión, leyenda honesta) + PNG 300 DPI.
  (c) Generación de PDF ejecutivo co-branded de EXACTAMENTE 4 páginas verificadas con `pypdf`, cero `...` y cero etiquetas duplicadas.
  (d) Biblioteca >= 200 prompts reales, logos co-branded y arranque/compilación limpia de `05_app_marketwatch.py`.
"""

from __future__ import annotations

import ast
import io
import json
import py_compile
import re
from pathlib import Path

import pandas as pd
import pytest
from pypdf import PdfReader

from agents.orchestrator import cargar_estado_radar, ejecutar_pipeline_completo
from agents.pbi_schema import (
    PAGINAS_VISIBLES_PBI,
    calcular_query_hash,
    detectar_unidad_metrica,
    extraer_filtros_desde_consulta,
)
from agents.schemas import (
    FusionEvidenciaOutput,
    MatrizEstrategicaOutput,
    RadarRawOutput,
    RadarTamizadoOutput,
)
from reports.pdf_generator_elite import (
    generar_pdf_ejecutivo_4_hojas,
    generar_y_guardar_pdf_ejecutivo,
)
from visuals.elite_charts import (
    construir_6_graficos_elite,
    exportar_6_graficos_png_300dpi,
    limpiar_nombre_empresa,
)

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def resultado_pipeline_tmp(tmp_path_factory: pytest.TempPathFactory) -> dict:
    """Ejecuta el pipeline completo de 4 agentes en carpeta aislada con eventos controlados + ruido."""
    radar_dir = tmp_path_factory.mktemp("radar_test")
    eventos_prueba = [
        {
            "id": "TST-001",
            "fecha": "2026-12-10",
            "fuente": "Forbes Ecuador",
            "url": "https://www.forbes.com.ec/economia/exportaciones-ecuador-ue-2026",
            "titular": "Exportaciones de Ecuador a la Unión Europea superan USD 5.642 millones en 2026",
            "resumen_factual": "Las exportaciones no petroleras de Ecuador, lideradas por camarón, banano y cacao en Guayas y El Oro, impulsan la balanza comercial según cifras oficiales.",
            "macrosectores_relacionados": ["Agricultura, Ganadería, Silvicultura Y Pesca."],
            "categoria_macro": "Agroindustria y Exportaciones",
        },
        {
            "id": "TST-002",
            "fecha": "2026-12-12",
            "fuente": "Primicias",
            "url": "https://www.primicias.ec/economia/sri-ventas-comercio-ecuador-2026/",
            "titular": "Recaudación del SRI y ventas nacionales reflejan mayor dinamismo en Quito y Guayaquil",
            "resumen_factual": "El Servicio de Rentas Internas reportó crecimiento en ventas de comercio al por mayor y manufactura con mayor participación de sociedades en Pichincha y Guayas.",
            "macrosectores_relacionados": [
                "Comercio Al Por Mayor Y Al Por Menor; Reparación De Vehículos Automotores Y Motocicletas."
            ],
            "categoria_macro": "Consumo Masivo y Comercio",
        },
        {
            "id": "TST-003",
            "fecha": "2026-12-14",
            "fuente": "El Universo",
            "url": "https://www.eluniverso.com/noticias/economia/estiaje-energia-industria-ecuador/",
            "titular": "Estiaje en centrales hidroeléctricas presiona costos eléctricos de industrias manufactureras en Ecuador",
            "resumen_factual": "El estiaje obliga a plantas industriales y empresas de construcción en Cuenca, Quito y Guayaquil a cubrir mayor generación térmica elevando costos operativos y afectando margen.",
            "macrosectores_relacionados": ["Industrias Manufactureras."],
            "categoria_macro": "Energía y Estiaje",
        },
        {
            "id": "TST-RUIDO",
            "fecha": "2026-12-15",
            "fuente": "Revista Farándula",
            "url": "https://ejemplo.ec/espectaculo/concurso-belleza-futbol",
            "titular": "Farándula y campeonato de fútbol animan el espectáculo del fin de semana",
            "resumen_factual": "Nota ligera de espectáculo, chisme y concurso de belleza sin impacto económico ni financiero.",
            "macrosectores_relacionados": ["Artes, Entretenimiento Y Recreación."],
            "categoria_macro": "Entretenimiento",
        },
        {
            "id": "TST-EXTRANJERO",
            "fecha": "2026-12-15",
            "fuente": "New Haven Register",
            "url": "https://www.nhregister.com/news/article/ecuador-local-note-12345.php",
            "titular": "Nota local extranjera sobre precios minoristas y tasas en Ecuador y comercio",
            "resumen_factual": "Artículo de medio local extranjero sin relevancia económica formal para el análisis empresarial de Ecuador.",
            "macrosectores_relacionados": [
                "Comercio Al Por Mayor Y Al Por Menor; Reparación De Vehículos Automotores Y Motocicletas."
            ],
            "categoria_macro": "Consumo Masivo y Comercio",
        },
    ]
    df_pbi_muestra = pd.DataFrame(
        [
            {
                "Nivel1_Descripcion": "Comercio Al Por Mayor Y Al Por Menor; Reparación De Vehículos Automotores Y Motocicletas.",
                "Total_Ventas": 98500000000.0,
                "Variacion%Ult12": 4.8,
                "% Margen Operativo": 16.4,
            },
            {
                "Nivel1_Descripcion": "Industrias Manufactureras.",
                "Total_Ventas": 39200000000.0,
                "Variacion%Ult12": -1.6,
                "% Margen Operativo": 19.2,
            },
            {
                "Nivel1_Descripcion": "Agricultura, Ganadería, Silvicultura Y Pesca.",
                "Total_Ventas": 24100000000.0,
                "Variacion%Ult12": 7.5,
                "% Margen Operativo": 22.1,
            },
            {
                "Nivel1_Descripcion": "Construcción.",
                "Total_Ventas": 11400000000.0,
                "Variacion%Ult12": -2.4,
                "% Margen Operativo": 13.8,
            },
            {
                "Nivel1_Descripcion": "Transporte Y Almacenamiento.",
                "Total_Ventas": 9800000000.0,
                "Variacion%Ult12": 3.1,
                "% Margen Operativo": 18.5,
            },
            {
                "Nivel1_Descripcion": "Actividades Financieras Y De Seguros.",
                "Total_Ventas": 8900000000.0,
                "Variacion%Ult12": 5.4,
                "% Margen Operativo": 28.0,
            },
        ]
    )
    res = ejecutar_pipeline_completo(
        force_radar=True,
        df_pbi=df_pbi_muestra,
        filtros_corte={"anios": [2025, 2026], "operacion": "Total Ventas", "provincias": ["Pichincha", "Guayas"]},
        usar_llm=False,
        radar_dir=radar_dir,
        eventos_inyectados=eventos_prueba,
    )
    res["df_pbi_muestra"] = df_pbi_muestra
    res["radar_dir"] = radar_dir
    return res


def test_a_esquemas_4_agentes_y_separacion_probatoria(resultado_pipeline_tmp: dict) -> None:
    """(a) Valida esquemas JSON Pydantic de los 4 agentes, filtro >=7.0, 5x5x5 y 9 estrategias."""
    raw: RadarRawOutput = resultado_pipeline_tmp["radar_raw"]
    tam: RadarTamizadoOutput = resultado_pipeline_tmp["radar_tamizado"]
    fus: FusionEvidenciaOutput = resultado_pipeline_tmp["fusion_evidencia"]
    mat: MatrizEstrategicaOutput = resultado_pipeline_tmp["matriz_estrategica"]

    assert len(raw.eventos) == 5
    # El ruido de farándula y medios locales extranjeros irrelevantes DEBEN ser descartados
    ids_aprob = {e.id for e in tam.eventos_aprobados}
    assert "TST-RUIDO" not in ids_aprob
    assert "TST-EXTRANJERO" not in ids_aprob
    assert all("new haven" not in e.fuente.lower() for e in tam.eventos_aprobados)
    assert tam.total_descartados >= 2
    assert all(e.score_relevancia >= 7.0 for e in tam.eventos_aprobados)

    # Separación probatoria estricta en Fusión
    assert len(fus.hallazgos) >= 3
    for h in fus.hallazgos:
        assert h.dato_duro_pbi.startswith("[DATO DURO PBI/SRI]")
        assert h.contexto_radar_verificado.startswith("[CONTEXTO RADAR VERIFICADO]")
        assert len(h.citas_radar) >= 1
        assert h.citas_radar[0].url.startswith("http")

    # Cardinalidades exactas McKinsey + Ponderaciones cuantitativas (suma == 100.0%)
    assert len(mat.riesgos_criticos) == 5
    assert len(mat.oportunidades_alto_retorno) == 5
    assert len(mat.mitigaciones_accionables) == 5
    assert {r.id for r in mat.riesgos_criticos} == {m.riesgo_id for m in mat.mitigaciones_accionables}
    assert len(mat.estrategias_profundas) == 9

    for cat_items in (
        mat.riesgos_criticos,
        mat.oportunidades_alto_retorno,
        mat.mitigaciones_accionables,
        mat.estrategias_profundas,
    ):
        assert abs(sum(x.peso_pct for x in cat_items) - 100.0) <= 0.05
        assert [x.ranking_importancia for x in cat_items] == list(range(1, len(cat_items) + 1))
        scores = [x.score_ponderado for x in cat_items]
        assert scores == sorted(scores, reverse=True), f"Listado no ordenado de mayor a menor score: {scores}"
        for x in cat_items:
            esperado = round(x.impacto_1_10 * 0.6 + x.urgencia_o_probabilidad_1_10 * 0.4, 2)
            assert x.score_ponderado == esperado
            esperado_prio = "CRÍTICO" if esperado >= 8.0 else ("ALTO" if esperado >= 6.5 else "MEDIO")
            assert x.nivel_prioridad == esperado_prio

    # Conclusiones y Recomendaciones extensas (>= 1,500 caracteres c/u, sustentadas y sin etiquetas duplicadas)
    assert len(mat.conclusiones_ejecutivas_extensas) >= 1500
    assert len(mat.recomendaciones_directivas_extensas) >= 1500
    assert "[DATO DURO PBI/SRI]" in mat.conclusiones_ejecutivas_extensas
    assert "[CONTEXTO RADAR VERIFICADO]" in mat.conclusiones_ejecutivas_extensas
    assert "[DATO DURO PBI/SRI]" in mat.recomendaciones_directivas_extensas
    for bloque_txt in (mat.conclusiones_ejecutivas_extensas, mat.recomendaciones_directivas_extensas):
        assert "[CONTEXTO RADAR VERIFICADO] [CONTEXTO RADAR VERIFICADO]" not in bloque_txt
        assert "[DATO DURO PBI/SRI] [DATO DURO PBI/SRI]" not in bloque_txt

    for est in mat.estrategias_profundas:
        assert len(est.que_y_por_que_hacerlo) >= 80
        assert len(est.como_hacerlo) >= 80
        assert len(est.cuando_hacerlo) >= 40
        assert len(est.donde_hacerlo) >= 25
        assert len(est.kpi_y_responsable) >= 25

    # Carga rápida desde disco vía cargar_estado_radar
    cargado = cargar_estado_radar(resultado_pipeline_tmp["radar_dir"])
    assert cargado["disponible"] is True


def test_b_seis_graficos_elite_y_exportacion_300dpi(resultado_pipeline_tmp: dict) -> None:
    """(b) Verifica 6 gráficos directivos (height>=480, cero solapamientos, Top 8 + Otros, 300 DPI)."""
    pack = construir_6_graficos_elite(
        df_pbi=resultado_pipeline_tmp["df_pbi_muestra"],
        radar_tamizado=resultado_pipeline_tmp["radar_tamizado"],
    )
    figs = pack["figuras"]
    expected_keys = {
        "g1_cascada_yoy",
        "g2_pareto_8020",
        "g3_brecha_promedio",
        "g4_matriz_bcg",
        "g5_heatmap_ytd",
        "g6_serie_radar_overlay",
    }
    assert set(figs.keys()) == expected_keys
    for k, fig in figs.items():
        assert len(fig.data) >= 1, f"Gráfico {k} sin trazas."
        assert fig.layout.height >= 480, f"Gráfico {k} con altura < 480."

    # Leyenda horizontal ARRIBA del área de trazado en Brecha % vs. Promedio
    fig3 = figs["g3_brecha_promedio"]
    assert fig3.layout.showlegend is True
    assert fig3.layout.legend.orientation == "h"
    assert float(fig3.layout.legend.y) >= 1.05

    # Prueba dinámica de corte por empresa con RUCs de 13 dígitos (> 8 empresas -> Top 8 + 'Otros (resto)', sin RUCs)
    assert limpiar_nombre_empresa("1790016919001 - HIDALGO E HIDALGO S.A.") == "Hidalgo e Hidalgo S.A."
    assert limpiar_nombre_empresa("0992710023001: ETINAR S.A.") == "Etinar S.A."

    nombres_con_ruc = [
        "1790016919001 - HIDALGO E HIDALGO S.A.",
        "1792154032001 - CHINA RAILWAY NO.9 GROUP",
        "0991234567001 - RIPCONCIV CONSTRUCCIONES",
        "0992710023001 - ETINAR S.A.",
        "1790001122001 - CORPORACION FAVORITA C.A.",
        "0990002233001 - INDUSTRIAL PESQUERA SANTA PRISCILA S.A.",
        "1790003344001 - PRONACA PROCESADORA NACIONAL",
        "0990004455001 - TIENDAS INDUSTRIALES ASOCIADAS TIA S.A.",
        "1790005566001 - CONECEL S.A.",
        "0990006677001 - HOLCIM ECUADOR S.A.",
        "1790007788001 - UNACEM ECUADOR S.A.",
        "0990008899001 - DISTRIBUIDORA FARMACEUTICA ECUATORIANA",
    ]
    df_emp = pd.DataFrame(
        [
            {"RUC_NombreEmpresa": nom, "Total Ventas Reales": (15 - i) * 2_500_000.0}
            for i, nom in enumerate(nombres_con_ruc, start=1)
        ]
    )
    pack_emp = construir_6_graficos_elite(df_pbi=df_emp, radar_tamizado=resultado_pipeline_tmp["radar_tamizado"])
    assert set(pack_emp["figuras"].keys()) == expected_keys
    fig1_emp = pack_emp["figuras"]["g1_cascada_yoy"]
    fig2_emp = pack_emp["figuras"]["g2_pareto_8020"]
    fig3_emp = pack_emp["figuras"]["g3_brecha_promedio"]
    fig4_emp = pack_emp["figuras"]["g4_matriz_bcg"]
    fig5_emp = pack_emp["figuras"]["g5_heatmap_ytd"]

    assert fig1_emp.layout.showlegend is False
    # Headroom anti-colisión en G1 (eje X horizontal) y G2 (eje Y primario)
    assert fig1_emp.layout.xaxis.range is not None and float(fig1_emp.layout.xaxis.range[1]) > 0
    assert fig2_emp.layout.yaxis.range is not None and float(fig2_emp.layout.yaxis.range[1]) > 0

    # Cero RUCs visibles en las etiquetas de G1..G5
    patron_ruc = re.compile(r"^\d{10,13}")
    etiquetas_graficos = (
        list(fig1_emp.data[0].y)
        + list(fig2_emp.data[0].x)
        + [lbl for tr in fig3_emp.data for lbl in (tr.x or [])]
        + [str(lbl) for lbl in (fig4_emp.data[0].text or [])]
        + list(fig5_emp.data[0].x)
    )
    assert not any(patron_ruc.search(str(lbl)) for lbl in etiquetas_graficos), (
        f"Se filtró un RUC en etiquetas de gráficos: {etiquetas_graficos}"
    )

    # Leyenda honesta en G5 cuando no hay LYTD/Pronóstico por empresa
    nombres_trazas_g5 = [str(tr.name) for tr in fig5_emp.data]
    assert "Promedio del Corte" in nombres_trazas_g5, f"G5 debe etiquetar 'Promedio del Corte': {nombres_trazas_g5}"

    x_pareto = list(fig2_emp.data[0].x)
    assert any("Otros" in str(lbl) for lbl in x_pareto), f"Falta 'Otros (resto)' en Pareto > 8: {x_pareto}"

    pngs = exportar_6_graficos_png_300dpi(figs, width=960, height=520, scale=3.0)
    assert set(pngs.keys()) == expected_keys
    for k, raw_png in pngs.items():
        assert raw_png.startswith(b"\x89PNG"), f"Exportación PNG 300 DPI inválida en {k}."
        assert len(raw_png) > 15_000, f"PNG demasiado pequeño en {k}."


def test_c_pdf_ejecutivo_exactamente_4_paginas_pypdf(resultado_pipeline_tmp: dict) -> None:
    """(c) Verifica generación de PDF ejecutivo co-branded de EXACTAMENTE 4 páginas sin `...` ni tags duplicados."""
    pack = construir_6_graficos_elite(
        df_pbi=resultado_pipeline_tmp["df_pbi_muestra"],
        radar_tamizado=resultado_pipeline_tmp["radar_tamizado"],
    )
    pngs = exportar_6_graficos_png_300dpi(pack["figuras"], width=900, height=480, scale=3.0)
    pdf_bytes = generar_pdf_ejecutivo_4_hojas(
        matriz=resultado_pipeline_tmp["matriz_estrategica"],
        graficos_png=pngs,
        kpis=pack["kpis"],
        filtros_corte={"anios": [2025, 2026], "operacion": "Total Ventas", "provincias": ["Pichincha", "Guayas"]},
    )
    assert pdf_bytes.startswith(b"%PDF-")
    reader = PdfReader(io.BytesIO(pdf_bytes))
    assert len(reader.pages) == 4, f"El PDF debe tener exactamente 4 hojas, tiene {len(reader.pages)}."

    texto_p1 = reader.pages[0].extract_text() or ""
    texto_p2 = reader.pages[1].extract_text() or ""
    texto_p3 = reader.pages[2].extract_text() or ""
    texto_p4 = reader.pages[3].extract_text() or ""
    texto_total = "\n".join([texto_p1, texto_p2, texto_p3, texto_p4])

    assert "AI Studio" in texto_p1
    assert "INFORME EJECUTIVO DE INTELIGENCIA" in texto_p1.upper()
    assert "TABLA CONSOLIDADA" in texto_p2.upper()
    assert "CONCLUSIONES" in texto_p3.upper() and "RECOMENDACIONES" in texto_p3.upper()
    assert "Base SRI:" in texto_p3 and "Radar Económico:" in texto_p3
    assert "PLAYBOOK" in texto_p4.upper() and "Página 4 de 4" in texto_p4

    # Cero truncamientos '...' en tablas, conclusiones y playbook, y cero etiquetas crudas/duplicadas
    assert "..." not in texto_p2 and "…" not in texto_p2, "Se detectó truncamiento '...' en Hoja 2."
    assert "..." not in texto_p3 and "…" not in texto_p3, "Se detectó truncamiento '...' en Hoja 3."
    assert "..." not in texto_p4 and "…" not in texto_p4, "Se detectó truncamiento '...' en Hoja 4."
    assert "[CONTEXTO RADAR VERIFICADO]" not in texto_total
    assert "[DATO DURO PBI/SRI]" not in texto_total
    assert "New Haven Register" not in texto_total


def test_d_prompts_sectoriales_assets_y_arranque_limpio_app() -> None:
    """(d) Verifica >=200 prompts reales, ambos logos y compilación/sintaxis limpia de `05_app_marketwatch.py`."""
    prompts_path = ROOT / "data" / "prompts_sectoriales.json"
    assert prompts_path.exists()
    prompts = json.loads(prompts_path.read_text(encoding="utf-8"))
    assert len(prompts) >= 200, f"Se requieren >=200 prompts, encontrados {len(prompts)}."
    ventanas = {p["ventana_pbi"] for p in prompts}
    for pagina in PAGINAS_VISIBLES_PBI:
        assert pagina in ventanas, f"Falta página real '{pagina}' en prompts_sectoriales.json."

    assert (ROOT / "assets" / "logo_marketwatch.jpg").exists()
    assert (ROOT / "assets" / "logo_ai_studio.jpg").exists()

    # Compilación limpia de todos los módulos principales y verificación AST de integración en 05_app_marketwatch.py
    modulos = [
        ROOT / "03_conector_powerbi.py",
        ROOT / "04_motor_voz_gemini.py",
        ROOT / "05_app_marketwatch.py",
        ROOT / "06_exportador_informes.py",
        ROOT / "07_seguridad_blindaje.py",
    ]
    for m in modulos:
        py_compile.compile(str(m), doraise=True)

    src_app = (ROOT / "05_app_marketwatch.py").read_text(encoding="utf-8")
    tree = ast.parse(src_app)
    fn_names = {n.name for n in tree.body if isinstance(n, ast.FunctionDef)}
    assert "cargar_biblioteca_prompts" in fn_names
    assert "cargar_modulos_fase2" in fn_names
    assert "logo_marketwatch.jpg" in src_app
    assert "logo_ai_studio.jpg" in src_app
    assert "AI Studio — Human Prime" in src_app
    assert "Pure Impact" not in src_app
    assert "Escuchar Resumen Ejecutivo" in src_app
    assert "Generar / Descargar PDF Ejecutivo (4 Páginas)" in src_app
    assert "Generar PDF de esta Consulta (4 Páginas)" in src_app
    assert "consulta_activa" in src_app
    assert "pdf_query_hash" in src_app


def test_e_acoplamiento_reactivo_finanzas_seguros_pdf_4_paginas(resultado_pipeline_tmp: dict) -> None:
    """
    (e) Prueba end-to-end de acoplamiento reactivo: simula el prompt
    'Finanzas y Seguros vs. Promedio Nacional' (2 filas, métrica porcentual/pequeña),
    genera `exports/test_finanzas_seguros.pdf` y valida:
      - Exactamente 4 páginas en pypdf.
      - Texto literal de la consulta y mención de 'Finanzas y Seguros' en Hojas 1, 2, 3 y 4.
      - Ausencia total de '$-0.0', '$-0.1' y '114%'.
      - Varianza > 0 en G5 (heatmap) y G6 (serie temporal Ult12 Ms) — cero gráficos planos.
      - Cero truncamientos '...' en conclusiones, recomendaciones y estrategias.
    """
    import numpy as np

    pregunta = (
        "Compara la Variacion%Ult12 del sector Finanzas y Seguros frente al Promedio Nacional "
        "en Power BI Ventas SRI Pro y destaca brechas clave."
    )
    df_finanzas = pd.DataFrame(
        [
            {"Sector": "Actividades Financieras Y De Seguros.", "Variacion%Ult12": -0.021},
            {"Sector": "Promedio Nacional", "Variacion%Ult12": 0.048},
        ]
    )
    filtros = extraer_filtros_desde_consulta(pregunta, df_cruce=df_finanzas)
    unidad = detectar_unidad_metrica(df_finanzas, pregunta=pregunta)
    assert unidad == "PCT", f"Unidad esperada 'PCT', detectada '{unidad}'."
    assert filtros["macrosector"] == "Finanzas y Seguros"

    q_hash = calcular_query_hash(pregunta, filtros, df_finanzas)
    q_hash_otro = calcular_query_hash("Otra pregunta", filtros, df_finanzas)
    assert q_hash != q_hash_otro

    consulta_activa = {
        "origen": "Biblioteca de Prompts (#PRM-118)",
        "pregunta_exacta": pregunta,
        "filtros_detectados": filtros,
        "df_cruce": df_finanzas,
        "unidad_metrica": unidad,
        "respuesta_copiloto": (
            "En el corte activo de Power BI, Finanzas y Seguros registra una variación Ult12 Ms de -2.1% "
            "frente al Promedio Nacional de +4.8%, evidenciando una brecha de -6.9 pp que exige focalizar "
            "rentabilidad en Intermediación Monetaria y Seguros Generales."
        ),
        "query_hash": q_hash,
    }

    pdf_out = ROOT / "exports" / "test_finanzas_seguros.pdf"
    res = generar_y_guardar_pdf_ejecutivo(
        df_pbi=df_finanzas,
        filtros_corte=filtros,
        radar_dir=resultado_pipeline_tmp["radar_dir"],
        output_path=pdf_out,
        consulta_activa=consulta_activa,
        usar_llm_contexto=False,
    )
    assert pdf_out.exists()
    assert res["pages"] == 4
    assert res["size_bytes"] > 50_000

    # Validar anti-gráficos planos en G5 (Heatmap) y G6 (Serie Ult12 Ms) y G2 sin Pareto > 100%
    figs = res["pack_graficos"]["figuras"]
    g2_title = str(figs["g2_pareto_8020"].layout.title.text or "")
    assert "Benchmark" in g2_title, f"G2 debía cambiar a comparativa Benchmark, título: {g2_title}"

    z_g5 = np.asarray(figs["g5_heatmap_ytd"].data[0].z, dtype=float)
    assert float(np.var(z_g5)) > 0.0, f"G5 tiene varianza 0 (gráfico plano): {z_g5}"

    y_g6 = np.asarray(figs["g6_serie_radar_overlay"].data[0].y, dtype=float)
    assert float(np.var(y_g6)) > 0.0 and float(np.max(y_g6)) > 10.0, f"G6 plano en 0.0: {y_g6}"

    # Validar contenido exacto de las 4 páginas con pypdf
    reader = PdfReader(str(pdf_out))
    assert len(reader.pages) == 4
    textos = [(p.extract_text() or "") for p in reader.pages]
    texto_total = "\n".join(textos)

    # Pregunta literal en Hoja 1 y mención explícita de 'Finanzas y Seguros' en TODAS las 4 hojas
    assert "Compara la Variacion%Ult12 del sector Finanzas y Seguros" in textos[0]
    for idx_h, txt_h in enumerate(textos, start=1):
        assert "Finanzas y Seguros" in txt_h, f"Falta 'Finanzas y Seguros' en Hoja {idx_h}."

    # Prohibido '$-0.0', '$-0.1' y '114%'
    assert "$-0.0" not in texto_total
    assert "$-0.1" not in texto_total
    assert "114%" not in texto_total

    # Cero truncamientos '...' en Hoja 2, Hoja 3 y Hoja 4
    for idx_h in (2, 3, 4):
        assert "..." not in textos[idx_h - 1] and "…" not in textos[idx_h - 1], (
            f"Truncamiento '...' detectado en Hoja {idx_h} de test_finanzas_seguros.pdf."
        )

    # Validar ponderaciones al 100.0% en la matriz contextualizada
    mat_ctx: MatrizEstrategicaOutput = res["matriz_usada"]
    for grupo in (
        mat_ctx.riesgos_criticos,
        mat_ctx.oportunidades_alto_retorno,
        mat_ctx.mitigaciones_accionables,
        mat_ctx.estrategias_profundas,
    ):
        assert abs(sum(x.peso_pct for x in grupo) - 100.0) <= 0.05
