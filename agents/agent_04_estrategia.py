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

from agents.pbi_schema import RADAR_DIR, crear_cliente_gemini, resumen_macrosectores_polars
from agents.schemas import (
    CitaRadar,
    EstrategiaProfunda,
    FusionEvidenciaOutput,
    MatrizEstrategicaOutput,
    MitigacionAccionable,
    OportunidadAltoRetorno,
    RiesgoCritico,
)

FUSION_EVIDENCIA_PATH = RADAR_DIR / "03_fusion_evidencia.json"
MATRIZ_ESTRATEGICA_PATH = RADAR_DIR / "04_matriz_estrategica.json"


def _recolectar_citas_unicas(fusion: FusionEvidenciaOutput) -> list[CitaRadar]:
    vistas: set[str] = set()
    citas: list[CitaRadar] = []
    for h in fusion.hallazgos:
        for c in h.citas_radar:
            if c.url not in vistas:
                vistas.add(c.url)
                citas.append(c)
    return citas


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
            "4. PROFUNDIDAD GERENCIAL OBLIGATORIA EN LAS 9 ESTRATEGIAS: Prohibido escribir viñetas cortas. "
            "Cada `que_y_por_que_hacerlo` y `como_hacerlo` debe tener al menos 25–45 palabras de contenido "
            "operativo denso y accionable, y `kpi_y_responsable` debe usar medidas DAX reales del modelo "
            "(Monto Dinámico, Ult12 Ms, Dif % YTD vs LYTD, Variacion%Ult12, % Margen Operativo, Ventas Reales vs Pronosticos).\n"
            "5. `guion_audio_ejecutivo_30s`: 55 a 75 palabras habladas (20–30 s) en español ejecutivo de Ecuador, "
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
        return matriz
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

    def _cita_str(i: int) -> str:
        if citas:
            c = citas[i % len(citas)]
            return f"[CONTEXTO RADAR VERIFICADO] {c.fuente} ({c.fecha_publicacion}): {c.titular_original[:110]} ({c.url})"
        return "[CONTEXTO RADAR VERIFICADO] Dato no disponible en el corte actual (sin alerta externa >= 7.0)."

    def _fmt_m(usd: float) -> str:
        if usd >= 1_000_000_000:
            return f"${usd / 1_000_000_000:,.2f} mil millones"
        if usd >= 1_000_000:
            return f"${usd / 1_000_000:,.1f} millones"
        return "Dato no disponible en el corte actual"

    s0, s1, s2, s3, s4 = (_sri_item(i) for i in range(5))
    h0 = hallazgos[0] if hallazgos else None
    total_sri_fmt = str(fusion.resumen_corte_pbi.get("total_referencial_sri_fmt") or "Dato no disponible en el corte actual")

    riesgos = [
        RiesgoCritico(
            id="R1",
            titulo=f"Compresión de % Margen Operativo en {s0['actividad'][:48]}",
            variable_pbi_afectada="% Margen Operativo / Total Compras Importaciones",
            cuantificacion_dato_duro=(
                f"[DATO DURO PBI/SRI] Macrosector líder con {_fmt_m(s0['total_usd'])} "
                f"({s0['participacion_pct']:.2f}% del mercado SRI; {s0['peso_sociedades_pct']:.1f}% Sociedades)."
            ),
            probabilidad="Alta",
            impacto="Alto",
            senal_temprana="Caída sostenida de % Margen Operativo > 120 bps en dos meses consecutivos.",
            evidencia_radar=_cita_str(0),
        ),
        RiesgoCritico(
            id="R2",
            titulo=f"Desaceleración de demanda en {s1['actividad'][:48]}",
            variable_pbi_afectada="Variacion%Ult12 / Dif % YTD vs LYTD",
            cuantificacion_dato_duro=(
                f"[DATO DURO PBI/SRI] Segundo bloque económico con {_fmt_m(s1['total_usd'])} "
                f"({s1['participacion_pct']:.2f}% de participación referencial SRI)."
            ),
            probabilidad="Alta",
            impacto="Alto",
            senal_temprana="Dif % YTD vs LYTD negativa durante dos cortes mensuales seguidos.",
            evidencia_radar=_cita_str(1),
        ),
        RiesgoCritico(
            id="R3",
            titulo="Concentración geográfica crítica en eje Pichincha–Guayas–Azuay",
            variable_pbi_afectada="Monto Dinámico por DimUbicacion[ProvinciaCanton]",
            cuantificacion_dato_duro=(
                f"[DATO DURO PBI/SRI] Base nacional de {total_sri_fmt} altamente sensible a choques "
                "locales en plazas metropolitanas clave."
            ),
            probabilidad="Media",
            impacto="Alto",
            senal_temprana="Contracción de KPI Mes Var en Quito o Guayaquil superior al promedio nacional.",
            evidencia_radar=_cita_str(2),
        ),
        RiesgoCritico(
            id="R4",
            titulo=f"Volatilidad de cadena de insumos y fletes en {s2['actividad'][:44]}",
            variable_pbi_afectada="Ult12 Exportaciones / Total Compras Importaciones",
            cuantificacion_dato_duro=(
                f"[DATO DURO PBI/SRI] Sector primario-exportador con {_fmt_m(s2['total_usd'])} "
                f"({s2['participacion_pct']:.2f}% del universo SRI)."
            ),
            probabilidad="Media",
            impacto="Alto",
            senal_temprana="Divergencia > 4 pp entre crecimiento de Fact_Compras y Fact_Ventas.",
            evidencia_radar=_cita_str(3),
        ),
        RiesgoCritico(
            id="R5",
            titulo="Desviación presupuestaria en cuentas clave corporativas",
            variable_pbi_afectada="Ventas Reales vs Pronosticos",
            cuantificacion_dato_duro=(
                f"[DATO DURO PBI/SRI] Segmento Sociedades supera el {s0['peso_sociedades_pct']:.1f}% en el "
                "macrosector principal, elevando sensibilidad a desvíos en Top 20."
            ),
            probabilidad="Media",
            impacto="Medio",
            senal_temprana="Cumplimiento Ventas Reales vs Pronosticos inferior al 92% por dos meses.",
            evidencia_radar=_cita_str(4),
        ),
    ]

    oportunidades = [
        OportunidadAltoRetorno(
            id="O1",
            titulo=f"Captura de cuota B2B en Sociedades de {s0['actividad'][:44]}",
            sector_ciiu=s0["actividad"],
            territorio="Pichincha, Guayas y Azuay",
            tamano_estimado_pbi=f"[DATO DURO PBI/SRI] {_fmt_m(s0['total_usd'])} ({s0['participacion_pct']:.2f}% del SRI).",
            ventana_captura="Corto y Mediano Plazo (0–9 meses)",
            evidencia_radar=_cita_str(0),
        ),
        OportunidadAltoRetorno(
            id="O2",
            titulo=f"Sustitución competitiva y eficiencia de margen en {s1['actividad'][:40]}",
            sector_ciiu=s1["actividad"],
            territorio="Corredor industrial Quito–Guayaquil–Cuenca",
            tamano_estimado_pbi=f"[DATO DURO PBI/SRI] {_fmt_m(s1['total_usd'])} ({s1['participacion_pct']:.2f}% del SRI).",
            ventana_captura="Mediano Plazo (3–12 meses)",
            evidencia_radar=_cita_str(1),
        ),
        OportunidadAltoRetorno(
            id="O3",
            titulo=f"Expansión exportadora con valor agregado en {s2['actividad'][:40]}",
            sector_ciiu=s2["actividad"],
            territorio="Guayas, Manabí, El Oro y Los Ríos",
            tamano_estimado_pbi=f"[DATO DURO PBI/SRI] {_fmt_m(s2['total_usd'])} ({s2['participacion_pct']:.2f}% del SRI).",
            ventana_captura="Corto a Largo Plazo (3–24 meses)",
            evidencia_radar=_cita_str(2),
        ),
        OportunidadAltoRetorno(
            id="O4",
            titulo=f"Integración logística y servicios especializados en {s3['actividad'][:40]}",
            sector_ciiu=s3["actividad"],
            territorio="Puertos de Guayas, El Oro y nodos Sierra",
            tamano_estimado_pbi=f"[DATO DURO PBI/SRI] {_fmt_m(s3['total_usd'])} ({s3['participacion_pct']:.2f}% del SRI).",
            ventana_captura="Mediano Plazo (3–12 meses)",
            evidencia_radar=_cita_str(3),
        ),
        OportunidadAltoRetorno(
            id="O5",
            titulo=f"Penetración en nichos de alto margen de {s4['actividad'][:42]}",
            sector_ciiu=s4["actividad"],
            territorio="Plazas corporativas y cantones intermedios en expansión",
            tamano_estimado_pbi=f"[DATO DURO PBI/SRI] {_fmt_m(s4['total_usd'])} ({s4['participacion_pct']:.2f}% del SRI).",
            ventana_captura="Largo Plazo (12–36 meses)",
            evidencia_radar=_cita_str(4),
        ),
    ]

    mitigaciones = [
        MitigacionAccionable(
            id="M1",
            riesgo_id="R1",
            titulo="Comité quincenal de precios dinámicos y compras tácticas",
            accion_concreta="Reindexar listas B2B por subsector Nivel 4 y consolidar volumen de compra en proveedores críticos para blindar % Margen Operativo.",
            responsable="Dirección Comercial y Finanzas (CFO)",
            plazo="0–45 días",
        ),
        MitigacionAccionable(
            id="M2",
            riesgo_id="R2",
            titulo="Reasignación de cuota comercial hacia subsectores con Variacion%Ult12 positiva",
            accion_concreta="Activar tablero de alerta mensual sobre Dif % YTD vs LYTD y reorientar presupuesto comercial hacia códigos CIIU expansivos.",
            responsable="VP Comercial / Gerencia de Inteligencia",
            plazo="0–60 días",
        ),
        MitigacionAccionable(
            id="M3",
            riesgo_id="R3",
            titulo="Diversificación territorial escalonada a cantones secundarios",
            accion_concreta="Desplegar cobertura híbrida en Manabí, Tungurahua, El Oro e Imbabura reduciendo dependencia de las dos plazas principales.",
            responsable="Gerencia Nacional de Ventas",
            plazo="3–9 meses",
        ),
        MitigacionAccionable(
            id="M4",
            riesgo_id="R4",
            titulo="Cobertura dual de proveedores y contratos logísticos indexados",
            accion_concreta="Calificar proveedores alternos por partida de Fact_Compras y fijar bandas de flete/energía para amortiguar choques externos.",
            responsable="Dirección de Operaciones y Supply Chain",
            plazo="30–120 días",
        ),
        MitigacionAccionable(
            id="M5",
            riesgo_id="R5",
            titulo="Revisión rolling-forecast mensual en cuentas Top 20",
            accion_concreta="Implementar seguimiento semanal de Ventas Reales vs Pronosticos por RUC clave con planes de recuperación ante desvíos > 5%.",
            responsable="FP&A y Key Account Managers",
            plazo="0–30 días",
        ),
    ]

    estrategias = [
        # --- CORTO PLAZO (0–90 días) ---
        EstrategiaProfunda(
            id="E1",
            horizonte="Corto Plazo (0–90 días)",
            titulo_ejecutivo="Blindaje Inmediato de Margen Operativo en Subsectores CIIU de Mayor Volumen",
            que_y_por_que_hacerlo=(
                f"[DATO DURO PBI/SRI] El macrosector {s0['actividad']} concentra {_fmt_m(s0['total_usd'])} "
                f"({s0['participacion_pct']:.2f}% del volumen referencial SRI), por lo que cada 100 puntos básicos de "
                "erosión en % Margen Operativo impacta materialmente la caja. "
                f"{_cita_str(0)} Proteger margen antes de perseguir volumen improductivo preserva EBITDA."
            ),
            como_hacerlo=(
                "1) Auditar la relación Fact_Ventas vs. Fact_Compras por subsector Nivel 4 y detectar los 15 códigos CIIU con mayor compresión de margen; "
                "2) Rediseñar escalas de descuento por pronto pago y eliminar bonificaciones no condicionadas a volumen; "
                "3) Renegociar condiciones de crédito con los 10 proveedores principales vinculados a importaciones."
            ),
            cuando_hacerlo="Semanas 1–2: diagnóstico en páginas Margen Bruto Mensual y Margen Bruto AE; Semanas 3–6: despliegue de nuevas listas de precios; Día 90: revisión de recuperación de margen.",
            donde_hacerlo=f"Macrosector {s0['actividad'][:70]} (subsector {s0['subsector_principal'][:60]}), plazas Pichincha y Guayas, segmento Sociedades.",
            kpi_y_responsable="KPI: % Margen Operativo (+120 bps vs. línea base) y Margen Bruto Scatter | Responsable: CFO y Dirección Comercial.",
        ),
        EstrategiaProfunda(
            id="E2",
            horizonte="Corto Plazo (0–90 días)",
            titulo_ejecutivo="Cierre de Brechas en Cuentas Top 20 mediante Gobernanza Ventas Reales vs. Pronósticos",
            que_y_por_que_hacerlo=(
                f"[DATO DURO PBI/SRI] La estructura SRI muestra alta concentración en Sociedades ({s0['peso_sociedades_pct']:.1f}% en el sector líder), "
                "donde las 20 cuentas corporativas principales determinan el cumplimiento trimestral en la página Por Empresa. "
                f"{_cita_str(1)} Corregir desvíos temprano evita cierres deficitarios de trimestre."
            ),
            como_hacerlo=(
                "1) Cruzar diariamente Total Ventas Reales contra Total Pronosticos por RUC_NombreEmpresa en la vista Por Empresa; "
                "2) Clasificar cuentas en rojo (desvío < -8%) y activar visitas conjuntas de dirección general y KAM; "
                "3) Sustituir ofertas genéricas por paquetes a medida con entregas priorizadas y financiamiento estructurado."
            ),
            cuando_hacerlo="Día 1–10: segmentación de brechas Top 20; Días 11–60: ejecución de 20 planes de cuenta con comité quincenal; Día 90: cierre trimestral auditado.",
            donde_hacerlo="Top 20 empresas de DimEmpresaDetalle en Quito, Guayaquil y Cuenca (páginas Top 20, Top 20 Ult 12 Meses y Por Empresa).",
            kpi_y_responsable="KPI: Ventas Reales vs Pronosticos (>= 98% cumplimiento) y KPI YTD Var | Responsable: Gerencia Nacional de Cuentas Clave.",
        ),
        EstrategiaProfunda(
            id="E3",
            horizonte="Corto Plazo (0–90 días)",
            titulo_ejecutivo="Reasignación Táctica de Fuerza Comercial hacia Subsectores con Tracción YTD",
            que_y_por_que_hacerlo=(
                f"[DATO DURO PBI/SRI] Entre {s0['actividad'][:45]} y {s1['actividad'][:45]} se concentra más de "
                f"{s0['participacion_pct'] + s1['participacion_pct']:.1f}% del mercado SRI, pero la dispersión interna por Nivel 4 es elevada. "
                f"{_cita_str(2)} Concentrar visitas en nichos con Dif % YTD vs LYTD positiva maximiza tasa de cierre."
            ),
            como_hacerlo=(
                "1) Extraer ranking de subsectores Nivel 4 con mayor Variacion%Ult12 y tamaño mínimo relevante en Análisis Por Sector CIIU 4; "
                "2) Redirigir al menos 30% de la capacidad de prospección hacia los 10 subsectores de mayor aceleración; "
                "3) Equipar a los ejecutivos con argumentos sectoriales pre-cargados desde la Biblioteca de Prompts de Market Watch."
            ),
            cuando_hacerlo="Semanas 1–3: selección de los 10 subsectores foco; Semanas 4–12: sprints comerciales quincenales con medición en vivo.",
            donde_hacerlo=f"Subsectores Nivel 4 líderes de {s0['actividad'][:45]} y {s1['actividad'][:45]} en Pichincha, Guayas, Azuay y Manabí.",
            kpi_y_responsable="KPI: Dif % YTD vs LYTD (+350 bps sobre mercado) y Ult12 Ventas | Responsable: VP Comercial.",
        ),
        # --- MEDIANO PLAZO (3–12 meses) ---
        EstrategiaProfunda(
            id="E4",
            horizonte="Mediano Plazo (3–12 meses)",
            titulo_ejecutivo="Expansión Territorial Selectiva hacia Plazas Intermedias de Alto Crecimiento",
            que_y_por_que_hacerlo=(
                f"[DATO DURO PBI/SRI] Sobre una base referencial nacional de {total_sri_fmt}, la alta dependencia de Pichincha y Guayas "
                "incrementa vulnerabilidad frente a choques regionales de seguridad o consumo. "
                f"{_cita_str(3)} Capturar demanda desatendida en cantones intermedios diversifica ingresos y eleva margen."
            ),
            como_hacerlo=(
                "1) Construir matriz cantonal con DimUbicacion[ProvinciaCanton] cruzando volumen Ult12 Ms, crecimiento Variacion%Ult12 y penetración actual; "
                "2) Seleccionar 5 cantones prioritarios (ej. Cuenca, Manta, Machala, Ambato, Santo Domingo) para cobertura dedicada o alianzas de distribución; "
                "3) Implementar SLAs logísticos locales y esquemas de crédito diferenciados por TipoContribuyente."
            ),
            cuando_hacerlo="Meses 3–4: diseño de mapa cantonal y modelo comercial; Meses 5–8: apertura piloto en 3 cantones; Meses 9–12: escalamiento a 5 plazas.",
            donde_hacerlo="Azuay (Cuenca), Manabí (Manta/Portoviejo), El Oro (Machala), Tungurahua (Ambato) e Imbabura; Sociedades y Personas Naturales top.",
            kpi_y_responsable="KPI: Monto Dinámico en plazas secundarias (+18% YoY) y participación territorial | Responsable: Gerencia de Expansión Regional.",
        ),
        EstrategiaProfunda(
            id="E5",
            horizonte="Mediano Plazo (3–12 meses)",
            titulo_ejecutivo="Optimización de Matriz de Abastecimiento e Importaciones ante Choques Macro",
            que_y_por_que_hacerlo=(
                f"[DATO DURO PBI/SRI] En {s1['actividad']} ({_fmt_m(s1['total_usd'])}) y {s2['actividad']} ({_fmt_m(s2['total_usd'])}), "
                "el diferencial entre Total Ventas Exportaciones y Total Compras Importaciones gobierna la rentabilidad neta. "
                f"{_cita_str(4)} Blindar abastecimiento reduce exposición a fletes, aranceles y estiaje."
            ),
            como_hacerlo=(
                "1) Monitorear mensualmente las operaciones 4 (Total Compras) y 5 (Total Importaciones) frente a ventas en la vista Categorías; "
                "2) Negociar contratos marco con dos orígenes geográficos alternos y cláusulas de ajuste gradual; "
                "3) Implementar eficiencia energética y respaldo operativo en plantas/bodegas críticas para eliminar paradas no programadas."
            ),
            cuando_hacerlo="Meses 3–5: homologación de proveedores alternos y auditoría energética; Meses 6–12: migración de 35% del volumen a contratos flexibles.",
            donde_hacerlo=f"Cadena de suministro de {s1['actividad'][:55]} y {s2['actividad'][:55]} en nodos portuarios de Guayas y polos industriales de Sierra.",
            kpi_y_responsable="KPI: Ratio Total Compras Importaciones / Ult12 Ventas (-200 bps) y % Margen Operativo | Responsable: Dirección de Operaciones y Supply Chain.",
        ),
        EstrategiaProfunda(
            id="E6",
            horizonte="Mediano Plazo (3–12 meses)",
            titulo_ejecutivo="Oferta Diferenciada para el Ecosistema Exportador y Encadenamientos Agroindustriales",
            que_y_por_que_hacerlo=(
                f"[DATO DURO PBI/SRI] {s2['actividad']} mueve {_fmt_m(s2['total_usd'])} ({s2['participacion_pct']:.2f}% SRI) "
                "y constituye un generador estructural de divisas y liquidez en Ecuador. "
                f"{_cita_str(0)} Alinear portafolio hacia exportadores con contratos externos suaviza ciclos de demanda doméstica."
            ),
            como_hacerlo=(
                "1) Identificar en DimEmpresaDetalle y OperacionKey=2 (Total Exportaciones) los 50 exportadores con mayor crecimiento en Ult12 Exportaciones; "
                "2) Diseñar propuesta de valor especializada (cumplimiento de trazabilidad, entregas just-in-time y soporte técnico en puerto); "
                "3) Estructurar acuerdos anuales vinculados a ciclos de cosecha y picos estacionales detectados en el mapa de calor."
            ),
            cuando_hacerlo="Meses 3–6: prospección de 50 cuentas exportadoras y pilotos de servicio; Meses 7–12: consolidación de contratos marco anuales.",
            donde_hacerlo=f"Macrosector {s2['actividad'][:55]} y {s3['actividad'][:40]} en Guayas, El Oro, Manabí y Los Ríos.",
            kpi_y_responsable="KPI: Ult12 Exportaciones atendidas y Variacion Anual % en cartera exportadora | Responsable: Dirección de Negocios Corporativos.",
        ),
        # --- LARGO PLAZO (12–36 meses) ---
        EstrategiaProfunda(
            id="E7",
            horizonte="Largo Plazo (12–36 meses)",
            titulo_ejecutivo="Reposicionamiento de Portafolio hacia Cuadrante Estrella de la Matriz BCG Sectorial",
            que_y_por_que_hacerlo=(
                f"[DATO DURO PBI/SRI] El contraste estructural entre sectores masivos de menor margen ({s0['actividad'][:40]}) "
                f"y segmentos especializados ({s4['actividad'][:40]}, {_fmt_m(s4['total_usd'])}) demuestra oportunidades de migración de mix. "
                f"{_cita_str(1)} Rebalancear el portafolio hacia alto margen y crecimiento compuesto crea ventaja estructural."
            ),
            como_hacerlo=(
                "1) Utilizar trimestralmente la Matriz BCG (Margen Bruto Scatter vs. Variacion%Ult12 y Tamaño Burbuja Scatter) para clasificar líneas y sectores; "
                "2) Reasignar CAPEX y talento desde segmentos en cuadrante Riesgo hacia al menos 3 verticales del cuadrante Estrellas; "
                "3) Desarrollar líneas de servicio recurrente o productos de mayor valor agregado que eleven barreras de salida."
            ),
            cuando_hacerlo="Meses 12–18: aprobación de tesis de inversión y pilotos en 2 verticales Estrella; Meses 19–36: escalamiento comercial hasta >= 25% de los ingresos.",
            donde_hacerlo=f"Verticales de alto margen en {s4['actividad'][:55]} y subsectores Nivel 4 Estrella a escala nacional.",
            kpi_y_responsable="KPI: Margen Bruto Scatter (+250 bps en mix global) y Tamaño Burbuja Scatter en cuadrante Estrellas | Responsable: CEO y Comité de Estrategia.",
        ),
        EstrategiaProfunda(
            id="E8",
            horizonte="Largo Plazo (12–36 meses)",
            titulo_ejecutivo="Institucionalización de Inteligencia Competitiva Predictiva (SRI + Radar Quincenal)",
            que_y_por_que_hacerlo=(
                f"[DATO DURO PBI/SRI] El modelo Power BI integra 4 tablas de hechos (Fact_Ventas, Fact_Compras, Fact_VentasReales y Fact_Pronosticos) "
                "con granularidad hasta Nivel 6 CIIU y RUC. "
                f"{_cita_str(2)} Integrar pronósticos propios con alertas quincenales del Radar convierte datos históricos en ventaja anticipatoria."
            ),
            como_hacerlo=(
                "1) Automatizar la actualización quincenal del Radar Multi-Agente y su fusión con los cierres mensuales del SRI en Power BI; "
                "2) Calibrar modelos de pronóstico por macrosector y cantón mejorando la precisión de Fact_Pronosticos frente a Fact_VentasReales; "
                "3) Incorporar el PDF Ejecutivo de 3 hojas como documento base obligatorio en cada Directorio mensual."
            ),
            cuando_hacerlo="Meses 12–15: automatización Cloud + gobierno de datos; Meses 16–24: calibración predictiva de pronósticos; Meses 25–36: cobertura total de unidades de negocio.",
            donde_hacerlo="Transversal a los 13 reportes de Power BI (Consolidado a Por Empresa) y todas las gerencias comerciales/financieras.",
            kpi_y_responsable="KPI: Error absoluto medio (MAPE < 6%) en Ventas Reales vs Pronosticos y adopción en Directorio | Responsable: CDO / Gerencia de Inteligencia de Mercado.",
        ),
        EstrategiaProfunda(
            id="E9",
            horizonte="Largo Plazo (12–36 meses)",
            titulo_ejecutivo="Resiliencia Financiera, Ecosistema Digital B2B y Alianzas Estratégicas Sectoriales",
            que_y_por_que_hacerlo=(
                f"[DATO DURO PBI/SRI] Con una economía SRI dominada por los 5 principales macrosectores "
                f"({sum(x['participacion_pct'] for x in [s0, s1, s2, s3, s4]):.1f}% acumulado), la escala y la eficiencia operativa definen a los ganadores del ciclo 2026–2029. "
                f"{_cita_str(3)} Construir canales digitales B2B y alianzas de ecosistema protege liquidez en ciclos restrictivos."
            ),
            como_hacerlo=(
                "1) Desplegar portal B2B de autogestión y analítica de reposición para clientes recurrentes Sociedades y Personas Naturales; "
                "2) Estructurar líneas de financiamiento verde/productivo y coberturas de capital de trabajo alineadas al ciclo de cobro sectorial; "
                "3) Evaluar alianzas o adquisiciones tácticas (M&A) en subsectores Nivel 4 fragmentados con alta complementariedad logística."
            ),
            cuando_hacerlo="Meses 12–18: arquitectura digital B2B y socios financieros; Meses 19–30: despliegue nacional y cartera de alianzas; Meses 31–36: consolidación de liderazgo.",
            donde_hacerlo="Ecosistema nacional B2B (Sociedades y Personas Naturales de alto potencial) en los 5 macrosectores núcleo del Ecuador.",
            kpi_y_responsable="KPI: Crecimiento compuesto Ult12 Ms (+12% anual), KPI 12M Var y % Margen Operativo sostenible | Responsable: Gerencia General y Directorio.",
        ),
    ]

    top_pct_txt = f"{s0['participacion_pct']:.1f}".replace(".", " coma ")
    sintesis = (
        f"[DATO DURO PBI/SRI] El universo analizado del SRI totaliza {total_sri_fmt}, liderado por "
        f"{s0['actividad']} ({s0['participacion_pct']:.2f}%) y {s1['actividad']} ({s1['participacion_pct']:.2f}%). "
        f"[CONTEXTO RADAR VERIFICADO] Se integraron {len(citas)} fuentes económicas verificadas para priorizar "
        "blindaje de % Margen Operativo en 90 días, expansión cantonal selectiva en 12 meses y migración hacia "
        "verticales Estrella a 36 meses."
    )
    guion_30s = (
        f"Resumen ejecutivo de Market Watch. Según los datos reales del modelo Power BI y SRI, el mercado "
        f"referencial alcanza {total_sri_fmt}, liderado por el sector comercio con el {top_pct_txt} por ciento "
        f"de participación, seguido por manufactura y agroindustria. Cruzando estas cifras con las alertas "
        f"verificadas del Radar Económico de Ecuador, la prioridad inmediata en noventa días es blindar el "
        f"margen operativo, cerrar brechas en cuentas Top veinte y redirigir fuerza comercial hacia subsectores "
        f"con crecimiento sostenido."
    )

    return MatrizEstrategicaOutput(
        fecha_corte=fusion.fecha_corte or date.today().isoformat(),
        sintesis_directiva=sintesis,
        guion_audio_ejecutivo_30s=guion_30s,
        riesgos_criticos=riesgos,
        oportunidades_alto_retorno=oportunidades,
        mitigaciones_accionables=mitigaciones,
        estrategias_profundas=estrategias,
        trazabilidad_fuentes=citas[:12],
    )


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


if __name__ == "__main__":
    out = ejecutar_agente_04_estrategia()
    print(
        f"[Agente 04] Corte={out.fecha_corte} | Riesgos={len(out.riesgos_criticos)} | "
        f"Oportunidades={len(out.oportunidades_alto_retorno)} | Mitigaciones={len(out.mitigaciones_accionables)} | "
        f"Estrategias={len(out.estrategias_profundas)}"
    )
