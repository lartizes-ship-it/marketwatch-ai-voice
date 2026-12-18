"""
Suite de certificación Fase 2 — Market Watch AI Voice (Multi-Agente + 6 Gráficos Élite + PDF 3 Hojas).

Verifica:
  (a) Validación estricta de esquemas Pydantic JSON de los 4 agentes (y descarte de ruido < 7.0).
  (b) Renderizado sin errores de los 6 gráficos directivos Plotly + exportación PNG 300 DPI (Kaleido).
  (c) Generación de PDF ejecutivo co-branded de EXACTAMENTE 3 páginas verificadas con `pypdf`.
  (d) Biblioteca >= 200 prompts reales, logos co-branded y arranque/compilación limpia de `05_app_marketwatch.py`.
"""

from __future__ import annotations

import ast
import io
import json
import py_compile
from pathlib import Path

import pandas as pd
import pytest
from pypdf import PdfReader

from agents.orchestrator import cargar_estado_radar, ejecutar_pipeline_completo
from agents.pbi_schema import PAGINAS_VISIBLES_PBI
from agents.schemas import (
    FusionEvidenciaOutput,
    MatrizEstrategicaOutput,
    RadarRawOutput,
    RadarTamizadoOutput,
)
from reports.pdf_generator_elite import generar_pdf_ejecutivo_3_hojas
from visuals.elite_charts import construir_6_graficos_elite, exportar_6_graficos_png_300dpi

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

    assert len(raw.eventos) == 4
    # El ruido de farándula DEBE ser descartado (< 7.0)
    ids_aprob = {e.id for e in tam.eventos_aprobados}
    assert "TST-RUIDO" not in ids_aprob
    assert tam.total_descartados >= 1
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

    # Conclusiones y Recomendaciones extensas (>= 1,500 caracteres c/u y sustentadas)
    assert len(mat.conclusiones_ejecutivas_extensas) >= 1500
    assert len(mat.recomendaciones_directivas_extensas) >= 1500
    assert "[DATO DURO PBI/SRI]" in mat.conclusiones_ejecutivas_extensas
    assert "[CONTEXTO RADAR VERIFICADO]" in mat.conclusiones_ejecutivas_extensas
    assert "[DATO DURO PBI/SRI]" in mat.recomendaciones_directivas_extensas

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

    # Prueba dinámica de corte por empresa (> 8 empresas -> Top 8 + 'Otros (resto)' y g1 sin leyenda redundante)
    df_emp = pd.DataFrame(
        [
            {"RUC_NombreEmpresa": f"EMPRESA CORPORATIVA ECUADOR S.A. #{i:02d}", "Total Ventas Reales": (15 - i) * 2_500_000.0}
            for i in range(1, 13)
        ]
    )
    pack_emp = construir_6_graficos_elite(df_pbi=df_emp, radar_tamizado=resultado_pipeline_tmp["radar_tamizado"])
    assert set(pack_emp["figuras"].keys()) == expected_keys
    assert pack_emp["figuras"]["g1_cascada_yoy"].layout.showlegend is False
    x_pareto = list(pack_emp["figuras"]["g2_pareto_8020"].data[0].x)
    assert any("Otros" in str(lbl) for lbl in x_pareto), f"Falta 'Otros (resto)' en Pareto > 8: {x_pareto}"

    pngs = exportar_6_graficos_png_300dpi(figs, width=960, height=520, scale=3.0)
    assert set(pngs.keys()) == expected_keys
    for k, raw_png in pngs.items():
        assert raw_png.startswith(b"\x89PNG"), f"Exportación PNG 300 DPI inválida en {k}."
        assert len(raw_png) > 15_000, f"PNG demasiado pequeño en {k}."


def test_c_pdf_ejecutivo_exactamente_3_paginas_pypdf(resultado_pipeline_tmp: dict) -> None:
    """(c) Verifica generación de PDF ejecutivo co-branded de EXACTAMENTE 3 páginas con `pypdf`."""
    pack = construir_6_graficos_elite(
        df_pbi=resultado_pipeline_tmp["df_pbi_muestra"],
        radar_tamizado=resultado_pipeline_tmp["radar_tamizado"],
    )
    pngs = exportar_6_graficos_png_300dpi(pack["figuras"], width=900, height=480, scale=3.0)
    pdf_bytes = generar_pdf_ejecutivo_3_hojas(
        matriz=resultado_pipeline_tmp["matriz_estrategica"],
        graficos_png=pngs,
        kpis=pack["kpis"],
        filtros_corte={"anios": [2025, 2026], "operacion": "Total Ventas", "provincias": ["Pichincha", "Guayas"]},
    )
    assert pdf_bytes.startswith(b"%PDF-")
    reader = PdfReader(io.BytesIO(pdf_bytes))
    assert len(reader.pages) == 3, f"El PDF debe tener exactamente 3 hojas, tiene {len(reader.pages)}."

    texto_p1 = reader.pages[0].extract_text() or ""
    texto_p2 = reader.pages[1].extract_text() or ""
    texto_p3 = reader.pages[2].extract_text() or ""
    assert "AI Studio" in texto_p1
    assert "TABLA CONSOLIDADA" in texto_p2.upper() or "HOJA 2" in texto_p2.upper()
    assert "CONCLUSIONES" in texto_p3.upper() and "PLAYBOOK" in texto_p3.upper()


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
