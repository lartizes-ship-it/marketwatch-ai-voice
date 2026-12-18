"""
Esquemas Pydantic v2 estrictos para el pipeline Multi-Agente de Market Watch (Fase 2).

Reglas de integridad aplicadas en validación:
  - Toda noticia externa exige fuente, fecha_publicacion, url válida (http/https) y titular_original.
  - Separación probatoria estricta: [DATO DURO PBI/SRI] vs. [CONTEXTO RADAR VERIFICADO].
  - Matriz estratégica exige exactamente 5 Riesgos, 5 Oportunidades, 5 Mitigaciones (1 a 1) y
    9 Estrategias Profundas (3 Corto Plazo, 3 Mediano Plazo, 3 Largo Plazo) con 6 campos obligatorios.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator


def _validar_url_http(url: str) -> str:
    clean = str(url or "").strip()
    if not (clean.startswith("http://") or clean.startswith("https://")):
        raise ValueError(f"URL inválida (debe iniciar con http:// o https://): {clean!r}")
    return clean


class CitaRadar(BaseModel):
    fuente: str = Field(min_length=2, description="Medio oficial o institución económica verificable.")
    fecha_publicacion: str = Field(min_length=8, description="Fecha de publicación en formato YYYY-MM-DD.")
    url: str = Field(min_length=10, description="URL verificable de la publicación original.")
    titular_original: str = Field(min_length=5, description="Titular original exacto de la noticia.")

    @field_validator("url")
    @classmethod
    def _check_url(cls, v: str) -> str:
        return _validar_url_http(v)


# ---------------------------------------------------------------------------
# AGENTE 01 — RADAR QUINCENAL (01_radar_raw.json)
# ---------------------------------------------------------------------------
class EventoRadarRaw(BaseModel):
    id: str = Field(min_length=2)
    fecha: str = Field(min_length=8, description="Fecha de publicación YYYY-MM-DD.")
    fuente: str = Field(min_length=2)
    url: str = Field(min_length=10)
    titular: str = Field(min_length=5)
    resumen_factual: str = Field(min_length=20)
    macrosectores_relacionados: list[str] = Field(min_length=1)
    subsectores_relacionados: list[str] = Field(default_factory=list)
    categoria_macro: str = Field(default="Coyuntura Macroeconómica Ecuador")

    @field_validator("url")
    @classmethod
    def _check_url(cls, v: str) -> str:
        return _validar_url_http(v)


class RadarRawOutput(BaseModel):
    fecha_corte: str = Field(min_length=8)
    cadencia_dias: int = Field(default=15, ge=1, le=90)
    proxima_actualizacion: str = Field(min_length=8)
    metodo_captura: str = Field(min_length=3)
    eventos: list[EventoRadarRaw] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# AGENTE 02 — TAMIZADOR EJECUTIVO (02_radar_tamizado.json)
# ---------------------------------------------------------------------------
class EventoTamizado(BaseModel):
    id: str = Field(min_length=2)
    fecha: str = Field(min_length=8)
    fuente: str = Field(min_length=2)
    url: str = Field(min_length=10)
    titular: str = Field(min_length=5)
    resumen_factual: str = Field(min_length=20)
    Nivel1_Descripcion: str = Field(min_length=3, description="Macrosector oficial DimCIIU[Nivel1_Descripcion].")
    Nivel4_Descripcion: str = Field(min_length=3, description="Subsector oficial DimCIIU[Nivel4_Descripcion].")
    polaridad: Literal["Positiva", "Negativa", "Mixta"]
    impacto_esperado: str = Field(min_length=15)
    score_impacto_financiero: float = Field(ge=1.0, le=10.0)
    score_alcance_territorial: float = Field(ge=1.0, le=10.0)
    score_horizonte: float = Field(ge=1.0, le=10.0)
    score_relevancia: float = Field(ge=7.0, le=10.0)

    @field_validator("url")
    @classmethod
    def _check_url(cls, v: str) -> str:
        return _validar_url_http(v)


class RadarTamizadoOutput(BaseModel):
    fecha_corte: str = Field(min_length=8)
    umbral_minimo: float = Field(default=7.0, ge=1.0, le=10.0)
    total_evaluados: int = Field(ge=0)
    total_aprobados: int = Field(ge=0)
    total_descartados: int = Field(ge=0)
    eventos_aprobados: list[EventoTamizado] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# AGENTE 03 — FUSIÓN DE EVIDENCIA PBI + RADAR (03_fusion_evidencia.json)
# ---------------------------------------------------------------------------
class HallazgoFusion(BaseModel):
    id: str = Field(min_length=2)
    macrosector_ciiu: str = Field(min_length=3)
    subsector_ciiu: str = Field(min_length=3)
    territorio: str = Field(min_length=2)
    dato_duro_pbi: str = Field(
        min_length=20,
        description="Debe iniciar con '[DATO DURO PBI/SRI]' y contener solo cifras verificadas del modelo PBI/SRI.",
    )
    contexto_radar_verificado: str = Field(
        min_length=20,
        description="Debe iniciar con '[CONTEXTO RADAR VERIFICADO]' e incluir fuente y fecha sin mezclar cifras PBI.",
    )
    relacion_probatoria: Literal[
        "Correlación contextual (causalidad no probada)",
        "Exposición sectorial indirecta (causalidad no probada)",
        "Señal de alerta temprana verificada",
    ]
    citas_radar: list[CitaRadar] = Field(default_factory=list)
    impacto_cuantificado_estimado: str = Field(min_length=10)

    @field_validator("dato_duro_pbi")
    @classmethod
    def _check_dato_duro_tag(cls, v: str) -> str:
        s = str(v or "").strip()
        if "[DATO DURO PBI/SRI]" not in s:
            s = f"[DATO DURO PBI/SRI] {s}"
        return s

    @field_validator("contexto_radar_verificado")
    @classmethod
    def _check_contexto_tag(cls, v: str) -> str:
        s = str(v or "").strip()
        if "[CONTEXTO RADAR VERIFICADO]" not in s:
            s = f"[CONTEXTO RADAR VERIFICADO] {s}"
        return s


class FusionEvidenciaOutput(BaseModel):
    fecha_corte: str = Field(min_length=8)
    filtros_corte: dict[str, Any] = Field(default_factory=dict)
    resumen_corte_pbi: dict[str, Any] = Field(default_factory=dict)
    hallazgos: list[HallazgoFusion] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# AGENTE 04 — ESTRATEGA MCKINSEY (04_matriz_estrategica.json con ponderaciones)
# ---------------------------------------------------------------------------
class _PonderacionMixin(BaseModel):
    peso_pct: float = Field(ge=0.1, le=100.0, description="Peso relativo (%) dentro de su categoría (suma exacta = 100.0%).")
    impacto_1_10: float = Field(ge=1.0, le=10.0, description="Impacto financiero/estratégico en escala 1 a 10.")
    urgencia_o_probabilidad_1_10: float = Field(
        ge=1.0, le=10.0, description="Urgencia de ejecución o probabilidad de ocurrencia en escala 1 a 10."
    )
    score_ponderado: float = Field(
        ge=1.0,
        le=10.0,
        description="Cálculo determinístico: round(impacto_1_10 * 0.6 + urgencia_o_probabilidad_1_10 * 0.4, 2).",
    )
    nivel_prioridad: Literal["CRÍTICO", "ALTO", "MEDIO"] = Field(
        default="ALTO",
        description="Semáforo determinístico: CRÍTICO (>=8.0), ALTO (>=6.5), MEDIO (<6.5).",
    )
    ranking_importancia: int = Field(ge=1, le=20, description="Posición en el ranking de prioridad dentro de la categoría (1 = mayor prioridad).")

    @model_validator(mode="after")
    def _enforzar_score_deterministico(self) -> "_PonderacionMixin":
        esperado = round(self.impacto_1_10 * 0.6 + self.urgencia_o_probabilidad_1_10 * 0.4, 2)
        self.score_ponderado = esperado
        if esperado >= 8.0:
            self.nivel_prioridad = "CRÍTICO"
        elif esperado >= 6.5:
            self.nivel_prioridad = "ALTO"
        else:
            self.nivel_prioridad = "MEDIO"
        return self


class RiesgoCritico(_PonderacionMixin):
    id: str = Field(min_length=2, description="Identificador R1..R5.")
    titulo: str = Field(min_length=5)
    variable_pbi_afectada: str = Field(min_length=3)
    cuantificacion_dato_duro: str = Field(min_length=15)
    probabilidad: Literal["Alta", "Media", "Baja"]
    impacto: Literal["Alto", "Medio", "Bajo"]
    senal_temprana: str = Field(min_length=10)
    evidencia_radar: str = Field(min_length=10)


class OportunidadAltoRetorno(_PonderacionMixin):
    id: str = Field(min_length=2, description="Identificador O1..O5.")
    titulo: str = Field(min_length=5)
    sector_ciiu: str = Field(min_length=3)
    territorio: str = Field(min_length=2)
    tamano_estimado_pbi: str = Field(min_length=10)
    ventana_captura: str = Field(min_length=5)
    evidencia_radar: str = Field(min_length=10)


class MitigacionAccionable(_PonderacionMixin):
    id: str = Field(min_length=2, description="Identificador M1..M5.")
    riesgo_id: str = Field(min_length=2, description="Vínculo 1 a 1 con RiesgoCritico.id.")
    titulo: str = Field(min_length=5)
    accion_concreta: str = Field(min_length=20)
    responsable: str = Field(min_length=3)
    plazo: str = Field(min_length=3)


HorizonteEstrategico = Literal[
    "Corto Plazo (0–90 días)",
    "Mediano Plazo (3–12 meses)",
    "Largo Plazo (12–36 meses)",
]


class EstrategiaProfunda(_PonderacionMixin):
    id: str = Field(min_length=2, description="Identificador E1..E9.")
    horizonte: HorizonteEstrategico
    titulo_ejecutivo: str = Field(min_length=8)
    que_y_por_que_hacerlo: str = Field(
        min_length=80,
        description="Desarrollo extenso anclado a [DATO DURO PBI/SRI] y [CONTEXTO RADAR VERIFICADO].",
    )
    como_hacerlo: str = Field(
        min_length=80,
        description="Pasos operativos detallados y secuencia de ejecución.",
    )
    cuando_hacerlo: str = Field(
        min_length=40,
        description="Cronograma específico, hitos verificables y gatillantes.",
    )
    donde_hacerlo: str = Field(
        min_length=25,
        description="Macrosector/CIIU, Provincia/Cantón, canal o segmento de contribuyentes.",
    )
    kpi_y_responsable: str = Field(
        min_length=25,
        description="Métrica exacta del modelo Power BI (ej. Dif % YTD vs LYTD, % Margen Operativo) y dueño sugerido.",
    )


class MatrizEstrategicaOutput(BaseModel):
    fecha_corte: str = Field(min_length=8)
    sintesis_directiva: str = Field(min_length=40)
    guion_audio_ejecutivo_30s: str = Field(min_length=40)
    conclusiones_ejecutivas_extensas: str = Field(
        min_length=1500,
        description=(
            "Mínimo 4 párrafos densos de análisis cruzado financiero, sectorial y territorial "
            "(350–450 palabras) sustentados en [DATO DURO PBI/SRI] y [CONTEXTO RADAR VERIFICADO]."
        ),
    )
    recomendaciones_directivas_extensas: str = Field(
        min_length=1500,
        description=(
            "Mínimo 4 bloques argumentados para gerencia general/comercial con impacto esperado, "
            "secuencia de ejecución y alerta de riesgo (350–450 palabras)."
        ),
    )
    riesgos_criticos: list[RiesgoCritico] = Field(min_length=5, max_length=5)
    oportunidades_alto_retorno: list[OportunidadAltoRetorno] = Field(min_length=5, max_length=5)
    mitigaciones_accionables: list[MitigacionAccionable] = Field(min_length=5, max_length=5)
    estrategias_profundas: list[EstrategiaProfunda] = Field(min_length=9, max_length=9)
    trazabilidad_fuentes: list[CitaRadar] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validar_cardinalidades_y_vinculos(self) -> "MatrizEstrategicaOutput":
        riesgo_ids = {r.id for r in self.riesgos_criticos}
        mit_refs = {m.riesgo_id for m in self.mitigaciones_accionables}
        if riesgo_ids != mit_refs:
            raise ValueError(
                f"Las 5 mitigaciones deben vincularse 1 a 1 con los 5 riesgos. "
                f"Riesgos={sorted(riesgo_ids)}, Refs={sorted(mit_refs)}"
            )
        conteo_h = {
            "Corto Plazo (0–90 días)": 0,
            "Mediano Plazo (3–12 meses)": 0,
            "Largo Plazo (12–36 meses)": 0,
        }
        for est in self.estrategias_profundas:
            conteo_h[est.horizonte] = conteo_h.get(est.horizonte, 0) + 1
        for h, cnt in conteo_h.items():
            if cnt != 3:
                raise ValueError(
                    f"Se requieren exactamente 3 estrategias en '{h}', encontradas: {cnt}."
                )

        # Verificar suma exacta de peso_pct == 100.0% en cada una de las 4 categorías
        categorias = {
            "riesgos_criticos": self.riesgos_criticos,
            "oportunidades_alto_retorno": self.oportunidades_alto_retorno,
            "mitigaciones_accionables": self.mitigaciones_accionables,
            "estrategias_profundas": self.estrategias_profundas,
        }
        for nombre_cat, lista in categorias.items():
            suma = round(sum(float(x.peso_pct) for x in lista), 2)
            if abs(suma - 100.0) > 0.05:
                raise ValueError(
                    f"La suma de peso_pct en '{nombre_cat}' debe ser exactamente 100.0%, recibido: {suma}%."
                )
        return self
