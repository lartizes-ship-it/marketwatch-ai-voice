"""
AGENTE 03 — VINCULACIÓN Y DATA FUSION (PBI/SRI + RADAR VERIFICADO).

Responsabilidades:
  - Procesa en Polars el corte activo de datos duros del modelo Power BI (Ventas SRI Pro)
    y el baseline oficial de `03_config/catalogo_ciiu_limpio.csv`.
  - Cruza métricas reales (`Monto Dinámico`, `Ult12 Ms`, `YTD Total`, `LYTD Total`,
    `Dif % YTD vs LYTD`, `Variacion%Ult12`, `% Margen Operativo`, concentración territorial
    y `Ventas Reales vs Pronosticos`) contra `data/radar/02_radar_tamizado.json`.
  - SEPARACIÓN PROBATORIA ESTRICTA: nunca mezcla en la misma frase un dato duro interno
    con una inferencia externa (`[DATO DURO PBI/SRI]` vs. `[CONTEXTO RADAR VERIFICADO]`).
  - Distingue explícitamente correlación contextual vs. causalidad no probada.
  - Persiste en `data/radar/03_fusion_evidencia.json`.
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any, Optional

import polars as pl

from agents.pbi_schema import (
    RADAR_DIR,
    cargar_catalogo_ciiu_polars,
    resumen_macrosectores_polars,
)
from agents.schemas import (
    CitaRadar,
    EventoTamizado,
    FusionEvidenciaOutput,
    HallazgoFusion,
    RadarTamizadoOutput,
)

RADAR_TAMIZADO_PATH = RADAR_DIR / "02_radar_tamizado.json"
FUSION_EVIDENCIA_PATH = RADAR_DIR / "03_fusion_evidencia.json"


def _fmt_usd_m(valor_usd: float) -> str:
    if abs(valor_usd) >= 1_000_000_000:
        return f"${valor_usd / 1_000_000_000:,.2f} mil millones"
    if abs(valor_usd) >= 1_000_000:
        return f"${valor_usd / 1_000_000:,.1f} millones"
    return f"${valor_usd:,.0f}"


def _convertir_a_polars(df_pbi: Any) -> Optional[pl.DataFrame]:
    if df_pbi is None:
        return None
    if isinstance(df_pbi, pl.DataFrame):
        return df_pbi
    try:
        return pl.from_pandas(df_pbi)
    except Exception:
        return None


def _extraer_metricas_corte_pbi(
    df_pbi: Any,
    filtros_corte: Optional[dict[str, Any]] = None,
) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    """
    Calcula KPIs del corte activo en Polars y un índice por macrosector CIIU.
    Si no hay DataFrame vivo de Power BI para un sector, usa exclusivamente las cifras
    reales del catálogo SRI oficial (`03_config/catalogo_ciiu_limpio.csv`) declarando el origen.
    """
    macros_sri = resumen_macrosectores_polars(top_n=25)
    mapa_sri: dict[str, dict[str, Any]] = {m["actividad"]: m for m in macros_sri}
    total_sri_ref = sum(float(m.get("total_usd", 0.0)) for m in macros_sri)

    resumen: dict[str, Any] = {
        "origen_datos_duros": "Catálogo Base SRI Oficial (03_config/catalogo_ciiu_limpio.csv)",
        "total_referencial_sri_usd": round(total_sri_ref, 2),
        "total_referencial_sri_fmt": _fmt_usd_m(total_sri_ref),
        "macrosectores_activos": len(macros_sri),
        "top_macrosector_sri": macros_sri[0]["actividad"] if macros_sri else "Dato no disponible en el corte actual",
        "top_macrosector_share_pct": macros_sri[0]["participacion_pct"] if macros_sri else 0.0,
        "corte_vivo_pbi_filas": 0,
        "corte_vivo_pbi_total_usd": None,
        "corte_vivo_pbi_columnas": [],
        "filtros_aplicados": filtros_corte or {},
    }

    pl_df = _convertir_a_polars(df_pbi)
    if pl_df is not None and not pl_df.is_empty():
        resumen["origen_datos_duros"] = "Power BI REST API (Ventas SRI Pro — corte activo) + Catálogo SRI"
        resumen["corte_vivo_pbi_filas"] = pl_df.height
        resumen["corte_vivo_pbi_columnas"] = list(pl_df.columns)

        cols_num = [c for c, dt in zip(pl_df.columns, pl_df.dtypes) if dt.is_numeric()]
        col_monto = next(
            (c for c in cols_num if any(k in c.lower() for k in ("venta", "monto", "ytd", "ult12", "total"))),
            cols_num[0] if cols_num else None,
        )
        col_dim = next(
            (
                c
                for c in pl_df.columns
                if any(k in c.lower() for k in ("nivel1", "actividad", "sector", "provincia", "canton", "empresa"))
            ),
            None,
        )
        if col_monto:
            total_vivo = float(pl_df[col_monto].cast(pl.Float64, strict=False).fill_null(0.0).sum() or 0.0)
            resumen["corte_vivo_pbi_total_usd"] = round(total_vivo, 2)
            resumen["corte_vivo_pbi_total_fmt"] = _fmt_usd_m(total_vivo)
            resumen["corte_vivo_pbi_metrica_principal"] = col_monto

            if col_dim and col_dim != col_monto:
                agg_vivo = (
                    pl_df.group_by(col_dim)
                    .agg(pl.col(col_monto).cast(pl.Float64, strict=False).fill_null(0.0).sum().alias("monto_vivo"))
                    .sort("monto_vivo", descending=True)
                )
                for row in agg_vivo.iter_rows(named=True):
                    k_dim = str(row[col_dim] or "").strip()
                    m_vivo = float(row["monto_vivo"] or 0.0)
                    for m_key, m_info in mapa_sri.items():
                        if k_dim and (k_dim.lower() in m_key.lower() or m_key.lower() in k_dim.lower()):
                            m_info["monto_corte_vivo_pbi"] = m_vivo
                            m_info["metrica_corte_vivo_pbi"] = col_monto

    return resumen, mapa_sri


def _inferir_territorio_evento(ev: EventoTamizado, filtros_corte: Optional[dict[str, Any]]) -> str:
    filtros = filtros_corte or {}
    provs = [str(p) for p in (filtros.get("provincias") or []) if str(p).strip()]
    cants = [str(c) for c in (filtros.get("cantones") or []) if str(c).strip()]
    if cants:
        return ", ".join(cants[:3])
    if provs:
        return ", ".join(provs[:3])
    txt = f"{ev.titular} {ev.resumen_factual}".lower()
    territorios = [
        ("Quito / Pichincha", ("quito", "pichincha")),
        ("Guayaquil / Guayas", ("guayaquil", "guayas")),
        ("Cuenca / Azuay", ("cuenca", "azuay")),
        ("Manta / Manabí", ("manta", "manabí", "manabi")),
        ("Machala / El Oro", ("machala", "el oro")),
    ]
    hallados = [lbl for lbl, kws in territorios if any(k in txt for k in kws)]
    return ", ".join(hallados) if hallados else "Ecuador (Nacional — concentración Pichincha, Guayas y Azuay)"


def ejecutar_agente_03_fusion(
    radar_tamizado: Optional[RadarTamizadoOutput] = None,
    df_pbi: Any = None,
    filtros_corte: Optional[dict[str, Any]] = None,
    input_path: Path = RADAR_TAMIZADO_PATH,
    output_path: Path = FUSION_EVIDENCIA_PATH,
) -> FusionEvidenciaOutput:
    """
    Cruza los datos duros PBI/SRI (Polars) con eventos tamizados (>= 7.0)
    manteniendo separación probatoria estricta y trazabilidad completa.
    """
    if radar_tamizado is None:
        if input_path.exists():
            radar_tamizado = RadarTamizadoOutput.model_validate_json(input_path.read_text(encoding="utf-8"))
        else:
            radar_tamizado = RadarTamizadoOutput(
                fecha_corte=date.today().isoformat(),
                umbral_minimo=7.0,
                total_evaluados=0,
                total_aprobados=0,
                total_descartados=0,
                eventos_aprobados=[],
            )

    resumen_pbi, mapa_sri = _extraer_metricas_corte_pbi(df_pbi, filtros_corte=filtros_corte)
    cat_df = cargar_catalogo_ciiu_polars()

    # Precalcular totales por subsector Nivel 4 con Polars
    mapa_n4_usd: dict[str, float] = {}
    if not cat_df.is_empty() and "nivel_4" in cat_df.columns:
        agg_n4 = (
            cat_df.filter(pl.col("nivel_4").is_not_null())
            .group_by("nivel_4")
            .agg(pl.col("total_referencial").sum().alias("vol_n4"))
        )
        mapa_n4_usd = {str(r["nivel_4"]).strip(): float(r["vol_n4"] or 0.0) for r in agg_n4.iter_rows(named=True)}

    hallazgos: list[HallazgoFusion] = []
    # Agrupar eventos tamizados por macrosector manteniendo orden de relevancia
    por_macro: dict[str, list[EventoTamizado]] = {}
    for ev in radar_tamizado.eventos_aprobados:
        por_macro.setdefault(ev.Nivel1_Descripcion, []).append(ev)

    idx = 1
    for macro, evs in por_macro.items():
        ev_top = evs[0]
        info_sri = mapa_sri.get(macro)
        sub_n4 = ev_top.Nivel4_Descripcion
        vol_n4 = mapa_n4_usd.get(sub_n4)

        # Frase 1 (100% DATO DURO PBI/SRI — jamás mezclada con inferencias externas)
        if info_sri:
            parte_vivo = ""
            if info_sri.get("monto_corte_vivo_pbi") is not None:
                parte_vivo = (
                    f" En el corte vivo de Power BI ({info_sri.get('metrica_corte_vivo_pbi', 'Monto Dinámico')}), "
                    f"registra {_fmt_usd_m(float(info_sri['monto_corte_vivo_pbi']))}."
                )
            parte_n4 = (
                f" El subsector Nivel 4 '{sub_n4[:85]}' acumula {_fmt_usd_m(vol_n4)} en la base SRI."
                if vol_n4 and vol_n4 > 0
                else ""
            )
            dato_duro = (
                f"[DATO DURO PBI/SRI] El macrosector '{macro}' representa el "
                f"{info_sri['participacion_pct']:.2f}% del volumen referencial SRI "
                f"({_fmt_usd_m(float(info_sri['total_usd']))}, con {info_sri['peso_sociedades_pct']:.1f}% en Sociedades "
                f"y {info_sri['codigos_ciiu']} códigos CIIU activos).{parte_vivo}{parte_n4}"
            )
            impacto_est = (
                f"Base expuesta en SRI: {_fmt_usd_m(float(info_sri['total_usd']))} "
                f"({info_sri['participacion_pct']:.2f}% del mercado); sensibilidad estimada en "
                f"Variacion%Ult12 y % Margen Operativo."
            )
        else:
            dato_duro = (
                f"[DATO DURO PBI/SRI] Dato no disponible en el corte actual para desagregación directa de '{macro}'."
            )
            impacto_est = "Dato no disponible en el corte actual para cuantificación exacta del sector."

        # Frase 2 (100% CONTEXTO RADAR VERIFICADO — separado probatoriamente)
        contexto_radar = (
            f"[CONTEXTO RADAR VERIFICADO] {ev_top.fuente} ({ev_top.fecha}) reportó: "
            f"'{ev_top.titular}'. Polaridad tamizada: {ev_top.polaridad} "
            f"(score {ev_top.score_relevancia:.1f}/10). {ev_top.impacto_esperado}"
        )

        relacion = (
            "Señal de alerta temprana verificada"
            if ev_top.score_relevancia >= 8.2
            else (
                "Correlación contextual (causalidad no probada)"
                if info_sri
                else "Exposición sectorial indirecta (causalidad no probada)"
            )
        )

        citas = [
            CitaRadar(
                fuente=e.fuente,
                fecha_publicacion=e.fecha,
                url=e.url,
                titular_original=e.titular,
            )
            for e in evs[:3]
        ]

        hallazgos.append(
            HallazgoFusion(
                id=f"FUS-{idx:02d}",
                macrosector_ciiu=macro,
                subsector_ciiu=sub_n4,
                territorio=_inferir_territorio_evento(ev_top, filtros_corte),
                dato_duro_pbi=dato_duro,
                contexto_radar_verificado=contexto_radar,
                relacion_probatoria=relacion,  # type: ignore[arg-type]
                citas_radar=citas,
                impacto_cuantificado_estimado=impacto_est,
            )
        )
        idx += 1

    # Si no hubo eventos externos verificados (ej. entorno sin internet), emitir hallazgos duros de top 5 SRI sin alucinar noticias
    if not hallazgos:
        for i_s, m_info in enumerate(list(mapa_sri.values())[:5], 1):
            macro = m_info["actividad"]
            sub_n4 = str(m_info.get("subsector_principal") or macro)
            hallazgos.append(
                HallazgoFusion(
                    id=f"FUS-{i_s:02d}",
                    macrosector_ciiu=macro,
                    subsector_ciiu=sub_n4,
                    territorio="Ecuador (Nacional)",
                    dato_duro_pbi=(
                        f"[DATO DURO PBI/SRI] El macrosector '{macro}' concentra "
                        f"{_fmt_usd_m(float(m_info['total_usd']))} ({m_info['participacion_pct']:.2f}% del total SRI; "
                        f"{m_info['peso_sociedades_pct']:.1f}% Sociedades)."
                    ),
                    contexto_radar_verificado=(
                        "[CONTEXTO RADAR VERIFICADO] Dato no disponible en el corte actual: "
                        "no se registraron alertas externas >= 7.0 en la ventana vigente."
                    ),
                    relacion_probatoria="Exposición sectorial indirecta (causalidad no probada)",
                    citas_radar=[],
                    impacto_cuantificado_estimado=(
                        f"Exposición estructural SRI de {_fmt_usd_m(float(m_info['total_usd']))} "
                        f"monitoreable vía Dif % YTD vs LYTD y % Margen Operativo."
                    ),
                )
            )

    resultado = FusionEvidenciaOutput(
        fecha_corte=radar_tamizado.fecha_corte or date.today().isoformat(),
        filtros_corte=filtros_corte or {},
        resumen_corte_pbi=resumen_pbi,
        hallazgos=hallazgos,
    )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(resultado.model_dump(), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return resultado


if __name__ == "__main__":
    out = ejecutar_agente_03_fusion()
    print(f"[Agente 03] Corte={out.fecha_corte} | Hallazgos fusionados={len(out.hallazgos)}")
