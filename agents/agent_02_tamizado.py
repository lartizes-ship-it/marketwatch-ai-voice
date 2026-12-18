"""
AGENTE 02 — TAMIZADOR EJECUTIVO DE RELEVANCIA SECTORIAL (DimCIIU + Rúbrica 1–10).

Responsabilidades:
  - Consume `data/radar/01_radar_raw.json` y el catálogo real `DimCIIU` cargado con Polars.
  - Evalúa cada noticia con rúbrica cuantitativa 1–10 en 3 ejes:
      (a) Impacto financiero directo en ventas/compras/márgenes (peso 45 %)
      (b) Alcance territorial en Ecuador (peso 30 %)
      (c) Horizonte de afectación operativa/estratégica (peso 25 %)
  - Descarta estrictamente toda noticia con `score_relevancia < 7.0` (cero ruido).
  - Etiqueta cada noticia aprobada con `Nivel1_Descripcion`, `Nivel4_Descripcion`,
    `polaridad` (Positiva/Negativa/Mixta) e `impacto_esperado`.
  - Persiste en `data/radar/02_radar_tamizado.json`.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Optional

import polars as pl
from pydantic import BaseModel, Field

from agents.pbi_schema import (
    RADAR_DIR,
    cargar_catalogo_ciiu_polars,
    crear_cliente_gemini,
    es_fuente_economica_valida,
)
from agents.schemas import EventoRadarRaw, EventoTamizado, RadarRawOutput, RadarTamizadoOutput

RADAR_RAW_PATH = RADAR_DIR / "01_radar_raw.json"
RADAR_TAMIZADO_PATH = RADAR_DIR / "02_radar_tamizado.json"
UMBRAL_RELEVANCIA = 7.0

# Señales léxicas para rúbrica determinística (y respaldo si Gemini no está disponible)
_RE_ALTO_IMPACTO_FIN = re.compile(
    r"(?i)sri|recaudaci[oó]n|ventas|exportaci|importaci|petr[oó]leo|wti|riesgo pa[ií]s|embi|"
    r"tasa|bce|cr[eé]dito|iva|impuesto|arancel|estiaje|el[eé]ctric|apag[oó]n|inflaci[oó]n|"
    r"pib|fmi|construcci[oó]n|camar[oó]n|banano|cacao|combustible|di[eé]sel|margen|millones"
)
_RE_TERRITORIAL_EC = re.compile(
    r"(?i)ecuador|nacional|quito|guayaquil|cuenca|pichincha|guayas|azuay|manab[ií]|"
    r"el oro|manta|machala|ambato|sierra|costa|amazon[ií]a|puerto"
)
_RE_RUIDO_POLITICO = re.compile(
    r"(?i)far[aá]ndula|f[uú]tbol|campeonato|chisme|espect[aá]culo|concurso de belleza|hor[oó]scopo"
)
_RE_POSITIVA = re.compile(
    r"(?i)crece|crecimiento|r[eé]cord|aumenta|super[aá]vit|expansi[oó]n|inversi[oó]n|"
    r"sube export|baja riesgo pa[ií]s|recuperaci[oó]n|impulsa|desembolso|acuerdo comercial"
)
_RE_NEGATIVA = re.compile(
    r"(?i)cae|ca[ií]da|contracci[oó]n|d[eé]ficit|estiaje|apag[oó]n|crisis|riesgo|alza de costos|"
    r"desaceler|arancel|morosidad|sequ[ií]a|recorte|p[eé]rdida|inseguridad|desplome"
)


class _EvaluacionEventoLLM(BaseModel):
    id: str
    Nivel1_Descripcion: str
    Nivel4_Descripcion: str
    polaridad: str
    impacto_esperado: str
    score_impacto_financiero: float = Field(ge=1.0, le=10.0)
    score_alcance_territorial: float = Field(ge=1.0, le=10.0)
    score_horizonte: float = Field(ge=1.0, le=10.0)


class _LoteEvaluacionLLM(BaseModel):
    evaluaciones: list[_EvaluacionEventoLLM]


def _construir_indice_ciiu_polars() -> tuple[list[str], dict[str, list[str]]]:
    """Construye índice rápido Macrosector -> Subsectores Nivel4 desde Polars."""
    df = cargar_catalogo_ciiu_polars()
    if df.is_empty():
        default_n1 = "Comercio Al Por Mayor Y Al Por Menor; Reparación De Vehículos Automotores Y Motocicletas."
        return [default_n1], {default_n1: ["Venta Al Por Mayor De Otros Productos."]}

    agg = (
        df.filter(pl.col("actividad").is_not_null() & (pl.col("actividad") != "Sin Info"))
        .group_by(["actividad", "nivel_4"])
        .agg(pl.col("total_referencial").sum().alias("vol"))
        .sort(["actividad", "vol"], descending=[False, True])
    )
    mapa: dict[str, list[str]] = {}
    for row in agg.iter_rows(named=True):
        n1 = str(row["actividad"]).strip()
        n4 = str(row["nivel_4"] or "").strip()
        if not n1:
            continue
        mapa.setdefault(n1, [])
        if n4 and n4 not in mapa[n1]:
            mapa[n1].append(n4)
    return list(mapa.keys()), mapa


def _resolver_nivel1_nivel4(
    candidato_n1: str,
    texto_evento: str,
    macrosectores: list[str],
    mapa_n4: dict[str, list[str]],
) -> tuple[str, str]:
    """Garantiza que Nivel1 y Nivel4 correspondan exactamente al catálogo real DimCIIU."""
    n1_elegido = candidato_n1 if candidato_n1 in mapa_n4 else ""
    if not n1_elegido:
        cand_low = candidato_n1.lower()
        for m in macrosectores:
            if cand_low and (cand_low in m.lower() or m.lower() in cand_low):
                n1_elegido = m
                break
    if not n1_elegido:
        n1_elegido = macrosectores[0]

    subsectores = mapa_n4.get(n1_elegido) or [n1_elegido]
    # Buscar coincidencia léxica con subsector real Nivel 4
    tokens = {t for t in re.findall(r"[a-zA-Záéíóúñ]{5,}", texto_evento.lower())}
    mejor_n4 = subsectores[0]
    mejor_hits = 0
    for s4 in subsectores[:40]:
        s4_low = s4.lower()
        hits = sum(1 for tok in tokens if tok in s4_low)
        if hits > mejor_hits:
            mejor_hits = hits
            mejor_n4 = s4
    return n1_elegido, mejor_n4


def _evaluar_evento_deterministico(
    ev: EventoRadarRaw,
    macrosectores: list[str],
    mapa_n4: dict[str, list[str]],
) -> tuple[float, float, float, float, str, str, str, str]:
    """Rúbrica cuantitativa 1–10 determinística libre de ruido."""
    texto = f"{ev.titular} {ev.resumen_factual} {ev.categoria_macro}"
    if _RE_RUIDO_POLITICO.search(texto):
        return 2.0, 3.0, 2.0, 2.3, macrosectores[0], (mapa_n4[macrosectores[0]][0]), "Mixta", "Sin impacto financiero directo."

    hits_fin = len(_RE_ALTO_IMPACTO_FIN.findall(texto))
    hits_ter = len(_RE_TERRITORIAL_EC.findall(texto))

    s_fin = min(10.0, round(5.2 + hits_fin * 1.15, 2))
    s_ter = min(10.0, round(5.5 + hits_ter * 1.25, 2))
    s_hor = 8.4 if hits_fin >= 2 else (7.2 if hits_fin == 1 else 5.5)

    score_total = round(s_fin * 0.45 + s_ter * 0.30 + s_hor * 0.25, 2)

    n1_cand = ev.macrosectores_relacionados[0] if ev.macrosectores_relacionados else macrosectores[0]
    n1, n4 = _resolver_nivel1_nivel4(n1_cand, texto, macrosectores, mapa_n4)

    pos = len(_RE_POSITIVA.findall(texto))
    neg = len(_RE_NEGATIVA.findall(texto))
    if pos > neg:
        polaridad = "Positiva"
        impacto = f"Impulso potencial en volumen de ventas y liquidez para {n1[:60]}."
    elif neg > pos:
        polaridad = "Negativa"
        impacto = f"Presión sobre costos operativos, margen bruto o demanda en {n1[:60]}."
    else:
        polaridad = "Mixta"
        impacto = f"Efecto diferenciado en ventas, compras y márgenes operativos de {n1[:60]}."

    return s_fin, s_ter, s_hor, score_total, n1, n4, polaridad, impacto


def _evaluar_lote_gemini(
    eventos: list[EventoRadarRaw],
    macrosectores: list[str],
    mapa_n4: dict[str, list[str]],
) -> dict[str, _EvaluacionEventoLLM]:
    """Evalúa relevancia y taxonomía CIIU con Gemini estructurado (fallback seguro si falla)."""
    client, modelo = crear_cliente_gemini()
    if client is None or not eventos:
        return {}

    try:
        from google.genai import types

        resumen_catalogo = [
            {"Nivel1_Descripcion": m, "ejemplos_Nivel4": (mapa_n4.get(m) or [])[:4]}
            for m in macrosectores[:15]
        ]
        payload_ev = [
            {
                "id": e.id,
                "fecha": e.fecha,
                "fuente": e.fuente,
                "titular": e.titular,
                "resumen_factual": e.resumen_factual[:260],
            }
            for e in eventos[:20]
        ]
        system_inst = (
            "Eres el Agente Tamizador Ejecutivo de Market Watch Ecuador. "
            "Evalúa cada noticia con rigor financiero McKinsey (escala 1.0 a 10.0) en:\n"
            "1) score_impacto_financiero: impacto directo en ventas, compras, exportaciones o margen operativo.\n"
            "2) score_alcance_territorial: alcance sobre provincias/cantones económicos clave de Ecuador.\n"
            "3) score_horizonte: relevancia operativa en los próximos 0 a 24 meses.\n"
            "Descalifica con puntajes bajos (<6.0) cualquier ruido político sin efecto económico directo. "
            "Asigna EXACTAMENTE un Nivel1_Descripcion y Nivel4_Descripcion del catálogo provisto, "
            "polaridad estricta ('Positiva', 'Negativa' o 'Mixta') e impacto_esperado concreto."
        )
        prompt = (
            f"CATÁLOGO REAL DimCIIU:\n{json.dumps(resumen_catalogo, ensure_ascii=False)}\n\n"
            f"NOTICIAS A TAMIZAR:\n{json.dumps(payload_ev, ensure_ascii=False)}"
        )
        resp = client.models.generate_content(
            model=modelo,
            contents=prompt,
            config=types.GenerateContentConfig(
                system_instruction=system_inst,
                temperature=0.0,
                response_mime_type="application/json",
                response_schema=_LoteEvaluacionLLM,
            ),
        )
        lote = _LoteEvaluacionLLM.model_validate_json((resp.text or "").strip())
        return {ev.id: ev for ev in lote.evaluaciones}
    except Exception:
        return {}


def ejecutar_agente_02_tamizado(
    radar_raw: Optional[RadarRawOutput] = None,
    input_path: Path = RADAR_RAW_PATH,
    output_path: Path = RADAR_TAMIZADO_PATH,
    umbral: float = UMBRAL_RELEVANCIA,
    usar_llm: bool = True,
) -> RadarTamizadoOutput:
    """Ejecuta el Tamizado Ejecutivo descartando todo evento con score < 7.0."""
    if radar_raw is None:
        radar_raw = RadarRawOutput.model_validate_json(input_path.read_text(encoding="utf-8"))

    macrosectores, mapa_n4 = _construir_indice_ciiu_polars()
    evals_llm = _evaluar_lote_gemini(radar_raw.eventos, macrosectores, mapa_n4) if usar_llm else {}

    aprobados: list[EventoTamizado] = []
    descartados = 0

    for ev in radar_raw.eventos:
        # Filtrar medios locales extranjeros sin relevancia económica para Ecuador
        if not es_fuente_economica_valida(ev.fuente, ev.url):
            descartados += 1
            continue

        llm_ev = evals_llm.get(ev.id)
        if llm_ev is not None:
            s_fin = float(llm_ev.score_impacto_financiero)
            s_ter = float(llm_ev.score_alcance_territorial)
            s_hor = float(llm_ev.score_horizonte)
            score_total = round(s_fin * 0.45 + s_ter * 0.30 + s_hor * 0.25, 2)
            n1, n4 = _resolver_nivel1_nivel4(
                llm_ev.Nivel1_Descripcion, f"{ev.titular} {llm_ev.Nivel4_Descripcion}", macrosectores, mapa_n4
            )
            if llm_ev.Nivel4_Descripcion in (mapa_n4.get(n1) or []):
                n4 = llm_ev.Nivel4_Descripcion
            pol = llm_ev.polaridad if llm_ev.polaridad in ("Positiva", "Negativa", "Mixta") else "Mixta"
            imp = str(llm_ev.impacto_esperado or "").strip()
            if len(imp) < 15:
                imp = f"Impacto sectorial relevante en ventas y márgenes de {n1[:60]}."
        else:
            s_fin, s_ter, s_hor, score_total, n1, n4, pol, imp = _evaluar_evento_deterministico(
                ev, macrosectores, mapa_n4
            )

        if score_total < umbral:
            descartados += 1
            continue

        aprobados.append(
            EventoTamizado(
                id=ev.id,
                fecha=ev.fecha,
                fuente=ev.fuente,
                url=ev.url,
                titular=ev.titular,
                resumen_factual=ev.resumen_factual,
                Nivel1_Descripcion=n1,
                Nivel4_Descripcion=n4,
                polaridad=pol,  # type: ignore[arg-type]
                impacto_esperado=imp,
                score_impacto_financiero=s_fin,
                score_alcance_territorial=s_ter,
                score_horizonte=s_hor,
                score_relevancia=score_total,
            )
        )

    aprobados.sort(key=lambda x: x.score_relevancia, reverse=True)
    resultado = RadarTamizadoOutput(
        fecha_corte=radar_raw.fecha_corte,
        umbral_minimo=umbral,
        total_evaluados=len(radar_raw.eventos),
        total_aprobados=len(aprobados),
        total_descartados=descartados,
        eventos_aprobados=aprobados,
    )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(resultado.model_dump(), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return resultado


if __name__ == "__main__":
    out = ejecutar_agente_02_tamizado()
    print(
        f"[Agente 02] Evaluados={out.total_evaluados} | Aprobados(>={out.umbral_minimo})={out.total_aprobados} | "
        f"Descartados={out.total_descartados}"
    )
