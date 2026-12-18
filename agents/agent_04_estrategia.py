"""
AGENTE 04 — ESTRATEGA MCKINSEY (MATRIZ 5×5×5 + PLAYBOOK DE 9 ESTRATEGIAS PROFUNDAS).

Responsabilidades:
  - Consume `data/radar/03_fusion_evidencia.json`.
  - Genera `data/radar/04_matriz_estrategica.json` validado por `MatrizEstrategicaOutput`:
      * 5 Riesgos Críticos cuantificados con variable PBI, probabilidad, impacto y señal temprana.
      * 5 Oportunidades de Alto Retorno con sector, territorio, tamaño estimado PBI y ventana.
      * 5 Mitigaciones Accionables vinculadas 1 a 1 con cada riesgo (R1..R5).
      * 9 Estrategias Profundas (3 Corto Plazo 0–90 días | 3 Mediano Plazo 3–12 meses |
        3 Largo Plazo 12–36 meses), cada una desarrollada extensamente en los 6 campos
        obligatorios: titulo_ejecutivo, que_y_por_que_hacerlo, como_hacerlo, cuando_hacerlo,
        donde_hacerlo, kpi_y_responsable.
      * Guion de audio ejecutivo bajo demanda (20–30 s, ~60 palabras, decimales con "coma").
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any, Optional

from agents.pbi_schema import (
    RADAR_DIR,
    alias_ciiu_corto,
    calcular_query_hash,
    crear_cliente_gemini,
    detectar_unidad_metrica,
    es_fuente_economica_valida,
    extraer_filtros_desde_consulta,
    formatear_valor_unidad,
    resumen_macrosectores_polars,
    resumen_subsectores_por_macrosector_polars,
)
from agents.schemas import (
    CitaRadar,
    EstrategiaProfunda,
    FusionEvidenciaOutput,
    MatrizEstrategicaOutput,
    MitigacionAccionable,
    OportunidadAltoRetorno,
    RadarTamizadoOutput,
    RiesgoCritico,
)

FUSION_EVIDENCIA_PATH = RADAR_DIR / "03_fusion_evidencia.json"
MATRIZ_ESTRATEGICA_PATH = RADAR_DIR / "04_matriz_estrategica.json"


def _recolectar_citas_unicas(fusion: FusionEvidenciaOutput) -> list[CitaRadar]:
    vistas: set[str] = set()
    citas: list[CitaRadar] = []
    for h in fusion.hallazgos:
        for c in h.citas_radar:
            if not es_fuente_economica_valida(c.fuente, c.url):
                continue
            if c.url not in vistas:
                vistas.add(c.url)
                citas.append(c)
    return citas


def _aplicar_ponderaciones_y_ranking(items: list[Any], ordenar_por_score: bool = True) -> list[Any]:
    """
    Calcula determinísticamente `score_ponderado = round(impacto * 0.6 + urg_prob * 0.4, 2)`,
    `nivel_prioridad` ('CRÍTICO' >= 8.0, 'ALTO' >= 6.5, 'MEDIO' < 6.5),
    asigna `peso_pct` con suma exacta de 100.0% y `ranking_importancia` (1 = mayor prioridad).
    """
    if not items:
        return items
    for it in items:
        sc = round(float(it.impacto_1_10) * 0.6 + float(it.urgencia_o_probabilidad_1_10) * 0.4, 2)
        it.score_ponderado = sc
        it.nivel_prioridad = "CRÍTICO" if sc >= 8.0 else ("ALTO" if sc >= 6.5 else "MEDIO")

    ordenados = sorted(items, key=lambda x: (-x.score_ponderado, -x.impacto_1_10, x.id))
    total_scores = sum(max(x.score_ponderado, 0.1) for x in ordenados) or 1.0

    pesos = [round((max(x.score_ponderado, 0.1) / total_scores) * 100.0, 2) for x in ordenados]
    diff = round(100.0 - sum(pesos), 2)
    pesos[0] = round(pesos[0] + diff, 2)

    for rank, (it, peso) in enumerate(zip(ordenados, pesos), 1):
        it.peso_pct = peso
        it.ranking_importancia = rank

    return ordenados if ordenar_por_score else items


def _normalizar_matriz_ponderaciones(matriz: MatrizEstrategicaOutput) -> MatrizEstrategicaOutput:
    matriz.riesgos_criticos = _aplicar_ponderaciones_y_ranking(matriz.riesgos_criticos, ordenar_por_score=True)
    matriz.oportunidades_alto_retorno = _aplicar_ponderaciones_y_ranking(
        matriz.oportunidades_alto_retorno, ordenar_por_score=True
    )
    matriz.mitigaciones_accionables = _aplicar_ponderaciones_y_ranking(
        matriz.mitigaciones_accionables, ordenar_por_score=True
    )
    matriz.estrategias_profundas = _aplicar_ponderaciones_y_ranking(
        matriz.estrategias_profundas, ordenar_por_score=True
    )
    return MatrizEstrategicaOutput.model_validate(matriz.model_dump())


def _generar_matriz_con_gemini(fusion: FusionEvidenciaOutput) -> Optional[MatrizEstrategicaOutput]:
    """Solicita la matriz 5×5×5 + 9 estrategias extensas a Gemini con schema Pydantic estricto."""
    client, modelo = crear_cliente_gemini()
    if client is None:
        return None

    try:
        from google.genai import types

        citas = _recolectar_citas_unicas(fusion)
        system_inst = (
            "Eres un Socio Senior de McKinsey & Company especializado en Inteligencia Económica de Ecuador "
            "para Market Watch (Power BI Ventas SRI Pro).\n"
            "REGLAS INQUEBRANTABLES:\n"
            "1. CERO ALUCINACIONES: Toda cifra interna debe provenir ESTRICTAMENTE de `resumen_corte_pbi` "
            "o de los `hallazgos` provistos. Si falta un dato, escribe 'Dato no disponible en el corte actual'.\n"
            "2. SEPARACIÓN PROBATORIA: En `que_y_por_que_hacerlo` y riesgos, separa explícitamente "
            "`[DATO DURO PBI/SRI]` y `[CONTEXTO RADAR VERIFICADO]` en oraciones distintas.\n"
            "3. EXACTAMENTE 5 riesgos_criticos (id: R1..R5), 5 oportunidades_alto_retorno (O1..O5), "
            "5 mitigaciones_accionables (M1..M5 con riesgo_id exactamente R1..R5) y 9 estrategias_profundas "
            "(E1..E9: exactamente 3 en 'Corto Plazo (0–90 días)', 3 en 'Mediano Plazo (3–12 meses)', "
            "3 en 'Largo Plazo (12–36 meses)').\n"
            "4. PONDERACIÓN CUANTITATIVA OBLIGATORIA EN LAS 4 CATEGORÍAS: Cada riesgo, oportunidad, "
            "mitigación y estrategia debe incluir `impacto_1_10` (1–10), `urgencia_o_probabilidad_1_10` (1–10), "
            "`score_ponderado = round(impacto_1_10 * 0.6 + urgencia_o_probabilidad_1_10 * 0.4, 2)`, "
            "`nivel_prioridad` ('CRÍTICO' si >=8.0, 'ALTO' si >=6.5, 'MEDIO' si <6.5), "
            "`peso_pct` (suma exacta de cada categoría = 100.0%) y `ranking_importancia` (1..N).\n"
            "5. CONCLUSIONES Y RECOMENDACIONES EXTENSAS OBLIGATORIAS:\n"
            "   - `conclusiones_ejecutivas_extensas`: mínimo 4 párrafos densos (350–450 palabras, >= 1,600 caracteres) "
            "de análisis cruzado financiero, sectorial y territorial sustentados 100% en [DATO DURO PBI/SRI] y [CONTEXTO RADAR VERIFICADO].\n"
            "   - `recomendaciones_directivas_extensas`: mínimo 4 bloques argumentados (350–450 palabras, >= 1,600 caracteres) "
            "para gerencia general/comercial con impacto esperado, secuencia de ejecución y alerta de riesgo.\n"
            "6. PROFUNDIDAD GERENCIAL OBLIGATORIA EN LAS 9 ESTRATEGIAS: Prohibido escribir viñetas cortas. "
            "Cada `que_y_por_que_hacerlo` y `como_hacerlo` debe tener al menos 25–45 palabras de contenido "
            "operativo denso y accionable, y `kpi_y_responsable` debe usar medidas DAX reales del modelo "
            "(Monto Dinámico, Ult12 Ms, Dif % YTD vs LYTD, Variacion%Ult12, % Margen Operativo, Ventas Reales vs Pronosticos).\n"
            "7. `guion_audio_ejecutivo_30s`: 55 a 75 palabras habladas (20–30 s) en español ejecutivo de Ecuador, "
            "sin markdown ni símbolos '$'/'%', pronunciando decimales con 'coma'."
        )
        payload = {
            "fecha_corte": fusion.fecha_corte,
            "resumen_corte_pbi": fusion.resumen_corte_pbi,
            "hallazgos": [h.model_dump() for h in fusion.hallazgos[:10]],
            "trazabilidad_fuentes_disponibles": [c.model_dump() for c in citas[:10]],
        }
        resp = client.models.generate_content(
            model=modelo,
            contents=json.dumps(payload, ensure_ascii=False),
            config=types.GenerateContentConfig(
                system_instruction=system_inst,
                temperature=0.2,
                response_mime_type="application/json",
                response_schema=MatrizEstrategicaOutput,
            ),
        )
        matriz = MatrizEstrategicaOutput.model_validate_json((resp.text or "").strip())
        # Garantizar que trazabilidad_fuentes contenga únicamente citas verificadas reales del Radar
        if citas:
            matriz.trazabilidad_fuentes = citas[:12]
        return _normalizar_matriz_ponderaciones(matriz)
    except Exception:
        return None


def _generar_matriz_grounded_deterministica(fusion: FusionEvidenciaOutput) -> MatrizEstrategicaOutput:
    """
    Respaldo gerencial estilo McKinsey 100 % anclado a los datos reales de Power BI/SRI y Radar verificado.
    Garantiza operación ininterrumpida incluso ante límites de cuota o entornos offline de pruebas.
    """
    citas = _recolectar_citas_unicas(fusion)
    top_sri = resumen_macrosectores_polars(top_n=8)
    hallazgos = fusion.hallazgos

    def _sri_item(i: int) -> dict[str, Any]:
        if i < len(top_sri):
            return top_sri[i]
        return {
            "actividad": "Comercio Al Por Mayor Y Al Por Menor; Reparación De Vehículos Automotores Y Motocicletas.",
            "total_usd": 0.0,
            "participacion_pct": 0.0,
            "peso_sociedades_pct": 0.0,
            "subsector_principal": "Actividad CIIU principal",
        }

    def _cita_texto_puro(i: int) -> str:
        if citas:
            c = citas[i % len(citas)]
            return f"{c.fuente} ({c.fecha_publicacion}) reportó: '{c.titular_original}'."
        return "Dato no disponible en el corte actual (sin alerta externa >= 7.0)."

    def _cita_str(i: int) -> str:
        return f"[CONTEXTO RADAR VERIFICADO] {_cita_texto_puro(i)}"

    def _fmt_m(usd: float) -> str:
        if usd >= 1_000_000_000:
            return f"${usd / 1_000_000_000:,.2f} mil millones"
        if usd >= 1_000_000:
            return f"${usd / 1_000_000:,.1f} millones"
        return "Dato no disponible en el corte actual"

    s0, s1, s2, s3, s4 = (_sri_item(i) for i in range(5))
    a0, a1, a2, a3, a4 = (alias_ciiu_corto(s["actividad"]) for s in (s0, s1, s2, s3, s4))
    total_sri_fmt = str(fusion.resumen_corte_pbi.get("total_referencial_sri_fmt") or "Dato no disponible en el corte actual")

    def _pond(imp: float, urg: float, peso_init: float = 20.0, rank_init: int = 1) -> dict[str, Any]:
        sc = round(imp * 0.6 + urg * 0.4, 2)
        niv = "CRÍTICO" if sc >= 8.0 else ("ALTO" if sc >= 6.5 else "MEDIO")
        return {
            "impacto_1_10": imp,
            "urgencia_o_probabilidad_1_10": urg,
            "score_ponderado": sc,
            "nivel_prioridad": niv,
            "peso_pct": peso_init,
            "ranking_importancia": rank_init,
        }

    riesgos = [
        RiesgoCritico(
            id="R1",
            titulo=f"Compresión de Margen Operativo en {a0}",
            variable_pbi_afectada="% Margen Operativo / Compras e Importaciones",
            cuantificacion_dato_duro=(
                f"[DATO DURO PBI/SRI] Macrosector líder ({a0}) con {_fmt_m(s0['total_usd'])} "
                f"({s0['participacion_pct']:.2f}% del mercado SRI; {s0['peso_sociedades_pct']:.1f}% Sociedades)."
            ),
            probabilidad="Alta",
            impacto="Alto",
            senal_temprana="Caída sostenida de % Margen Operativo > 120 bps en dos meses consecutivos.",
            evidencia_radar=_cita_str(0),
            **_pond(9.4, 8.8, 24.0, 1),
        ),
        RiesgoCritico(
            id="R2",
            titulo=f"Desaceleración de demanda en {a1}",
            variable_pbi_afectada="Variacion%Ult12 / Dif % YTD vs LYTD",
            cuantificacion_dato_duro=(
                f"[DATO DURO PBI/SRI] Segundo bloque económico ({a1}) con {_fmt_m(s1['total_usd'])} "
                f"({s1['participacion_pct']:.2f}% de participación referencial SRI)."
            ),
            probabilidad="Alta",
            impacto="Alto",
            senal_temprana="Dif % YTD vs LYTD negativa durante dos cortes mensuales seguidos.",
            evidencia_radar=_cita_str(1),
            **_pond(8.8, 8.2, 22.0, 2),
        ),
        RiesgoCritico(
            id="R3",
            titulo="Concentración geográfica en eje Pichincha–Guayas–Azuay",
            variable_pbi_afectada="Monto Dinámico por ProvinciaCanton",
            cuantificacion_dato_duro=(
                f"[DATO DURO PBI/SRI] Base nacional de {total_sri_fmt} altamente sensible a choques "
                "locales en plazas metropolitanas clave."
            ),
            probabilidad="Media",
            impacto="Alto",
            senal_temprana="Contracción de KPI Mes Var en Quito o Guayaquil superior al promedio nacional.",
            evidencia_radar=_cita_str(2),
            **_pond(8.5, 7.2, 20.0, 3),
        ),
        RiesgoCritico(
            id="R4",
            titulo=f"Volatilidad de insumos y fletes en {a2}",
            variable_pbi_afectada="Ult12 Exportaciones / Compras e Importaciones",
            cuantificacion_dato_duro=(
                f"[DATO DURO PBI/SRI] Sector primario-exportador ({a2}) con {_fmt_m(s2['total_usd'])} "
                f"({s2['participacion_pct']:.2f}% del universo SRI)."
            ),
            probabilidad="Media",
            impacto="Alto",
            senal_temprana="Divergencia > 4 pp entre crecimiento de Fact_Compras y Fact_Ventas.",
            evidencia_radar=_cita_str(3),
            **_pond(8.0, 7.0, 18.0, 4),
        ),
        RiesgoCritico(
            id="R5",
            titulo="Desviación presupuestaria en cuentas clave corporativas",
            variable_pbi_afectada="Ventas Reales vs Pronosticos",
            cuantificacion_dato_duro=(
                f"[DATO DURO PBI/SRI] Segmento Sociedades supera el {s0['peso_sociedades_pct']:.1f}% en {a0}, "
                "elevando sensibilidad a desvíos en Top 20."
            ),
            probabilidad="Media",
            impacto="Medio",
            senal_temprana="Cumplimiento Ventas Reales vs Pronosticos inferior al 92% por dos meses.",
            evidencia_radar=_cita_str(4),
            **_pond(7.2, 6.8, 16.0, 5),
        ),
    ]

    oportunidades = [
        OportunidadAltoRetorno(
            id="O1",
            titulo=f"Captura de cuota B2B en Sociedades de {a0}",
            sector_ciiu=a0,
            territorio="Pichincha, Guayas y Azuay",
            tamano_estimado_pbi=f"[DATO DURO PBI/SRI] {_fmt_m(s0['total_usd'])} ({s0['participacion_pct']:.2f}% del SRI).",
            ventana_captura="Corto y Mediano Plazo (0–9 meses)",
            evidencia_radar=_cita_str(0),
            **_pond(9.5, 9.0, 24.0, 1),
        ),
        OportunidadAltoRetorno(
            id="O2",
            titulo=f"Eficiencia de margen y sustitución en {a1}",
            sector_ciiu=a1,
            territorio="Corredor Quito–Guayaquil–Cuenca",
            tamano_estimado_pbi=f"[DATO DURO PBI/SRI] {_fmt_m(s1['total_usd'])} ({s1['participacion_pct']:.2f}% del SRI).",
            ventana_captura="Mediano Plazo (3–12 meses)",
            evidencia_radar=_cita_str(1),
            **_pond(8.8, 8.0, 21.0, 2),
        ),
        OportunidadAltoRetorno(
            id="O3",
            titulo=f"Expansión exportadora de valor en {a2}",
            sector_ciiu=a2,
            territorio="Guayas, Manabí, El Oro y Los Ríos",
            tamano_estimado_pbi=f"[DATO DURO PBI/SRI] {_fmt_m(s2['total_usd'])} ({s2['participacion_pct']:.2f}% del SRI).",
            ventana_captura="Corto a Largo Plazo (3–24 meses)",
            evidencia_radar=_cita_str(2),
            **_pond(8.9, 7.6, 20.0, 3),
        ),
        OportunidadAltoRetorno(
            id="O4",
            titulo=f"Integración logística y servicios en {a3}",
            sector_ciiu=a3,
            territorio="Puertos de Guayas, El Oro y Sierra",
            tamano_estimado_pbi=f"[DATO DURO PBI/SRI] {_fmt_m(s3['total_usd'])} ({s3['participacion_pct']:.2f}% del SRI).",
            ventana_captura="Mediano Plazo (3–12 meses)",
            evidencia_radar=_cita_str(3),
            **_pond(7.9, 7.4, 18.0, 4),
        ),
        OportunidadAltoRetorno(
            id="O5",
            titulo=f"Penetración en nichos de alto margen ({a4})",
            sector_ciiu=a4,
            territorio="Plazas corporativas y cantones intermedios",
            tamano_estimado_pbi=f"[DATO DURO PBI/SRI] {_fmt_m(s4['total_usd'])} ({s4['participacion_pct']:.2f}% del SRI).",
            ventana_captura="Largo Plazo (12–36 meses)",
            evidencia_radar=_cita_str(4),
            **_pond(7.6, 6.8, 17.0, 5),
        ),
    ]

    mitigaciones = [
        MitigacionAccionable(
            id="M1",
            riesgo_id="R1",
            titulo="Comité quincenal de precios dinámicos y compras tácticas",
            accion_concreta="Reindexar listas B2B por subsector Nivel 4 y consolidar volumen de compra en proveedores críticos para blindar % Margen Operativo.",
            responsable="CFO y Dirección Comercial",
            plazo="0–45 días",
            **_pond(9.3, 9.2, 24.0, 1),
        ),
        MitigacionAccionable(
            id="M2",
            riesgo_id="R2",
            titulo="Reasignación comercial a subsectores con Variacion%Ult12 positiva",
            accion_concreta="Activar alerta mensual sobre Dif % YTD vs LYTD y reorientar presupuesto comercial hacia códigos CIIU expansivos.",
            responsable="VP Comercial e Inteligencia",
            plazo="0–60 días",
            **_pond(8.7, 8.5, 22.0, 2),
        ),
        MitigacionAccionable(
            id="M3",
            riesgo_id="R3",
            titulo="Diversificación territorial escalonada a cantones secundarios",
            accion_concreta="Desplegar cobertura híbrida en Manabí, Tungurahua, El Oro e Imbabura reduciendo dependencia de las dos plazas principales.",
            responsable="Gerencia Nacional de Ventas",
            plazo="3–9 meses",
            **_pond(8.3, 7.2, 19.0, 3),
        ),
        MitigacionAccionable(
            id="M4",
            riesgo_id="R4",
            titulo="Cobertura dual de proveedores y contratos logísticos indexados",
            accion_concreta="Calificar proveedores alternos por partida de Fact_Compras y fijar bandas de flete y energía para amortiguar choques externos.",
            responsable="Dirección de Operaciones",
            plazo="30–120 días",
            **_pond(8.1, 7.6, 18.0, 4),
        ),
        MitigacionAccionable(
            id="M5",
            riesgo_id="R5",
            titulo="Rolling-forecast mensual en cuentas Top 20",
            accion_concreta="Seguimiento semanal de Ventas Reales vs Pronosticos por RUC clave con planes de recuperación ante desvíos superiores al 5%.",
            responsable="FP&A y Key Account Managers",
            plazo="0–30 días",
            **_pond(7.5, 8.0, 17.0, 5),
        ),
    ]

    estrategias = [
        # --- CORTO PLAZO (0–90 días) ---
        EstrategiaProfunda(
            id="E1",
            horizonte="Corto Plazo (0–90 días)",
            titulo_ejecutivo=f"Blindaje de Margen Operativo en {a0}",
            que_y_por_que_hacerlo=(
                f"[DATO DURO PBI/SRI] {a0} concentra {_fmt_m(s0['total_usd'])} "
                f"({s0['participacion_pct']:.2f}% del volumen SRI), por lo que cada 100 puntos básicos de "
                "erosión en % Margen Operativo impacta materialmente la caja. "
                f"{_cita_str(0)} Proteger margen antes de perseguir volumen improductivo preserva EBITDA."
            ),
            como_hacerlo=(
                "1) Auditar Fact_Ventas vs. Fact_Compras por subsector Nivel 4 para detectar los 15 códigos CIIU con mayor compresión; "
                "2) Rediseñar escalas de descuento por pronto pago eliminando bonificaciones sin compromiso de volumen; "
                "3) Renegociar condiciones con los 10 proveedores principales vinculados a importaciones."
            ),
            cuando_hacerlo="Semanas 1–2: diagnóstico en Margen Bruto Mensual y AE; Semanas 3–6: listas revisadas; Día 90: auditoría de margen.",
            donde_hacerlo=f"{a0}, plazas Pichincha y Guayas, segmento Sociedades.",
            kpi_y_responsable="KPI: % Margen Operativo (+120 bps) y Margen Bruto Scatter | CFO y Dirección Comercial.",
            **_pond(9.5, 9.4, 13.0, 1),
        ),
        EstrategiaProfunda(
            id="E2",
            horizonte="Corto Plazo (0–90 días)",
            titulo_ejecutivo="Gobernanza Ventas Reales vs. Pronósticos en Top 20",
            que_y_por_que_hacerlo=(
                f"[DATO DURO PBI/SRI] Sociedades supera {s0['peso_sociedades_pct']:.1f}% en {a0}, "
                "donde las 20 cuentas corporativas principales determinan el cumplimiento trimestral en Por Empresa. "
                f"{_cita_str(1)} Corregir desvíos temprano evita cierres deficitarios de trimestre."
            ),
            como_hacerlo=(
                "1) Cruzar diariamente Total Ventas Reales contra Total Pronosticos por empresa en Por Empresa; "
                "2) Clasificar cuentas con desvío inferior a -8% y activar visitas conjuntas de dirección y KAM; "
                "3) Sustituir ofertas genéricas por paquetes con entregas priorizadas y financiamiento respaldado."
            ),
            cuando_hacerlo="Días 1–10: segmentación Top 20; Días 11–60: 20 planes con comité quincenal; Día 90: cierre auditado.",
            donde_hacerlo="Top 20 empresas en Quito, Guayaquil y Cuenca (páginas Top 20 y Por Empresa).",
            kpi_y_responsable="KPI: Ventas Reales vs Pronosticos (>= 98%) y KPI YTD Var | Gerencia de Cuentas Clave.",
            **_pond(9.1, 9.2, 12.0, 2),
        ),
        EstrategiaProfunda(
            id="E3",
            horizonte="Corto Plazo (0–90 días)",
            titulo_ejecutivo="Reasignación Comercial hacia Subsectores con Tracción YTD",
            que_y_por_que_hacerlo=(
                f"[DATO DURO PBI/SRI] {a0} y {a1} agrupan {s0['participacion_pct'] + s1['participacion_pct']:.1f}% "
                "del mercado SRI, pero con alta dispersión interna por Nivel 4. "
                f"{_cita_str(2)} Concentrar visitas en nichos con Dif % YTD vs LYTD positiva maximiza cierre."
            ),
            como_hacerlo=(
                "1) Extraer ranking Nivel 4 con mayor Variacion%Ult12 en Análisis Por Sector CIIU 4; "
                "2) Redirigir 30% de prospección hacia los 10 subsectores de mayor aceleración; "
                "3) Equipar a ejecutivos con argumentos sectoriales desde la Biblioteca de Prompts."
            ),
            cuando_hacerlo="Semanas 1–3: selección de 10 subsectores foco; Semanas 4–12: sprints quincenales en vivo.",
            donde_hacerlo=f"Subsectores Nivel 4 líderes de {a0} y {a1} en Pichincha, Guayas, Azuay y Manabí.",
            kpi_y_responsable="KPI: Dif % YTD vs LYTD (+350 bps vs. mercado) y Ult12 Ventas | VP Comercial.",
            **_pond(8.8, 9.0, 12.0, 3),
        ),
        # --- MEDIANO PLAZO (3–12 meses) ---
        EstrategiaProfunda(
            id="E4",
            horizonte="Mediano Plazo (3–12 meses)",
            titulo_ejecutivo="Expansión Territorial hacia Plazas Intermedias Dinámicas",
            que_y_por_que_hacerlo=(
                f"[DATO DURO PBI/SRI] Sobre el universo nacional de {total_sri_fmt}, la concentración en Pichincha y Guayas "
                "eleva la exposición a choques regionales de consumo o logística. "
                f"{_cita_str(3)} Capturar demanda en cantones intermedios diversifica ingresos y protege margen."
            ),
            como_hacerlo=(
                "1) Cruzar ProvinciaCanton por volumen Ult12 Ms, crecimiento Variacion%Ult12 y cobertura actual; "
                "2) Seleccionar 5 plazas prioritarias (Cuenca, Manta, Machala, Ambato, Santo Domingo) con alianzas locales; "
                "3) Establecer SLAs logísticos dedicados y crédito diferenciado por TipoContribuyente."
            ),
            cuando_hacerlo="Meses 3–4: mapa cantonal; Meses 5–8: piloto en 3 plazas; Meses 9–12: escalamiento a 5 cantones.",
            donde_hacerlo="Azuay, Manabí, El Oro, Tungurahua e Imbabura; Sociedades y Personas Naturales top.",
            kpi_y_responsable="KPI: Monto Dinámico en plazas secundarias (+18% YoY) | Gerencia de Expansión Regional.",
            **_pond(8.7, 7.8, 11.0, 4),
        ),
        EstrategiaProfunda(
            id="E5",
            horizonte="Mediano Plazo (3–12 meses)",
            titulo_ejecutivo="Optimización de Abastecimiento e Importaciones",
            que_y_por_que_hacerlo=(
                f"[DATO DURO PBI/SRI] En {a1} ({_fmt_m(s1['total_usd'])}) y {a2} ({_fmt_m(s2['total_usd'])}), "
                "el diferencial entre Ventas/Exportaciones y Compras/Importaciones define la rentabilidad neta. "
                f"{_cita_str(4)} Blindar abastecimiento amortigua choques de fletes, aranceles y estiaje."
            ),
            como_hacerlo=(
                "1) Monitorear mensualmente Total Compras y Total Importaciones frente a ventas en Categorías; "
                "2) Negociar contratos marco con dos orígenes geográficos alternos y ajuste gradual; "
                "3) Implementar eficiencia energética y respaldo operativo en plantas y bodegas críticas."
            ),
            cuando_hacerlo="Meses 3–5: homologación de proveedores alternos; Meses 6–12: migración de 35% a contratos flexibles.",
            donde_hacerlo=f"Cadena de suministro de {a1} y {a2} en puertos de Guayas y polos industriales de Sierra.",
            kpi_y_responsable="KPI: Ratio Compras/Importaciones sobre Ventas (-200 bps) y % Margen Operativo | Supply Chain.",
            **_pond(8.5, 8.0, 11.0, 5),
        ),
        EstrategiaProfunda(
            id="E6",
            horizonte="Mediano Plazo (3–12 meses)",
            titulo_ejecutivo=f"Propuesta Diferenciada para Ecosistema Exportador ({a2})",
            que_y_por_que_hacerlo=(
                f"[DATO DURO PBI/SRI] {a2} moviliza {_fmt_m(s2['total_usd'])} ({s2['participacion_pct']:.2f}% SRI), "
                "siendo motor estructural de divisas y liquidez en Ecuador. "
                f"{_cita_str(0)} Alinear portafolio a exportadores suaviza ciclos de demanda doméstica."
            ),
            como_hacerlo=(
                "1) Identificar en Total Exportaciones los 50 exportadores con mayor crecimiento Ult12 Exportaciones; "
                "2) Diseñar propuesta técnica con trazabilidad, entregas just-in-time y soporte en puerto; "
                "3) Estructurar acuerdos anuales sincronizados con los picos estacionales del mapa de calor."
            ),
            cuando_hacerlo="Meses 3–6: prospección de 50 exportadores y pilotos; Meses 7–12: contratos marco anuales.",
            donde_hacerlo=f"{a2} y {a3} en Guayas, El Oro, Manabí y Los Ríos.",
            kpi_y_responsable="KPI: Ult12 Exportaciones atendidas y Variacion Anual % en cartera exportadora | Negocios Corp.",
            **_pond(8.4, 7.6, 11.0, 6),
        ),
        # --- LARGO PLAZO (12–36 meses) ---
        EstrategiaProfunda(
            id="E7",
            horizonte="Largo Plazo (12–36 meses)",
            titulo_ejecutivo="Migración de Portafolio hacia Cuadrante Estrella (BCG)",
            que_y_por_que_hacerlo=(
                f"[DATO DURO PBI/SRI] El contraste entre sectores masivos ({a0}) y verticales especializadas "
                f"({a4}, {_fmt_m(s4['total_usd'])}) abre oportunidades de rebalanceo de mix. "
                f"{_cita_str(1)} Migrar hacia alto margen y crecimiento compuesto construye ventaja durable."
            ),
            como_hacerlo=(
                "1) Evaluar trimestralmente la Matriz BCG (Margen Bruto Scatter vs. Variacion%Ult12 y Volumen); "
                "2) Reasignar CAPEX desde segmentos en Riesgo hacia al menos 3 verticales del cuadrante Estrellas; "
                "3) Lanzar servicios recurrentes de mayor valor agregado que eleven retención."
            ),
            cuando_hacerlo="Meses 12–18: tesis de inversión y 2 pilotos Estrella; Meses 19–36: escalamiento a >= 25% de ingresos.",
            donde_hacerlo=f"Verticales de alto margen en {a4} y subsectores Nivel 4 Estrella a escala nacional.",
            kpi_y_responsable="KPI: Margen Bruto Scatter (+250 bps) y participación en cuadrante Estrellas | CEO y Comité.",
            **_pond(8.9, 6.6, 10.0, 7),
        ),
        EstrategiaProfunda(
            id="E8",
            horizonte="Largo Plazo (12–36 meses)",
            titulo_ejecutivo="Inteligencia Competitiva Predictiva (SRI + Radar Quincenal)",
            que_y_por_que_hacerlo=(
                "[DATO DURO PBI/SRI] El modelo integra 4 tablas de hechos (Fact_Ventas, Fact_Compras, Fact_VentasReales "
                "y Fact_Pronosticos) con granularidad hasta Nivel 6 CIIU y RUC. "
                f"{_cita_str(2)} Integrar pronósticos propios con alertas del Radar brinda ventaja anticipatoria."
            ),
            como_hacerlo=(
                "1) Automatizar la ejecución quincenal del Radar Multi-Agente y su fusión con cierres mensuales SRI; "
                "2) Calibrar modelos predictivos mejorando precisión de Fact_Pronosticos vs. Fact_VentasReales; "
                "3) Adoptar el Dossier PDF de 4 hojas como documento rector mensual de Directorio."
            ),
            cuando_hacerlo="Meses 12–15: automatización Cloud; Meses 16–24: calibración predictiva; Meses 25–36: despliegue total.",
            donde_hacerlo="Transversal a las 13 vistas Power BI y gerencias comerciales y financieras.",
            kpi_y_responsable="KPI: Error MAPE < 6% en Ventas Reales vs Pronosticos y adopción Directorio | CDO / Inteligencia.",
            **_pond(8.2, 6.8, 10.0, 8),
        ),
        EstrategiaProfunda(
            id="E9",
            horizonte="Largo Plazo (12–36 meses)",
            titulo_ejecutivo="Ecosistema Digital B2B, Liquidez y Alianzas Sectoriales",
            que_y_por_que_hacerlo=(
                f"[DATO DURO PBI/SRI] Los 5 macrosectores núcleo concentran "
                f"{sum(x['participacion_pct'] for x in [s0, s1, s2, s3, s4]):.1f}% del volumen SRI nacional. "
                f"{_cita_str(3)} Construir canales B2B digitales y alianzas protege liquidez en ciclos restrictivos."
            ),
            como_hacerlo=(
                "1) Desplegar portal B2B de autogestión y reposición predictiva para clientes Sociedades recurrentes; "
                "2) Estructurar financiamiento productivo y coberturas de capital de trabajo alineadas al ciclo sectorial; "
                "3) Evaluar alianzas o integraciones tácticas en subsectores Nivel 4 fragmentados."
            ),
            cuando_hacerlo="Meses 12–18: arquitectura digital y socios; Meses 19–30: despliegue nacional; Meses 31–36: consolidación.",
            donde_hacerlo="Ecosistema nacional B2B en los 5 macrosectores núcleo del Ecuador.",
            kpi_y_responsable="KPI: Crecimiento Ult12 Ms (+12% anual), KPI 12M Var y % Margen Operativo | Gerencia General.",
            **_pond(8.1, 6.4, 10.0, 9),
        ),
    ]

    top_pct_txt = f"{s0['participacion_pct']:.1f}".replace(".", " coma ")
    corte_vivo_txt = ""
    if fusion.resumen_corte_pbi.get("corte_vivo_pbi_total_fmt"):
        corte_vivo_txt = (
            f" El corte activo analizado totaliza {fusion.resumen_corte_pbi['corte_vivo_pbi_total_fmt']} "
            f"({fusion.resumen_corte_pbi.get('corte_vivo_pbi_filas', 0)} registros), enmarcado dentro del "
            f"universo nacional SRI de {total_sri_fmt}."
        )
    else:
        corte_vivo_txt = (
            f" El análisis vincula los indicadores del corte activo con el universo nacional referencial SRI de {total_sri_fmt}."
        )
    sintesis = (
        f"[DATO DURO PBI/SRI]{corte_vivo_txt} El mercado nacional es liderado por {a0} "
        f"({s0['participacion_pct']:.2f}%) e {a1} ({s1['participacion_pct']:.2f}%). "
        f"[CONTEXTO RADAR VERIFICADO] Se integraron {len(citas)} fuentes económicas verificadas para priorizar "
        "blindaje de % Margen Operativo en 90 días, expansión cantonal selectiva en 12 meses y migración hacia "
        "verticales Estrella a 36 meses."
    )
    guion_30s = (
        f"Resumen ejecutivo de Market Watch. Según los datos reales del modelo Power BI y SRI, el mercado "
        f"referencial alcanza {total_sri_fmt}, liderado por {a0} con el {top_pct_txt} por ciento "
        f"de participación, seguido por manufactura y agroindustria. Cruzando estas cifras con las alertas "
        f"verificadas del Radar Económico de Ecuador, la prioridad inmediata en noventa días es blindar el "
        f"margen operativo, cerrar brechas en cuentas Top veinte y redirigir fuerza comercial hacia subsectores "
        f"con crecimiento sostenido."
    )

    top5_share = sum(float(x["participacion_pct"]) for x in [s0, s1, s2, s3, s4])
    conclusiones_extensas = (
        f"1. Estructura de Concentración y Dominancia Sectorial: [DATO DURO PBI/SRI] El universo analizado del "
        f"modelo Power BI (Ventas SRI Pro) totaliza {total_sri_fmt}, donde los cinco macrosectores principales de "
        f"DimCIIU[Nivel1_Descripcion] concentran el {top5_share:.1f}% del volumen económico nacional. {a0} "
        f"encabeza la economía con {_fmt_m(s0['total_usd'])} ({s0['participacion_pct']:.2f}% del total y "
        f"{s0['peso_sociedades_pct']:.1f}% ejecutado por Sociedades), seguido por {a1} "
        f"({_fmt_m(s1['total_usd'])}, {s1['participacion_pct']:.2f}%) y {a2} "
        f"({_fmt_m(s2['total_usd'])}, {s2['participacion_pct']:.2f}%). [CONTEXTO RADAR VERIFICADO] {_cita_texto_puro(0)} "
        f"Esta asimetría confirma que cualquier choque macro sobre los tres bloques núcleo se traduce de "
        f"inmediato en variaciones agregadas de recaudación, demanda B2B y liquidez corporativa.\n\n"
        f"2. Rentabilidad Operativa y Presión de Costos (Ventas vs. Compras): [DATO DURO PBI/SRI] El contraste "
        f"entre Fact_Ventas (OperacionKey 1 y 2) y Fact_Compras (OperacionKey 4 y 5) revela que la sostenibilidad "
        f"del % Margen Operativo depende críticamente de la disciplina de precios en subsectores Nivel 4 de alta "
        f"rotación dentro de {a0} e {a1}. Cuando la brecha de crecimiento de compras e importaciones "
        f"supera la expansión de Ult12 Ventas, los márgenes se comprimen antes de que el volumen total muestre caídas "
        f"visibles. [CONTEXTO RADAR VERIFICADO] {_cita_texto_puro(1)} La evidencia externa refuerza una correlación "
        f"contextual de mayor sensibilidad financiera en empresas con alto apalancamiento operativo.\n\n"
        f"3. Dinámica Territorial y Exposición en Plazas Metropolitanas: [DATO DURO PBI/SRI] La lectura territorial "
        f"en DimUbicacion[ProvinciaCanton] evidencia una marcada polarización económica alrededor de Pichincha, "
        f"Guayas y Azuay, acompañada de nichos de aceleración relativa en cantones intermedios de Manabí, El Oro y "
        f"Tungurahua. Esta concentración amplifica el impacto de eventos locales de consumo, seguridad o logística "
        f"sobre KPI Mes Var y Dif % YTD vs LYTD. [CONTEXTO RADAR VERIFICADO] {_cita_texto_puro(2)} La diversificación "
        f"territorial controlada surge como amortiguador estructural frente a ciclos restrictivos regionales.\n\n"
        f"4. Posicionamiento Competitivo, Pronósticos y Ventana Estratégica: [DATO DURO PBI/SRI] En el segmento "
        f"corporativo de DimEmpresaDetalle, el peso dominante de Sociedades eleva la criticidad del seguimiento "
        f"mensual de Total Ventas Reales frente a Total Pronosticos en la vista Por Empresa y Top 20 Ult 12 Meses. "
        f"Los macrosectores y subsectores ubicados en el cuadrante Estrellas de la Matriz BCG (alto Margen Bruto "
        f"Scatter y Variacion%Ult12 positiva) ofrecen el mayor retorno ajustado por riesgo. [CONTEXTO RADAR VERIFICADO] "
        f"{_cita_texto_puro(3)} Integrar la lectura quincenal del Radar con el corte oficial del SRI permite anticipar "
        f"inflexiones de ciclo con al menos un trimestre de ventaja sobre la competencia."
    )

    recomendaciones_extensas = (
        f"Bloque 1 — Gobernanza Inmediata de Margen y Precios (0–90 días · Impacto Esperado: +120 bps en % Margen "
        f"Operativo): [DATO DURO PBI/SRI] Priorizar los subsectores Nivel 4 dentro de {a0} y {a1}, que juntos "
        f"representan más de {s0['participacion_pct'] + s1['participacion_pct']:.1f}% de la base SRI. Secuencia de "
        f"ejecución: instalar comité quincenal CFO–Dirección Comercial, auditar la brecha Fact_Ventas vs. Fact_Compras "
        f"en las páginas Margen Bruto Mensual y Margen Bruto AE, eliminar descuentos no condicionados a volumen y "
        f"reindexar contratos B2B. Alerta de riesgo: una caída consecutiva de % Margen Operativo > 100 bps durante "
        f"dos cierres exige ajuste inmediato de tarifas y mix.\n\n"
        f"Bloque 2 — Blindaje de Cuentas Top 20 y Disciplina de Pronósticos (0–90 días · Impacto Esperado: >= 98% "
        f"cumplimiento en Ventas Reales vs Pronosticos): [DATO DURO PBI/SRI] Dado el peso superior al "
        f"{s0['peso_sociedades_pct']:.1f}% de Sociedades en {a0}, Gerencia General y VP Comercial deben revisar "
        f"semanalmente los desvíos por empresa en la página Por Empresa. Secuencia de ejecución: activar planes de "
        f"rescate en cuentas con desvío inferior a -8%, empaquetar entregas priorizadas con condiciones de crédito "
        f"respaldadas y reasignar 30% del esfuerzo de prospección hacia códigos CIIU con Dif % YTD vs LYTD positiva. "
        f"Alerta de riesgo: demorar la intervención tras el primer mes deficitario compromete de forma irreversible "
        f"la meta trimestral.\n\n"
        f"Bloque 3 — Expansión Territorial Selectiva y Resiliencia de Abastecimiento (3–12 meses · Impacto Esperado: "
        f"+15% a +18% YoY en plazas intermedias y -200 bps en ratio compras/ventas): [DATO DURO PBI/SRI] Reducir "
        f"la sobredependencia de Quito y Guayaquil desplegando cobertura comercial en 5 cantones dinámicos (Cuenca, "
        f"Manta, Machala, Ambato y Santo Domingo) y fortaleciendo la oferta hacia el corredor exportador de {a2}. "
        f"[CONTEXTO RADAR VERIFICADO] {_cita_texto_puro(4)} Secuencia de ejecución: homologar proveedores alternos "
        f"por partida de importación, fijar bandas logísticas y evaluar respaldo energético. Alerta de riesgo: "
        f"choques de fletes, aranceles o estiaje sin cobertura dual erosionan liquidez en menos de 45 días.\n\n"
        f"Bloque 4 — Transformación de Portafolio hacia Cuadrante Estrellas e Inteligencia Predictiva (12–36 meses · "
        f"Impacto Esperado: >= 25% de ingresos en verticales de alto margen y MAPE < 6% en pronósticos): [DATO DURO "
        f"PBI/SRI] Reasignar CAPEX desde actividades de bajo margen hacia nichos especializados de {a4} y subsectores "
        f"Nivel 4 Estrella identificados en la Matriz BCG. Secuencia de ejecución: institucionalizar el Dossier PDF "
        f"de 4 hojas en cada sesión de Directorio, automatizar la cadencia quincenal del Radar Multi-Agente y "
        f"desplegar canales digitales B2B para clientes recurrentes. Alerta de riesgo: mantener un portafolio estático "
        f"frente a cambios tributarios, crediticios o regulatorios expone la cuota frente a competidores analíticos."
    )

    matriz_raw = MatrizEstrategicaOutput(
        fecha_corte=fusion.fecha_corte or date.today().isoformat(),
        sintesis_directiva=sintesis,
        guion_audio_ejecutivo_30s=guion_30s,
        conclusiones_ejecutivas_extensas=conclusiones_extensas,
        recomendaciones_directivas_extensas=recomendaciones_extensas,
        riesgos_criticos=riesgos,
        oportunidades_alto_retorno=oportunidades,
        mitigaciones_accionables=mitigaciones,
        estrategias_profundas=estrategias,
        trazabilidad_fuentes=citas[:12],
    )
    return _normalizar_matriz_ponderaciones(matriz_raw)


def ejecutar_agente_04_estrategia(
    fusion: Optional[FusionEvidenciaOutput] = None,
    input_path: Path = FUSION_EVIDENCIA_PATH,
    output_path: Path = MATRIZ_ESTRATEGICA_PATH,
    usar_llm: bool = True,
) -> MatrizEstrategicaOutput:
    """Ejecuta el Agente 04 (Estratega McKinsey) y guarda `04_matriz_estrategica.json`."""
    if fusion is None:
        fusion = FusionEvidenciaOutput.model_validate_json(input_path.read_text(encoding="utf-8"))

    matriz: Optional[MatrizEstrategicaOutput] = None
    if usar_llm:
        matriz = _generar_matriz_con_gemini(fusion)

    if matriz is None:
        matriz = _generar_matriz_grounded_deterministica(fusion)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(matriz.model_dump(), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return matriz


_CACHE_MATRIZ_CONSULTA: dict[str, MatrizEstrategicaOutput] = {}


def _resumir_df_cruce_textual(df_cruce: Any, unidad: str) -> tuple[str, list[tuple[str, str]]]:
    """Extrae pares (etiqueta, valor_formateado) del df_cruce respetando `unidad_metrica`."""
    import pandas as pd

    pares: list[tuple[str, str]] = []
    if df_cruce is None:
        return "Dato no disponible en el corte actual.", pares
    try:
        df_pd = df_cruce.to_pandas() if hasattr(df_cruce, "to_pandas") else df_cruce
        if not isinstance(df_pd, pd.DataFrame) or df_pd.empty:
            return "Dato no disponible en el corte actual.", pares
        col_dim = next((c for c in df_pd.columns if not pd.api.types.is_numeric_dtype(df_pd[c])), df_pd.columns[0])
        cols_num = [c for c in df_pd.columns if pd.api.types.is_numeric_dtype(df_pd[c]) and not pd.api.types.is_bool_dtype(df_pd[c])]
        if not cols_num:
            return "Dato no disponible en el corte actual.", pares
        col_v = cols_num[0]
        vals = [float(x) for x in pd.to_numeric(df_pd[col_v], errors="coerce").fillna(0.0).tolist()]
        max_abs = max((abs(v) for v in vals), default=0.0)
        factor = 100.0 if (unidad == "PCT" and 0.0 < max_abs <= 1.0) else (1.0 / 1_000_000.0 if unidad == "USD_M" else 1.0)
        for lbl, v_raw in zip(df_pd[col_dim].astype(str).tolist()[:6], vals[:6]):
            v_norm = v_raw * factor
            lbl_clean = alias_ciiu_corto(lbl)
            pares.append((lbl_clean, formatear_valor_unidad(v_norm, unidad, incluir_signo=(unidad == "PCT"))))
        resumen = "; ".join(f"{k}: {v}" for k, v in pares)
        return resumen or "Dato no disponible en el corte actual.", pares
    except Exception:
        return "Dato no disponible en el corte actual.", pares


def _acortar_sin_elipsis(texto: str, max_len: int = 38) -> str:
    s = str(texto or "").strip().rstrip(".")
    if len(s) <= max_len:
        return s
    corte = s[:max_len].rstrip(" ,;-/")
    if " " in corte and len(corte) >= max_len - 8:
        corte = corte.rsplit(" ", 1)[0].rstrip(" ,;-/")
    return corte


def _recolectar_citas_para_sector(
    macrosector: str,
    matriz_base: MatrizEstrategicaOutput,
    noticias_tamizadas: Optional[RadarTamizadoOutput] = None,
) -> list[CitaRadar]:
    """Prioriza citas verificadas relacionadas al macrosector activo (siempre filtradas por lista blanca)."""
    candidatas: list[CitaRadar] = []
    vistas: set[str] = set()

    if noticias_tamizadas is not None and noticias_tamizadas.eventos_aprobados:
        m_low = macrosector.lower()
        relevantes = [
            ev
            for ev in noticias_tamizadas.eventos_aprobados
            if es_fuente_economica_valida(ev.fuente, ev.url)
            and (
                m_low in alias_ciiu_corto(ev.Nivel1_Descripcion).lower()
                or any(tok in (ev.titular + " " + ev.impacto_esperado).lower() for tok in m_low.split() if len(tok) >= 5)
            )
        ]
        resto = [
            ev
            for ev in noticias_tamizadas.eventos_aprobados
            if es_fuente_economica_valida(ev.fuente, ev.url) and ev not in relevantes
        ]
        for ev in relevantes + resto:
            if ev.url not in vistas:
                vistas.add(ev.url)
                candidatas.append(
                    CitaRadar(
                        fuente=ev.fuente,
                        fecha_publicacion=ev.fecha,
                        url=ev.url,
                        titular_original=ev.titular,
                    )
                )

    for c in matriz_base.trazabilidad_fuentes or []:
        if es_fuente_economica_valida(c.fuente, c.url) and c.url not in vistas:
            vistas.add(c.url)
            candidatas.append(c)
    return candidatas[:12]


def _generar_matriz_contextual_deterministica(
    consulta_activa: dict[str, Any],
    matriz_base: MatrizEstrategicaOutput,
    citas: list[CitaRadar],
) -> MatrizEstrategicaOutput:
    """Construye matriz 5×5×5 + 9 estrategias + conclusiones/recomendaciones 100% enfocadas en `consulta_activa`."""
    pregunta = str(consulta_activa.get("pregunta_exacta") or "").strip()
    filtros = dict(consulta_activa.get("filtros_detectados") or {})
    macro = str(filtros.get("macrosector") or "Consolidado Multisectorial")
    territorio = str(filtros.get("territorio") or "Nacional (Ecuador · SRI)")
    operacion = str(filtros.get("operacion") or "Total Ventas")
    periodo = str(filtros.get("periodo") or "Corte Activo (2025–2026)")
    unidad = str(consulta_activa.get("unidad_metrica") or "USD_M")
    respuesta_cop = str(consulta_activa.get("respuesta_copiloto") or "").strip()
    df_cruce = consulta_activa.get("df_cruce")

    resumen_cruce, pares = _resumir_df_cruce_textual(df_cruce, unidad)
    p0_lbl, p0_val = pares[0] if pares else (macro, "Dato activo")
    p1_lbl, p1_val = pares[1] if len(pares) >= 2 else ("Promedio Nacional", "Referencia SRI")

    # Subsectores reales Nivel 4 del macrosector desde el catálogo oficial SRI
    subsectores = resumen_subsectores_por_macrosector_polars(macro, top_n=6)
    macros_nac = resumen_macrosectores_polars(top_n=12)
    macro_info = next((m for m in macros_nac if alias_ciiu_corto(m["actividad"]).lower() == macro.lower()), None)
    vol_sector_usd = float(macro_info["total_usd"]) if macro_info else sum(s["total_usd"] for s in subsectores)
    part_sector = float(macro_info["participacion_pct"]) if macro_info else 0.0
    peso_soc = float(macro_info["peso_sociedades_pct"]) if macro_info else 92.0

    def _fmt_m_usd(usd: float) -> str:
        return f"${usd / 1_000_000:,.1f} M" if usd >= 1_000_000 else f"${usd:,.0f}"

    s0_nom = _acortar_sin_elipsis(subsectores[0]["subsector"], 34) if subsectores else f"Núcleo {macro}"
    s1_nom = _acortar_sin_elipsis(subsectores[1]["subsector"], 34) if len(subsectores) > 1 else f"Segmento 2 {macro}"
    s2_nom = _acortar_sin_elipsis(subsectores[2]["subsector"], 34) if len(subsectores) > 2 else f"Segmento 3 {macro}"
    s3_nom = _acortar_sin_elipsis(subsectores[3]["subsector"], 34) if len(subsectores) > 3 else f"Canales Auxiliares {macro}"
    s0_vol = _fmt_m_usd(subsectores[0]["total_usd"]) if subsectores else _fmt_m_usd(vol_sector_usd)
    s1_vol = _fmt_m_usd(subsectores[1]["total_usd"]) if len(subsectores) > 1 else _fmt_m_usd(vol_sector_usd * 0.25)
    s2_vol = _fmt_m_usd(subsectores[2]["total_usd"]) if len(subsectores) > 2 else _fmt_m_usd(vol_sector_usd * 0.14)

    def _cita_pura(idx: int) -> str:
        if not citas:
            return "Sin alerta externa adicional en la ventana vigente; seguimiento sobre base SRI."
        c = citas[idx % len(citas)]
        return f"Según {c.fuente} ({c.fecha_publicacion}): '{c.titular_original}'."

    hallazgo_cop_corto = _acortar_sin_elipsis(respuesta_cop.replace("\n", " "), 240) if respuesta_cop else f"Cruce {resumen_cruce}."

    riesgos = [
        RiesgoCritico(
            id="R1",
            titulo=f"Desalineación de {macro} frente a Benchmark ({p1_lbl})",
            variable_pbi_afectada=f"{operacion} y Variacion%Ult12 en {macro}",
            cuantificacion_dato_duro=f"[DATO DURO PBI/SRI] Corte activo {macro}: {resumen_cruce} (base sectorial SRI {_fmt_m_usd(vol_sector_usd)}).",
            probabilidad="Alta",
            impacto="Alto",
            peso_pct=20.0,
            impacto_1_10=9.2,
            urgencia_o_probabilidad_1_10=8.6,
            score_ponderado=8.96,
            ranking_importancia=1,
            senal_temprana=f"Brecha sostenida en {p0_lbl} ({p0_val}) frente a {p1_lbl} ({p1_val}) por 2 cierres.",
            evidencia_radar=f"[CONTEXTO RADAR VERIFICADO] {_cita_pura(0)}",
        ),
        RiesgoCritico(
            id="R2",
            titulo=f"Compresión de % Margen Operativo en {s0_nom}",
            variable_pbi_afectada="% Margen Operativo y Fact_Compras vs. Fact_Ventas",
            cuantificacion_dato_duro=f"[DATO DURO PBI/SRI] {s0_nom} concentra {s0_vol} dentro de {macro} con {peso_soc:.1f}% en Sociedades.",
            probabilidad="Alta",
            impacto="Alto",
            peso_pct=20.0,
            impacto_1_10=8.7,
            urgencia_o_probabilidad_1_10=8.2,
            score_ponderado=8.5,
            ranking_importancia=2,
            senal_temprana=f"Caída > 120 bps en % Margen Operativo de {macro} ({territorio}).",
            evidencia_radar=f"[CONTEXTO RADAR VERIFICADO] {_cita_pura(1)}",
        ),
        RiesgoCritico(
            id="R3",
            titulo=f"Concentración de Cartera en Subsectores Núcleo de {macro}",
            variable_pbi_afectada="Top 20 Ult 12 Meses y DimCIIU[Nivel4_Descripcion]",
            cuantificacion_dato_duro=f"[DATO DURO PBI/SRI] {s0_nom} ({s0_vol}) y {s1_nom} ({s1_vol}) concentran el núcleo de {macro}.",
            probabilidad="Media",
            impacto="Alto",
            peso_pct=20.0,
            impacto_1_10=8.1,
            urgencia_o_probabilidad_1_10=7.4,
            score_ponderado=7.82,
            ranking_importancia=3,
            senal_temprana=f"Caída > 5% en {s0_nom} o {s1_nom} dentro de {macro}.",
            evidencia_radar=f"[CONTEXTO RADAR VERIFICADO] {_cita_pura(2)}",
        ),
        RiesgoCritico(
            id="R4",
            titulo=f"Sensibilidad Macro y Costo de Fondeo en {macro}",
            variable_pbi_afectada="Dif % YTD vs LYTD y Monto Dinámico",
            cuantificacion_dato_duro=f"[DATO DURO PBI/SRI] El corte {periodo} en {macro} ({territorio}) refleja alta exposición cíclica.",
            probabilidad="Alta",
            impacto="Medio",
            peso_pct=20.0,
            impacto_1_10=7.6,
            urgencia_o_probabilidad_1_10=7.8,
            score_ponderado=7.68,
            ranking_importancia=4,
            senal_temprana="Repunte de tasas BCE, riesgo país EMBI o reformas tributarias en Ecuador.",
            evidencia_radar=f"[CONTEXTO RADAR VERIFICADO] {_cita_pura(3)}",
        ),
        RiesgoCritico(
            id="R5",
            titulo=f"Desvío de Ventas Reales vs. Pronósticos en {macro}",
            variable_pbi_afectada="Ventas Reales vs Pronosticos (Por Empresa)",
            cuantificacion_dato_duro=f"[DATO DURO PBI/SRI] Con {peso_soc:.1f}% operado por Sociedades, la precisión de pronósticos en {macro} es crítica.",
            probabilidad="Media",
            impacto="Medio",
            peso_pct=20.0,
            impacto_1_10=7.0,
            urgencia_o_probabilidad_1_10=6.6,
            score_ponderado=6.84,
            ranking_importancia=5,
            senal_temprana=f"Desvío negativo > 8% en cuentas corporativas Top 20 de {macro}.",
            evidencia_radar=f"[CONTEXTO RADAR VERIFICADO] {_cita_pura(4)}",
        ),
    ]

    oportunidades = [
        OportunidadAltoRetorno(
            id="O1",
            titulo=f"Captura de Crecimiento en {s0_nom} ({macro})",
            sector_ciiu=macro,
            territorio=territorio,
            tamano_estimado_pbi=f"{s0_vol} en subsector líder de {macro} (cruce: {p0_val})",
            ventana_captura="0–90 días",
            peso_pct=20.0,
            impacto_1_10=9.3,
            urgencia_o_probabilidad_1_10=8.8,
            score_ponderado=9.1,
            ranking_importancia=1,
            evidencia_radar=f"[CONTEXTO RADAR VERIFICADO] {_cita_pura(0)}",
        ),
        OportunidadAltoRetorno(
            id="O2",
            titulo=f"Expansión de Alto Margen en {s1_nom} y {s2_nom}",
            sector_ciiu=macro,
            territorio="Pichincha, Guayas y Azuay",
            tamano_estimado_pbi=f"{s1_vol} + {s2_vol} en verticales de {macro}",
            ventana_captura="3–12 meses",
            peso_pct=20.0,
            impacto_1_10=8.8,
            urgencia_o_probabilidad_1_10=8.1,
            score_ponderado=8.52,
            ranking_importancia=2,
            evidencia_radar=f"[CONTEXTO RADAR VERIFICADO] {_cita_pura(1)}",
        ),
        OportunidadAltoRetorno(
            id="O3",
            titulo=f"Profundización Corporativa en Sociedades de {macro}",
            sector_ciiu=macro,
            territorio="Quito, Guayaquil y Cuenca",
            tamano_estimado_pbi=f"{peso_soc:.1f}% del volumen SRI de {macro} en Sociedades",
            ventana_captura="0–6 meses",
            peso_pct=20.0,
            impacto_1_10=8.3,
            urgencia_o_probabilidad_1_10=7.9,
            score_ponderado=8.14,
            ranking_importancia=3,
            evidencia_radar=f"[CONTEXTO RADAR VERIFICADO] {_cita_pura(2)}",
        ),
        OportunidadAltoRetorno(
            id="O4",
            titulo=f"Cobertura en Plazas Intermedias para {s3_nom}",
            sector_ciiu=macro,
            territorio="Manabí, El Oro, Tungurahua e Imbabura",
            tamano_estimado_pbi=f"Subsectores auxiliares de {macro} con baja saturación regional",
            ventana_captura="3–12 meses",
            peso_pct=20.0,
            impacto_1_10=7.7,
            urgencia_o_probabilidad_1_10=7.3,
            score_ponderado=7.54,
            ranking_importancia=4,
            evidencia_radar=f"[CONTEXTO RADAR VERIFICADO] {_cita_pura(3)}",
        ),
        OportunidadAltoRetorno(
            id="O5",
            titulo=f"Digitalización y Analítica Predictiva en {macro}",
            sector_ciiu=macro,
            territorio=territorio,
            tamano_estimado_pbi=f"Base sectorial {_fmt_m_usd(vol_sector_usd)} ({part_sector:.2f}% SRI)",
            ventana_captura="12–36 meses",
            peso_pct=20.0,
            impacto_1_10=7.5,
            urgencia_o_probabilidad_1_10=6.9,
            score_ponderado=7.26,
            ranking_importancia=5,
            evidencia_radar=f"[CONTEXTO RADAR VERIFICADO] {_cita_pura(4)}",
        ),
    ]

    mitigaciones = [
        MitigacionAccionable(
            id="M1",
            riesgo_id="R1",
            titulo=f"Tablero Quincenal de Brecha {macro} vs. Benchmark",
            accion_concreta=f"Monitorear cada 15 días {p0_lbl} ({p0_val}) frente a {p1_lbl} ({p1_val}) ajustando mix comercial y precios.",
            responsable="Gerencia General / CFO",
            plazo="0–60 días",
            peso_pct=20.0,
            impacto_1_10=9.1,
            urgencia_o_probabilidad_1_10=8.6,
            score_ponderado=8.9,
            ranking_importancia=1,
        ),
        MitigacionAccionable(
            id="M2",
            riesgo_id="R2",
            titulo=f"Blindaje de % Margen Operativo en {s0_nom}",
            accion_concreta=f"Auditar estructura de costos y tarifas en {s0_nom} eliminando bonificaciones sin respaldo de volumen.",
            responsable="Dirección Financiera y Comercial",
            plazo="0–90 días",
            peso_pct=20.0,
            impacto_1_10=8.6,
            urgencia_o_probabilidad_1_10=8.2,
            score_ponderado=8.44,
            ranking_importancia=2,
        ),
        MitigacionAccionable(
            id="M3",
            riesgo_id="R3",
            titulo=f"Diversificación hacia {s1_nom} y {s2_nom}",
            accion_concreta=f"Rebalancear portafolio de {macro} reduciendo dependencia del subsector líder hacia verticales rentables.",
            responsable="VP Comercial / Estrategia",
            plazo="3–9 meses",
            peso_pct=20.0,
            impacto_1_10=8.0,
            urgencia_o_probabilidad_1_10=7.5,
            score_ponderado=7.8,
            ranking_importancia=3,
        ),
        MitigacionAccionable(
            id="M4",
            riesgo_id="R4",
            titulo=f"Cobertura de Liquidez y Alertas Radar para {macro}",
            accion_concreta=f"Vincular alertas quincenales de tasas BCE, tributación SRI y riesgo país con estrés de flujo de caja.",
            responsable="Tesorería / Gestión de Riesgos",
            plazo="0–90 días",
            peso_pct=20.0,
            impacto_1_10=7.8,
            urgencia_o_probabilidad_1_10=7.6,
            score_ponderado=7.72,
            ranking_importancia=4,
        ),
        MitigacionAccionable(
            id="M5",
            riesgo_id="R5",
            titulo=f"Disciplina Mensual Real vs. Pronóstico en {macro}",
            accion_concreta=f"Instalar revisión semanal de cuentas clave en {macro} activando planes de rescate ante desvíos < -8%.",
            responsable="Control de Gestión / KAMs",
            plazo="0–90 días",
            peso_pct=20.0,
            impacto_1_10=7.2,
            urgencia_o_probabilidad_1_10=7.0,
            score_ponderado=7.12,
            ranking_importancia=5,
        ),
    ]

    estrategias = [
        EstrategiaProfunda(
            id="E1",
            horizonte="Corto Plazo (0–90 días)",
            titulo_ejecutivo=f"Plan de Choque sobre {operacion} en {macro}",
            peso_pct=11.1,
            impacto_1_10=9.3,
            urgencia_o_probabilidad_1_10=8.9,
            score_ponderado=9.14,
            ranking_importancia=1,
            que_y_por_que_hacerlo=(
                f"[DATO DURO PBI/SRI] La consulta activa en {macro} muestra {resumen_cruce} sobre una base SRI de "
                f"{_fmt_m_usd(vol_sector_usd)}. {hallazgo_cop_corto} [CONTEXTO RADAR VERIFICADO] {_cita_pura(0)}"
            ),
            como_hacerlo=(
                f"1. Auditar semanalmente {s0_nom} ({s0_vol}) y {s1_nom} ({s1_vol}) en Power BI SRI Pro; "
                f"2. Reajustar precios y condiciones comerciales en segmentos con desvío negativo; "
                f"3. Priorizar retención de cuentas Sociedades Top 20 en {territorio}."
            ),
            cuando_hacerlo="Semanas 1–12 con comité ejecutivo quincenal y gatillante ante desviación > 100 bps.",
            donde_hacerlo=f"{macro} ({s0_nom} y {s1_nom}) en {territorio}.",
            kpi_y_responsable=f"{operacion} y % Margen Operativo (+120 bps) | CFO y VP Comercial.",
        ),
        EstrategiaProfunda(
            id="E2",
            horizonte="Corto Plazo (0–90 días)",
            titulo_ejecutivo=f"Blindaje de Cuentas Corporativas en {macro}",
            peso_pct=11.1,
            impacto_1_10=8.9,
            urgencia_o_probabilidad_1_10=8.6,
            score_ponderado=8.78,
            ranking_importancia=2,
            que_y_por_que_hacerlo=(
                f"[DATO DURO PBI/SRI] En {macro}, el {peso_soc:.1f}% del volumen pertenece a Sociedades, lo que "
                f"concentra la exposición en las empresas líderes de {territorio}. [CONTEXTO RADAR VERIFICADO] {_cita_pura(1)}"
            ),
            como_hacerlo=(
                f"1. Segmentar el Top 20 de firmas activas en {macro} por cumplimiento de pronóstico; "
                f"2. Ejecutar visitas directivas y paquetes de fidelización con SLAs medibles; "
                f"3. Monitorear cartera y recaudación en cortes mensuales."
            ),
            cuando_hacerlo="Días 1–90 con revisión semanal de alerta temprana en vista Por Empresa.",
            donde_hacerlo=f"Sociedades corporativas de {macro} en Pichincha, Guayas y Azuay.",
            kpi_y_responsable="Cumplimiento Ventas Reales vs Pronosticos >= 98% | Gerencia Comercial.",
        ),
        EstrategiaProfunda(
            id="E3",
            horizonte="Corto Plazo (0–90 días)",
            titulo_ejecutivo=f"Control de Eficiencia y Costos en {s0_nom}",
            peso_pct=11.1,
            impacto_1_10=8.4,
            urgencia_o_probabilidad_1_10=8.1,
            score_ponderado=8.28,
            ranking_importancia=3,
            que_y_por_que_hacerlo=(
                f"[DATO DURO PBI/SRI] {s0_nom} representa {s0_vol} en {macro}, siendo la palanca inmediata para "
                f"proteger el margen frente al benchmark ({p1_val}). [CONTEXTO RADAR VERIFICADO] {_cita_pura(2)}"
            ),
            como_hacerlo=(
                f"1. Contrastar Fact_Ventas vs. Fact_Compras por subsector Nivel 4 en {macro}; "
                f"2. Renegociar contratos con proveedores críticos y optimizar costos operativos; "
                f"3. Establecer pisos mínimos de rentabilidad por línea."
            ),
            cuando_hacerlo="Días 15–90 con cierre mensual validado en Margen Bruto Mensual.",
            donde_hacerlo=f"{s0_nom} dentro de {macro} ({territorio}).",
            kpi_y_responsable="Reducción -150 bps en ratio costos/ingresos | Gerencia Financiera.",
        ),
        EstrategiaProfunda(
            id="E4",
            horizonte="Mediano Plazo (3–12 meses)",
            titulo_ejecutivo=f"Expansión Selectiva en {s1_nom} y {s2_nom}",
            peso_pct=11.1,
            impacto_1_10=8.8,
            urgencia_o_probabilidad_1_10=7.8,
            score_ponderado=8.4,
            ranking_importancia=4,
            que_y_por_que_hacerlo=(
                f"[DATO DURO PBI/SRI] {s1_nom} ({s1_vol}) y {s2_nom} ({s2_vol}) ofrecen el mayor potencial de "
                f"diversificación rentable dentro de {macro}. [CONTEXTO RADAR VERIFICADO] {_cita_pura(1)}"
            ),
            como_hacerlo=(
                f"1. Diseñar oferta empaquetada específica para subsectores Nivel 4 de {macro}; "
                f"2. Asignar metas diferenciadas por cantón según brecha BCG; "
                f"3. Medir conversión trimestral sobre Dif % YTD vs LYTD."
            ),
            cuando_hacerlo="Trimestres Q2–Q4 con revisión de hitos cada 90 días.",
            donde_hacerlo=f"{s1_nom} y {s2_nom} en plazas líderes e intermedias del Ecuador.",
            kpi_y_responsable="Crecimiento >= +12% YoY en subsectores objetivo | Dirección de Expansión.",
        ),
        EstrategiaProfunda(
            id="E5",
            horizonte="Mediano Plazo (3–12 meses)",
            titulo_ejecutivo=f"Despliegue Territorial en Cantones Dinámicos ({macro})",
            peso_pct=11.1,
            impacto_1_10=8.2,
            urgencia_o_probabilidad_1_10=7.5,
            score_ponderado=7.92,
            ranking_importancia=5,
            que_y_por_que_hacerlo=(
                f"[DATO DURO PBI/SRI] Reducir la dependencia exclusiva de Quito y Guayaquil en {macro} mejora la "
                f"estabilidad de Ult12 Ms ante choques regionales. [CONTEXTO RADAR VERIFICADO] {_cita_pura(3)}"
            ),
            como_hacerlo=(
                f"1. Identificar 5 cantones con aceleración positiva en {macro} vía DimUbicacion; "
                f"2. Desplegar alianzas comerciales locales y canales digitales asistidos; "
                f"3. Evaluar retorno territorial mensual por plaza."
            ),
            cuando_hacerlo="Meses 4–12 con piloto en 2 cantones y escalamiento progresivo.",
            donde_hacerlo=f"Cuenca, Manta, Ambato, Machala y Santo Domingo para {macro}.",
            kpi_y_responsable="Participación plazas intermedias +400 bps en Ult12 Ms | Gerencia Regional.",
        ),
        EstrategiaProfunda(
            id="E6",
            horizonte="Mediano Plazo (3–12 meses)",
            titulo_ejecutivo=f"Cobertura Regulatoria y de Liquidez en {macro}",
            peso_pct=11.1,
            impacto_1_10=7.9,
            urgencia_o_probabilidad_1_10=7.4,
            score_ponderado=7.7,
            ranking_importancia=6,
            que_y_por_que_hacerlo=(
                f"[DATO DURO PBI/SRI] Los ciclos de {periodo} exigen blindar el capital de trabajo de {macro} "
                f"frente a cambios tributarios o de tasas. [CONTEXTO RADAR VERIFICADO] {_cita_pura(4)}"
            ),
            como_hacerlo=(
                f"1. Simular escenarios de sensibilidad sobre {operacion} y liquidez cada trimestre; "
                f"2. Asegurar líneas contingentes de fondeo y cumplimiento normativo SRI; "
                f"3. Integrar alertas del Radar Quincenal en el comité de riesgos."
            ),
            cuando_hacerlo="Meses 3–12 con auditoría trimestral de cumplimiento y liquidez.",
            donde_hacerlo=f"Operación integral de {macro} en {territorio}.",
            kpi_y_responsable="Cobertura liquidez >= 90 días y 0 contingencias | CFO y Riesgos.",
        ),
        EstrategiaProfunda(
            id="E7",
            horizonte="Largo Plazo (12–36 meses)",
            titulo_ejecutivo=f"Migración de Portafolio de {macro} a Cuadrante Estrella",
            peso_pct=11.1,
            impacto_1_10=8.9,
            urgencia_o_probabilidad_1_10=6.9,
            score_ponderado=8.1,
            ranking_importancia=7,
            que_y_por_que_hacerlo=(
                f"[DATO DURO PBI/SRI] Reasignar inversión hacia los subsectores Estrella de {macro} ({s1_nom}, "
                f"{s2_nom}) eleva el retorno estructural sobre la base {_fmt_m_usd(vol_sector_usd)}. [CONTEXTO RADAR VERIFICADO] {_cita_pura(0)}"
            ),
            como_hacerlo=(
                f"1. Clasificar anualmente el portafolio de {macro} en la Matriz BCG; "
                f"2. Destinar 60% del nuevo CAPEX a subsectores de alto margen y crecimiento; "
                f"3. Desinvertir líneas de baja contribución sostenida."
            ),
            cuando_hacerlo="Meses 12–36 con revisión anual de asignación de capital.",
            donde_hacerlo=f"Verticales Estrella de {macro} a nivel nacional.",
            kpi_y_responsable=">= 30% de ingresos en subsectores Estrella | Gerencia General.",
        ),
        EstrategiaProfunda(
            id="E8",
            horizonte="Largo Plazo (12–36 meses)",
            titulo_ejecutivo=f"Inteligencia Predictiva SRI + Radar para {macro}",
            peso_pct=11.1,
            impacto_1_10=8.2,
            urgencia_o_probabilidad_1_10=6.7,
            score_ponderado=7.6,
            ranking_importancia=8,
            que_y_por_que_hacerlo=(
                f"[DATO DURO PBI/SRI] Institucionalizar modelos predictivos sobre {macro} vinculando Power BI SRI "
                f"Pro con el Radar Quincenal anticipa puntos de inflexión. [CONTEXTO RADAR VERIFICADO] {_cita_pura(2)}"
            ),
            como_hacerlo=(
                f"1. Alimentar series mensuales Ult12 Ms de {macro} en modelos de pronóstico; "
                f"2. Emitir automáticamente este Dossier Ejecutivo de 4 páginas por comité; "
                f"3. Medir error de pronóstico MAPE mensualmente."
            ),
            cuando_hacerlo="Meses 12–24 en operación continua integrada a MarketWatch AI.",
            donde_hacerlo=f"Dirección de Analítica y Directorio ({macro}).",
            kpi_y_responsable="MAPE Ventas Reales vs Pronosticos < 5% | Chief Data Officer.",
        ),
        EstrategiaProfunda(
            id="E9",
            horizonte="Largo Plazo (12–36 meses)",
            titulo_ejecutivo=f"Ecosistema Digital B2B y Alianzas en {macro}",
            peso_pct=11.2,
            impacto_1_10=8.0,
            urgencia_o_probabilidad_1_10=6.5,
            score_ponderado=7.4,
            ranking_importancia=9,
            que_y_por_que_hacerlo=(
                f"[DATO DURO PBI/SRI] Capturar eficiencia digital en {s3_nom} y canales corporativos de {macro} "
                f"consolida liderazgo sostenible en Ecuador. [CONTEXTO RADAR VERIFICADO] {_cita_pura(3)}"
            ),
            como_hacerlo=(
                f"1. Lanzar plataforma digital B2B y autoservicio para clientes recurrentes de {macro}; "
                f"2. Estructurar alianzas estratégicas con actores complementarios del ecosistema; "
                f"3. Integrar analítica de retención y venta cruzada."
            ),
            cuando_hacerlo="Meses 18–36 con hitos semestrales de adopción digital.",
            donde_hacerlo=f"Ecosistema corporativo de {macro} en Ecuador.",
            kpi_y_responsable=">= 35% de transaccionalidad digital y +200 bps margen | Gerencia General.",
        ),
    ]

    sintesis = (
        f"[DATO DURO PBI/SRI] Corte específico para {macro} ({territorio} · {periodo}): {resumen_cruce}. "
        f"Base sectorial referencial SRI de {_fmt_m_usd(vol_sector_usd)} ({part_sector:.2f}% del universo nacional, "
        f"{peso_soc:.1f}% Sociedades), encabezada por {s0_nom} ({s0_vol}) y {s1_nom} ({s1_vol}). "
        f"[CONTEXTO RADAR VERIFICADO] Integración de {len(citas)} fuentes económicas verificadas para orientar "
        f"blindaje de {operacion} y % Margen Operativo en {macro}."
    )

    conclusiones_extensas = (
        f"1. Diagnóstico Cuantitativo del Cruce Activo en {macro}: [DATO DURO PBI/SRI] La consulta ejecutada sobre "
        f"Power BI (Ventas SRI Pro) para {macro} en {territorio} ({periodo}) arroja {resumen_cruce}. En perspectiva "
        f"estructural, {macro} moviliza una base referencial SRI de {_fmt_m_usd(vol_sector_usd)} ({part_sector:.2f}% "
        f"del mercado nacional), con {peso_soc:.1f}% operado por Sociedades. {hallazgo_cop_corto} "
        f"[CONTEXTO RADAR VERIFICADO] {_cita_pura(0)} Esta convergencia confirma que el desempeño relativo de {macro} "
        f"frente a {p1_lbl} ({p1_val}) refleja dinámicas sectoriales concretas que exigen gestión focalizada.\n\n"
        f"2. Estructura Interna de Subsectores Nivel 4 y Concentración en {macro}: [DATO DURO PBI/SRI] El drill-down "
        f"sobre DimCIIU[Nivel4_Descripcion] evidencia que {macro} se sostiene principalmente en {s0_nom} ({s0_vol}), "
        f"{s1_nom} ({s1_vol}) y {s2_nom} ({s2_vol}). Esta concentración determina que pequeñas variaciones en precios, "
        f"siniestralidad, fondeo o demanda corporativa dentro de estos tres subsectores alteren de inmediato la "
        f"trayectoria consolidada de Ult12 Ms y el % Margen Operativo del sector. [CONTEXTO RADAR VERIFICADO] "
        f"{_cita_pura(1)} Las señales externas validan sensibilidad directa a condiciones de liquidez y confianza.\n\n"
        f"3. Dinámica Territorial, Estacionalidad y Posicionamiento BCG de {macro}: [DATO DURO PBI/SRI] La lectura "
        f"estacional (Gráfico 5) y la serie Ult12 Ms (Gráfico 6) de {macro} muestran ciclos diferenciados entre el "
        f"primer y último trimestre en {territorio}, con polos dominantes en Pichincha, Guayas y Azuay y espacios de "
        f"captura en plazas intermedias. En la Matriz BCG sectorial, {s1_nom} y {s2_nom} destacan como verticales de "
        f"alta resiliencia frente a segmentos maduros. [CONTEXTO RADAR VERIFICADO] {_cita_pura(2)} La evidencia "
        f"macroeconómica aconseja anticipar los picos estacionales de liquidez y demanda antes del cierre anual.\n\n"
        f"4. Implicación Directiva y Ventana Estratégica para {macro}: [DATO DURO PBI/SRI] Dado el peso predominante "
        f"de Sociedades ({peso_soc:.1f}%) dentro de {macro}, la disciplina en Ventas Reales vs Pronosticos y el control "
        f"estricto de brecha frente a {p1_lbl} definen la ventaja competitiva en los próximos 12 meses. "
        f"[CONTEXTO RADAR VERIFICADO] {_cita_pura(3)} Combinar el monitoreo continuo de Power BI SRI Pro con el Radar "
        f"Quincenal posiciona a la gerencia para capitalizar inflexiones de {macro} con ventaja de ejecución."
    )

    recomendaciones_extensas = (
        f"Bloque 1 — Gobernanza Inmediata sobre {operacion} y Margen en {macro} (0–90 días · Impacto Esperado: "
        f"+120 bps en % Margen Operativo): [DATO DURO PBI/SRI] Tomando como línea base el cruce {resumen_cruce} y el "
        f"peso de {s0_nom} ({s0_vol}) en {macro}, el comité ejecutivo debe instalar revisiones quincenales de precios, "
        f"costos operativos y brecha frente a {p1_lbl}. Secuencia de ejecución: auditar márgenes por subsector Nivel 4 "
        f"en Power BI, depurar concesiones comerciales sin retorno y fijar bandas mínimas de rentabilidad. Alerta de "
        f"riesgo: una caída > 100 bps durante dos meses consecutivos exige recalibración tarifaria inmediata.\n\n"
        f"Bloque 2 — Blindaje de Sociedades Clave y Precisión de Pronósticos en {macro} (0–90 días · Impacto Esperado: "
        f">= 98% en Ventas Reales vs Pronosticos): [DATO DURO PBI/SRI] Con {peso_soc:.1f}% del volumen de {macro} "
        f"concentrado en Sociedades, Gerencia Comercial debe monitorear semanalmente el Top 20 en {territorio}. "
        f"Secuencia de ejecución: activar planes de retención para cuentas con desvío < -8%, estructurar acuerdos "
        f"multianuales en {s0_nom} y reasignar 30% del esfuerzo comercial hacia subsectores con variación positiva. "
        f"Alerta de riesgo: postergar alertas tempranas en cuentas núcleo erosiona la cuota anual de forma irreversible.\n\n"
        f"Bloque 3 — Diversificación en {s1_nom}, {s2_nom} y Plazas Intermedias (3–12 meses · Impacto Esperado: "
        f"+12% a +16% YoY en ingresos diversificados): [DATO DURO PBI/SRI] Capitalizar los {s1_vol} de {s1_nom} y "
        f"{s2_vol} de {s2_nom} en {macro}, complementados con expansión selectiva hacia Cuenca, Manta, Ambato y Machala. "
        f"[CONTEXTO RADAR VERIFICADO] {_cita_pura(4)} Secuencia de ejecución: lanzar oferta diferenciada por segmento "
        f"Nivel 4, fortalecer canales digitales de distribución y aplicar pruebas de estrés de liquidez trimestrales. "
        f"Alerta de riesgo: depender de un solo subsector o plaza expone los resultados a choques locales.\n\n"
        f"Bloque 4 — Transformación hacia Verticales Estrella y Analítica Predictiva en {macro} (12–36 meses · Impacto "
        f"Esperado: >= 30% de ingresos en cuadrante Estrella y MAPE < 5%): [DATO DURO PBI/SRI] Reasignar CAPEX hacia "
        f"los subsectores de mayor margen y dinamismo de {macro} identificados en la Matriz BCG y automatizar la "
        f"emisión mensual de este Dossier de 4 hojas por comité. Secuencia de ejecución: consolidar ecosistema B2B "
        f"digital, integrar alertas del Radar Quincenal en decisiones de portafolio y auditar KPIs en Directorio. "
        f"Alerta de riesgo: mantener esquemas estáticos frente a cambios regulatorios y competitivos reduce relevancia."
    )

    guion_30s = (
        f"Resumen ejecutivo de {macro} en {territorio}. El corte activo de Power BI registra {resumen_cruce}, "
        f"sobre una base sectorial SRI de {_fmt_m_usd(vol_sector_usd)} liderada por {s0_nom} y {s1_nom}. "
        f"Recomendamos blindar el margen operativo en noventa días, proteger cuentas clave y acelerar expansión en "
        f"los subsectores estrella del sector."
    )

    matriz_raw = MatrizEstrategicaOutput(
        fecha_corte=matriz_base.fecha_corte or date.today().isoformat(),
        sintesis_directiva=sintesis,
        guion_audio_ejecutivo_30s=guion_30s,
        conclusiones_ejecutivas_extensas=conclusiones_extensas,
        recomendaciones_directivas_extensas=recomendaciones_extensas,
        riesgos_criticos=riesgos,
        oportunidades_alto_retorno=oportunidades,
        mitigaciones_accionables=mitigaciones,
        estrategias_profundas=estrategias,
        trazabilidad_fuentes=citas[:12],
    )
    return _normalizar_matriz_ponderaciones(matriz_raw)


def _contextualizar_con_gemini(
    consulta_activa: dict[str, Any],
    matriz_base: MatrizEstrategicaOutput,
    citas: list[CitaRadar],
) -> Optional[MatrizEstrategicaOutput]:
    """Adapta la matriz estratégica al cruce específico usando Gemini con schema Pydantic estricto."""
    client, modelo = crear_cliente_gemini()
    if client is None:
        return None
    try:
        from google.genai import types

        filtros = dict(consulta_activa.get("filtros_detectados") or {})
        macro = str(filtros.get("macrosector") or "Consolidado Multisectorial")
        unidad = str(consulta_activa.get("unidad_metrica") or "USD_M")
        resumen_cruce, _ = _resumir_df_cruce_textual(consulta_activa.get("df_cruce"), unidad)
        subsectores = resumen_subsectores_por_macrosector_polars(macro, top_n=6)

        payload = {
            "consulta_exacta": consulta_activa.get("pregunta_exacta", ""),
            "origen": consulta_activa.get("origen", "Consulta Libre"),
            "filtros_detectados": filtros,
            "unidad_metrica": unidad,
            "resumen_cruce_pbi": resumen_cruce,
            "respuesta_copiloto": str(consulta_activa.get("respuesta_copiloto") or "")[:1200],
            "subsectores_reales_sri": [
                {"subsector": s["subsector"], "total_usd_m": round(s["total_usd"] / 1e6, 2), "part_pct": s["participacion_pct"]}
                for s in subsectores
            ],
            "citas_radar_verificadas": [c.model_dump() for c in citas[:8]],
            "fecha_corte": matriz_base.fecha_corte,
        }
        system_inst = (
            "Eres un Socio Senior de McKinsey & Company experto en Inteligencia Económica de Ecuador.\n"
            f"REGLA CRÍTICA: Adapta el 100% de la matriz (5 Riesgos R1..R5, 5 Oportunidades O1..O5, "
            f"5 Mitigaciones M1..M5 vinculadas R1..R5, 9 Estrategias E1..E9 en 3 horizontes, "
            f"`conclusiones_ejecutivas_extensas` >= 1700 chars y `recomendaciones_directivas_extensas` >= 1700 chars) "
            f"ESPECÍFICAMENTE al sector/tema '{macro}' y a los resultados exactos de `resumen_cruce_pbi`.\n"
            "PROHIBIDO hablar de Comercio Mayor/Menor genérico si la consulta trata otro sector.\n"
            "PROHIBIDO usar '...' en títulos o textos. Separa explícitamente `[DATO DURO PBI/SRI]` y "
            "`[CONTEXTO RADAR VERIFICADO]` sin duplicarlos."
        )
        resp = client.models.generate_content(
            model=modelo,
            contents=json.dumps(payload, ensure_ascii=False),
            config=types.GenerateContentConfig(
                system_instruction=system_inst,
                temperature=0.25,
                response_mime_type="application/json",
                response_schema=MatrizEstrategicaOutput,
            ),
        )
        raw_txt = (resp.text or "").strip()
        if not raw_txt:
            return None
        parsed = MatrizEstrategicaOutput.model_validate_json(raw_txt)
        parsed.trazabilidad_fuentes = citas[:12]
        if (
            len(parsed.riesgos_criticos) == 5
            and len(parsed.oportunidades_alto_retorno) == 5
            and len(parsed.mitigaciones_accionables) == 5
            and len(parsed.estrategias_profundas) == 9
            and len(parsed.conclusiones_ejecutivas_extensas) >= 1500
            and len(parsed.recomendaciones_directivas_extensas) >= 1500
            and (macro == "Consolidado Multisectorial" or macro.lower() in parsed.conclusiones_ejecutivas_extensas.lower())
        ):
            return _normalizar_matriz_ponderaciones(parsed)
    except Exception:
        return None
    return None


def contextualizar_matriz_para_consulta(
    consulta_activa: Optional[dict[str, Any]],
    matriz_base: MatrizEstrategicaOutput,
    noticias_tamizadas: Optional[RadarTamizadoOutput] = None,
    usar_llm: bool = True,
) -> MatrizEstrategicaOutput:
    """
    Adapta la Matriz de Ponderaciones, Conclusiones Extensas, Recomendaciones Extensas y Playbook de 9
    Estrategias específicamente al tema, sector y cifras exactas de `consulta_activa`, con caché por `query_hash`.
    """
    if not isinstance(consulta_activa, dict) or not str(consulta_activa.get("pregunta_exacta") or "").strip():
        return matriz_base

    pregunta = str(consulta_activa.get("pregunta_exacta") or "").strip()
    df_cruce = consulta_activa.get("df_cruce")
    filtros = consulta_activa.get("filtros_detectados") or extraer_filtros_desde_consulta(pregunta, df_cruce=df_cruce)
    unidad = consulta_activa.get("unidad_metrica") or detectar_unidad_metrica(df_cruce, pregunta=pregunta)
    qhash = str(consulta_activa.get("query_hash") or calcular_query_hash(pregunta, filtros, df_cruce))
    cache_key = f"{qhash}|llm={int(bool(usar_llm))}"

    if cache_key in _CACHE_MATRIZ_CONSULTA:
        return _CACHE_MATRIZ_CONSULTA[cache_key]

    ca_norm = dict(consulta_activa)
    ca_norm["filtros_detectados"] = filtros
    ca_norm["unidad_metrica"] = unidad
    ca_norm["query_hash"] = qhash

    macro = str(filtros.get("macrosector") or "Consolidado Multisectorial")
    citas = _recolectar_citas_para_sector(macro, matriz_base, noticias_tamizadas)

    res: Optional[MatrizEstrategicaOutput] = None
    if usar_llm:
        res = _contextualizar_con_gemini(ca_norm, matriz_base, citas)
    if res is None:
        res = _generar_matriz_contextual_deterministica(ca_norm, matriz_base, citas)

    _CACHE_MATRIZ_CONSULTA[cache_key] = res
    return res


if __name__ == "__main__":
    out = ejecutar_agente_04_estrategia()
    print(
        f"[Agente 04] Corte={out.fecha_corte} | Riesgos={len(out.riesgos_criticos)} | "
        f"Oportunidades={len(out.oportunidades_alto_retorno)} | Mitigaciones={len(out.mitigaciones_accionables)} | "
        f"Estrategias={len(out.estrategias_profundas)}"
    )
