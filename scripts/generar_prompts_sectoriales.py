"""
Generador de `data/prompts_sectoriales.json` (>= 200 prompts ejecutivos de cruce de alto valor)
anclados estrictamente a las 13 páginas reales de Power BI y a los macrosectores/subsectores reales
de `01_insumos/Estructura Base variables Dic 2026.xlsx` y `03_config/catalogo_ciiu_limpio.csv`.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from agents.pbi_schema import (
    DATA_DIR,
    PAGINAS_VISIBLES_PBI,
    PROVINCIAS_PRINCIPALES_EC,
    resumen_macrosectores_polars,
)

OUTPUT_PATH = DATA_DIR / "prompts_sectoriales.json"

_PLANTILLAS_POR_VENTANA: dict[str, list[tuple[str, str, list[str]]]] = {
    "Consolidado": [
        (
            "Evolución Consolidada + Territorio",
            "Analiza el desempeño consolidado de {macro} en Monto Dinámico y Ult12 Ms por ProvinciaCanton (enfoque Pichincha, Guayas y Azuay) comparando Total Ventas vs. Total Compras.",
            ["Monto Dinámico", "Ult12 Ms", "Total Ventas Exportaciones"],
        ),
        (
            "Balanza Ventas vs. Compras",
            "Cruza Fact_Ventas (OperacionKey=1) y Fact_Compras (OperacionKey=4) en {macro} para cuantificar el saldo comercial neto y la brecha entre Sociedades y Personas Naturales.",
            ["Monto Dinámico", "Total Ventas Exportaciones", "Total Compras Importaciones"],
        ),
    ],
    "YTD": [
        (
            "Brecha YTD vs. LYTD",
            "Evalúa YTD Total frente a LYTD Total y Dif % YTD vs LYTD en {macro}, identificando los 5 cantones con mayor aceleración y los 3 con mayor contracción acumulada.",
            ["YTD Total", "LYTD Total", "Dif % YTD vs LYTD"],
        ),
        (
            "KPI YTD Sectorial",
            "Calcula KPI YTD Valor y KPI YTD Var para {macro} desagregado por TipoContribuyente (Sociedades vs. Personas Naturales) y señala alertas de desaceleración.",
            ["KPI YTD Valor", "KPI YTD Var", "Dif % YTD vs LYTD"],
        ),
    ],
    "Principal": [
        (
            "Tablero Principal KPIs Maestros",
            "Resume KPI Mes Valor, KPI Mes Var, KPI YTD Valor y KPI 12M Valor para {macro}, destacando la contribución porcentual del subsector líder '{sub4}'.",
            ["KPI Mes Valor", "KPI Mes Var", "KPI YTD Valor", "KPI 12M Valor"],
        ),
        (
            "Estructura Operativa por Operación",
            "Descompone Monto Dinámico de {macro} por DimOperacion[NombreOperacion] (Total Ventas, Total Exportaciones, Total Compras e Importaciones) en el último corte anual.",
            ["Monto Dinámico", "Ult12 Ventas", "Ult12 Exportaciones"],
        ),
    ],
    "Categorías": [
        (
            "Mix Ventas vs. Exportaciones",
            "Compara Total Ventas frente a Total Exportaciones (OperacionKey 1 vs. 2) en {macro}, identificando qué provincias sostienen el flujo exportador.",
            ["Ult12 Ventas", "Ult12 Exportaciones", "Total Ventas Exportaciones"],
        ),
        (
            "Dependencia de Importaciones",
            "Cuantifica la razón Total Compras Importaciones sobre Total Ventas en {macro} para medir exposición cambiaria, arancelaria y logística en Ecuador.",
            ["Total Compras Importaciones", "Ult12 Ventas"],
        ),
    ],
    "Variación Anual": [
        (
            "Descomposición YoY por Provincia",
            "Calcula Variacion Anual % de {macro} por DimUbicacion[Provincia] entre 2023 y 2025 y construye el ranking de aporte neto al crecimiento nacional.",
            ["Variacion Anual %", "Monto Dinámico"],
        ),
        (
            "Ciclo Anual 2021–2025",
            "Traza la trayectoria anual de Monto Dinámico y Variacion Anual % en {macro} desde 2021 hasta 2025 distinguiendo Sociedades y Personas Naturales.",
            ["Monto Dinámico", "Variacion Anual %"],
        ),
    ],
    "VariaciónAnual 12Ult Meses": [
        (
            "Momentum Últimos 12 Meses",
            "Analiza Ult12 Ms y Variacion%Ult12 en {macro} desglosado por MesAnio para detectar puntos de inflexión recientes frente al año móvil previo.",
            ["Ult12 Ms", "Variacion%Ult12", "KPI 12M Var"],
        ),
        (
            "Velocidad Cantonal 12M",
            "Identifica los 10 cantones (ProvinciaCanton) con mayor Variacion%Ult12 dentro de {macro} filtrando volúmenes relevantes en Ult12 Ventas.",
            ["Variacion%Ult12", "Ult12 Ventas"],
        ),
    ],
    "Top 20": [
        (
            "Concentración Pareto Top 20",
            "Calcula el peso acumulado del Top 20 de empresas (DimEmpresaDetalle[RUC_NombreEmpresa]) dentro de {macro} en Monto Dinámico y evalúa el riesgo de concentración.",
            ["Monto Dinámico", "Total Ventas Reales"],
        ),
    ],
    "Top 20 Ult 12 Meses": [
        (
            "Líderes Móviles 12M",
            "Genera el Top 20 Ult 12 Meses en {macro} ordenando por Ult12 Ventas y Variacion%Ult12, resaltando qué empresas ganaron o perdieron cuota en el último año móvil.",
            ["Ult12 Ventas", "Variacion%Ult12"],
        ),
    ],
    "Margen Bruto Mensual": [
        (
            "Estacionalidad de Margen Mensual",
            "Analiza la evolución mes a mes (NombreMes) de % Margen Operativo en {macro} para identificar meses de compresión de márgenes y picos de rentabilidad.",
            ["% Margen Operativo", "KPI Mes Valor"],
        ),
    ],
    "Margen Bruto AE": [
        (
            "Matriz BCG (Margen vs. Crecimiento)",
            "Cruza Margen Bruto Scatter (% Margen Operativo), Variacion%Ult12 y Tamaño Burbuja Scatter dentro de {macro} para clasificar sus subsectores en Estrellas, Vacas Lecheras, Interrogantes y Riesgo.",
            ["Margen Bruto Scatter", "Variacion%Ult12", "Tamaño Burbuja Scatter"],
        ),
    ],
    "Análisis Por Sector CIIU 1": [
        (
            "Benchmark Intersectorial Nivel 1",
            "Compara {macro} frente al promedio nacional de DimCIIU[Nivel1_Descripcion] en Ult12 Ms, Dif % YTD vs LYTD y % Margen Operativo.",
            ["Ult12 Ms", "Dif % YTD vs LYTD", "% Margen Operativo"],
        ),
    ],
    "Análisis Por Sector CIIU 4": [
        (
            "Radiografía Subsector Nivel 4",
            "Desagrega {macro} por DimCIIU[Nivel4_Descripcion] (destacando '{sub4}') para detectar los 8 subsectores con mejor combinación de volumen Ult12 Ms y Variacion%Ult12.",
            ["Ult12 Ms", "Variacion%Ult12", "% Margen Operativo"],
        ),
    ],
    "Por Empresa": [
        (
            "Ejecución Real vs. Pronóstico",
            "Evalúa Total Ventas Reales frente a Total Pronosticos y Ventas Reales vs Pronosticos en las empresas clave de {macro}, priorizando brechas negativas > 5%.",
            ["Total Ventas Reales", "Total Pronosticos", "Ventas Reales vs Pronosticos"],
        ),
    ],
}


def generar_biblioteca_prompts() -> list[dict]:
    macros = resumen_macrosectores_polars(top_n=14)
    prompts: list[dict] = []
    idx = 1

    # 1) Cruce completo: 13 páginas reales × 14 macrosectores reales (~250+ prompts)
    for ventana in PAGINAS_VISIBLES_PBI:
        plantillas = _PLANTILLAS_POR_VENTANA.get(ventana, [])
        for m in macros:
            macro_nombre = m["actividad"]
            sub4 = str(m.get("subsector_principal") or macro_nombre)[:80]
            for tipo_cruce, tpl, medidas in plantillas:
                prompts.append(
                    {
                        "id": f"PRM-{idx:03d}",
                        "ventana_pbi": ventana,
                        "macrosector_ciiu": macro_nombre,
                        "tipo_cruce": tipo_cruce,
                        "titulo_corto": f"{tipo_cruce} · {macro_nombre[:36]}",
                        "prompt": tpl.format(macro=macro_nombre, sub4=sub4),
                        "medidas_dax": medidas,
                    }
                )
                idx += 1

    # 2) Prompts transversales territoriales por provincias principales de Ecuador
    for prov in PROVINCIAS_PRINCIPALES_EC[:8]:
        prompts.append(
            {
                "id": f"PRM-{idx:03d}",
                "ventana_pbi": "Consolidado",
                "macrosector_ciiu": "Todos los Macrosectores (Nacional)",
                "tipo_cruce": f"Zoom Territorial · {prov}",
                "titulo_corto": f"Radiografía Provincial: {prov}",
                "prompt": (
                    f"Realiza un diagnóstico integral de la provincia de {prov} (DimUbicacion[Provincia]) "
                    "cruzando los 5 macrosectores CIIU líderes en Ult12 Ventas, Dif % YTD vs LYTD y % Margen Operativo."
                ),
                "medidas_dax": ["Ult12 Ventas", "Dif % YTD vs LYTD", "% Margen Operativo"],
            }
        )
        idx += 1

    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_PATH.write_text(json.dumps(prompts, ensure_ascii=False, indent=2), encoding="utf-8")
    return prompts


if __name__ == "__main__":
    items = generar_biblioteca_prompts()
    print(f"[OK] Generado {OUTPUT_PATH} con {len(items)} prompts sectoriales verificados.")
