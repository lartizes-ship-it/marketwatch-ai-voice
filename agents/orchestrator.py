"""
ORQUESTADOR MULTI-AGENTE — Market Watch AI Voice (Fase 2).

Coordina secuencialmente el pipeline desacoplado de 4 agentes:
  1. Agente 01 (Radar Quincenal)     -> data/radar/01_radar_raw.json
  2. Agente 02 (Tamizador Ejecutivo) -> data/radar/02_radar_tamizado.json
  3. Agente 03 (Data Fusion PBI+SRI) -> data/radar/03_fusion_evidencia.json
  4. Agente 04 (Estratega McKinsey)  -> data/radar/04_matriz_estrategica.json

Permite carga instantánea en milisegundos desde disco (`cargar_estado_radar`) para que
Streamlit nunca bloquee el hilo principal al abrir la aplicación.
"""

from __future__ import annotations

import argparse
import time
from pathlib import Path
from typing import Any, Optional

from agents.agent_01_radar import RADAR_RAW_PATH, ejecutar_agente_01_radar, necesita_actualizacion_radar
from agents.agent_02_tamizado import RADAR_TAMIZADO_PATH, ejecutar_agente_02_tamizado
from agents.agent_03_fusion import FUSION_EVIDENCIA_PATH, ejecutar_agente_03_fusion
from agents.agent_04_estrategia import MATRIZ_ESTRATEGICA_PATH, ejecutar_agente_04_estrategia
from agents.pbi_schema import RADAR_DIR
from agents.schemas import (
    FusionEvidenciaOutput,
    MatrizEstrategicaOutput,
    RadarRawOutput,
    RadarTamizadoOutput,
)


def cargar_estado_radar(radar_dir: Path = RADAR_DIR) -> dict[str, Any]:
    """
    Lee los 4 artefactos JSON cacheados en disco en milisegundos sin invocar red ni LLMs.
    """
    estado: dict[str, Any] = {
        "disponible": False,
        "error": None,
        "necesita_actualizacion": necesita_actualizacion_radar(radar_dir / "01_radar_raw.json"),
        "radar_raw": None,
        "radar_tamizado": None,
        "fusion_evidencia": None,
        "matriz_estrategica": None,
    }
    p1 = radar_dir / "01_radar_raw.json"
    p2 = radar_dir / "02_radar_tamizado.json"
    p3 = radar_dir / "03_fusion_evidencia.json"
    p4 = radar_dir / "04_matriz_estrategica.json"

    try:
        if p1.exists():
            estado["radar_raw"] = RadarRawOutput.model_validate_json(p1.read_text(encoding="utf-8"))
        if p2.exists():
            estado["radar_tamizado"] = RadarTamizadoOutput.model_validate_json(p2.read_text(encoding="utf-8"))
        if p3.exists():
            estado["fusion_evidencia"] = FusionEvidenciaOutput.model_validate_json(p3.read_text(encoding="utf-8"))
        if p4.exists():
            estado["matriz_estrategica"] = MatrizEstrategicaOutput.model_validate_json(p4.read_text(encoding="utf-8"))
        estado["disponible"] = all(
            estado[k] is not None
            for k in ("radar_raw", "radar_tamizado", "fusion_evidencia", "matriz_estrategica")
        )
    except Exception as exc:
        estado["disponible"] = False
        estado["error"] = f"{type(exc).__name__}: {exc}"

    return estado


def ejecutar_pipeline_completo(
    force_radar: bool = False,
    df_pbi: Any = None,
    filtros_corte: Optional[dict[str, Any]] = None,
    usar_llm: bool = True,
    radar_dir: Path = RADAR_DIR,
    eventos_inyectados: Optional[list[dict[str, Any]]] = None,
) -> dict[str, Any]:
    """
    Ejecuta el pipeline completo de 4 agentes con telemetría de latencia y validación Pydantic.
    """
    t0 = time.perf_counter()
    radar_dir.mkdir(parents=True, exist_ok=True)
    p1 = radar_dir / "01_radar_raw.json"
    p2 = radar_dir / "02_radar_tamizado.json"
    p3 = radar_dir / "03_fusion_evidencia.json"
    p4 = radar_dir / "04_matriz_estrategica.json"

    t1 = time.perf_counter()
    out_01 = ejecutar_agente_01_radar(
        force=force_radar,
        usar_llm_grounding=usar_llm,
        output_path=p1,
        eventos_inyectados=eventos_inyectados,
    )
    ms_01 = round((time.perf_counter() - t1) * 1000, 1)

    t2 = time.perf_counter()
    out_02 = ejecutar_agente_02_tamizado(
        radar_raw=out_01,
        input_path=p1,
        output_path=p2,
        usar_llm=usar_llm,
    )
    ms_02 = round((time.perf_counter() - t2) * 1000, 1)

    t3 = time.perf_counter()
    out_03 = ejecutar_agente_03_fusion(
        radar_tamizado=out_02,
        df_pbi=df_pbi,
        filtros_corte=filtros_corte,
        input_path=p2,
        output_path=p3,
    )
    ms_03 = round((time.perf_counter() - t3) * 1000, 1)

    t4 = time.perf_counter()
    out_04 = ejecutar_agente_04_estrategia(
        fusion=out_03,
        input_path=p3,
        output_path=p4,
        usar_llm=usar_llm,
    )
    ms_04 = round((time.perf_counter() - t4) * 1000, 1)

    return {
        "ok": True,
        "disponible": True,
        "radar_raw": out_01,
        "radar_tamizado": out_02,
        "fusion_evidencia": out_03,
        "matriz_estrategica": out_04,
        "telemetria_ms": {
            "agent_01_radar": ms_01,
            "agent_02_tamizado": ms_02,
            "agent_03_fusion": ms_03,
            "agent_04_estrategia": ms_04,
            "total": round((time.perf_counter() - t0) * 1000, 1),
        },
        "rutas": {
            "raw": str(p1),
            "tamizado": str(p2),
            "fusion": str(p3),
            "matriz": str(p4),
        },
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Orquestador Multi-Agente Market Watch (Fase 2)")
    parser.add_argument("--force", action="store_true", help="Fuerza actualización del Radar Quincenal.")
    parser.add_argument("--no-llm", action="store_true", help="Ejecuta solo RSS + reglas determinísticas sin LLM.")
    args = parser.parse_args()
    res = ejecutar_pipeline_completo(force_radar=args.force, usar_llm=not args.no_llm)
    print(
        f"[ORCHESTRATOR OK] Raw={len(res['radar_raw'].eventos)} | "
        f"Tamizado={res['radar_tamizado'].total_aprobados} | "
        f"Fusion={len(res['fusion_evidencia'].hallazgos)} | "
        f"Estrategias={len(res['matriz_estrategica'].estrategias_profundas)} | "
        f"Tiempo={res['telemetria_ms']['total']} ms"
    )
