"""
Market Watch · Inteligencia de Mercado (Power BI + Gemini IA) — Flujo Vertical 100 % Ancho.

Estructura estricta en 5 bloques verticales apilados (sin columnas 70/30):
  1. Cabecera Market Watch (título, badges de filtros, selector de 14 páginas PBIR, `🧹 Limpiar filtros`).
  2. Power BI vivo al 100 % de ancho (`height=780`, JS SDK + respaldo Iframe Directo).
  3. Copiloto de Gemini IA al 100 % de ancho (controles en Fila 1, Micrófono/Chat/4 Demos en Fila 2, Voz+Resumen+Sync en Fila 3).
  4. Panel Analítico con 3 Gráficos Grandes (`height=430`, leyenda horizontal inferior obligatoria).
  5. Informe Ejecutivo al 100 % de ancho en 3 pestañas (`📑 Informe Ejecutivo`, `📊 Tabla de Datos`, `🔍 Auditoría DAX`).
"""

from __future__ import annotations

import asyncio
import base64
import concurrent.futures
import hashlib
import html
import importlib.util
import io
import json
import os
import re
import sys
import time
import unicodedata
from pathlib import Path
from typing import Any, Optional

import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st
import streamlit.components.v1 as components
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")


def _sincronizar_streamlit_secrets_a_env() -> None:
    """Inyecta claves string de st.secrets (Streamlit Cloud) en os.environ sin alterar .env local."""
    try:
        secrets_obj = getattr(st, "secrets", None)
        if secrets_obj is None:
            return
        for k, v in dict(secrets_obj).items():
            if isinstance(v, (str, int, float, bool)):
                os.environ.setdefault(str(k), str(v))
    except Exception:
        pass


_sincronizar_streamlit_secrets_a_env()
# Acceso directo habilitado temporalmente para demo en vivo (blindaje AppSec interno 100 % activo).
# Valor por defecto sin variable: "false". Para reactivar el gate de login, usar:
# REQUIRE_LOGIN = os.getenv("MW_REQUIRE_LOGIN", "false").strip().lower() == "true"
_ = os.getenv("MW_REQUIRE_LOGIN", "false")
REQUIRE_LOGIN = False

MOTOR_PATH = BASE_DIR / "04_motor_voz_gemini.py"
EXPORTADOR_PATH = BASE_DIR / "06_exportador_informes.py"
SEGURIDAD_PATH = BASE_DIR / "07_seguridad_blindaje.py"

_PALETA_PLOTLY = [
    "#1D4ED8",  # Azul ejecutivo
    "#8B1E3F",  # Borgoña Market Watch
    "#0D9488",  # Verde petróleo
    "#D97706",  # Ámbar corporativo
    "#4F46E5",  # Índigo
    "#64748B",  # Pizarra
]
_VERDES_BRECHA = ["#059669", "#10B981", "#0D9488", "#16A34A", "#047857"]
_ROJOS_BRECHA = ["#E11D48", "#8B1E3F", "#DC2626", "#F43F5E", "#BE123C"]

st.set_page_config(
    page_title="Market Watch · Inteligencia de Mercado (Ventas SRI Pro)",
    page_icon=":material/analytics:",
    layout="wide",
    initial_sidebar_state="collapsed",
)

# CSS Corporativo Claro Minimalista (Porcelana #F8FAFC + Blanco #FFFFFF + Borgoña #8B1E3F + Azul #1D4ED8)
st.html(
    """
    <style>
        .stApp {
            background-color: #F8FAFC !important;
            color: #0F172A !important;
        }
        .stDeployButton,
        [data-testid="stAppDeployButton"] {
            display: none !important;
        }
        header[data-testid="stHeader"] {
            background: transparent !important;
            color: #0F172A !important;
        }
        header[data-testid="stHeader"] button,
        header[data-testid="stHeader"] svg,
        [data-testid="stSidebarCollapsedControl"] button,
        [data-testid="stSidebarCollapsedControl"] svg {
            color: #334155 !important;
            fill: #334155 !important;
        }
        .block-container {
            padding-top: 0.8rem !important;
            padding-bottom: 1.4rem !important;
            padding-left: 0.6rem !important;
            padding-right: 0.6rem !important;
            max-width: 100% !important;
        }
        div[data-testid="stVerticalBlock"] > div {
            gap: 0.65rem;
        }
        div[data-testid="stVerticalBlockBorderWrapper"] {
            background-color: #FFFFFF !important;
            border: 1px solid #E2E8F0 !important;
            border-radius: 14px !important;
            box-shadow: 0 2px 10px rgba(15, 23, 42, 0.04) !important;
            padding: 18px !important;
        }
        .mw-top-bar-title {
            font-size: 1.18rem;
            font-weight: 700;
            letter-spacing: -0.015em;
            color: #0F172A !important;
            margin: 0;
            padding-left: 2.2rem;
        }
        .mw-top-bar-sub {
            font-size: 0.84rem;
            color: #475569 !important;
            font-weight: 500;
        }
        .mw-copilot-bar {
            border-top: 3px solid #8B1E3F;
            padding-top: 0.25rem;
            margin-bottom: 0.2rem;
        }
        .mw-badge {
            display: inline-block;
            padding: 0.2rem 0.68rem;
            border-radius: 999px;
            font-size: 0.76rem;
            font-weight: 600;
            background: #EFF6FF;
            color: #1D4ED8;
            border: 1px solid #BFDBFE;
        }
        .mw-badge-ok {
            background: #ECFDF5;
            color: #047857;
            border: 1px solid #A7F3D0;
        }
        .mw-badge-brand {
            background: #FDF2F5;
            color: #8B1E3F;
            border: 1px solid #FBCFE8;
        }
        .mw-section-title {
            font-size: 1.08rem;
            font-weight: 700;
            letter-spacing: -0.01em;
            color: #0F172A !important;
            margin: 0.45rem 0 0.25rem 0;
        }
        .mw-sem-card {
            border-radius: 12px;
            padding: 0.9rem 1.05rem;
            border: 1px solid #E2E8F0;
            height: 100%;
            box-shadow: 0 1px 4px rgba(15, 23, 42, 0.03);
            overflow-wrap: break-word;
            word-wrap: break-word;
            overflow: hidden;
        }
        .mw-sem-card li {
            overflow-wrap: break-word;
            word-wrap: break-word;
            overflow: hidden;
        }
        .mw-sem-op { background: #F0FDF4; border-left: 4px solid #10B981; }
        .mw-sem-ri { background: #FFF1F2; border-left: 4px solid #E11D48; }
        .mw-sem-es { background: #EFF6FF; border-left: 4px solid #2563EB; }
        .mw-sem-mi { background: #FFFBEB; border-left: 4px solid #D97706; }
        .mw-sem-co { background: #FFFFFF; border-left: 4px solid #8B1E3F; }
        .mw-sem-hdr {
            font-size: 0.95rem;
            font-weight: 700;
            margin-bottom: 0.45rem;
        }
        .mw-clr-op { color: #065F46; }
        .mw-clr-ri { color: #9F1239; }
        .mw-clr-es { color: #1E40AF; }
        .mw-clr-mi { color: #92400E; }
        .mw-clr-co { color: #0F172A; }
        /* Co-Branding Ejecutivo: Market Watch (#9E2A2B/#7A7A7A) × AI Studio — Human Prime (#0D0E12/#D4AF37) */
        .mw-cobrand-banner {
            display: flex;
            flex-wrap: wrap;
            align-items: center;
            justify-content: space-between;
            gap: 1rem;
            background: #FFFFFF;
            border: 1px solid #E2E8F0;
            border-bottom: 3px solid #D4AF37;
            border-radius: 14px;
            padding: 0.75rem 1.25rem;
            box-shadow: 0 3px 14px rgba(15, 23, 42, 0.05);
            margin-bottom: 0.55rem;
        }
        .mw-brand-left {
            display: flex;
            align-items: center;
            gap: 0.95rem;
        }
        .mw-brand-left img {
            height: 62px;
            width: auto;
            object-fit: contain;
            border-radius: 8px;
        }
        .mw-brand-title-block {
            border-left: 3px solid #9E2A2B;
            padding-left: 0.85rem;
        }
        .mw-brand-main {
            font-size: 1.18rem;
            font-weight: 800;
            color: #9E2A2B;
            letter-spacing: -0.02em;
            line-height: 1.15;
        }
        .mw-brand-sub {
            font-size: 0.82rem;
            color: #7A7A7A;
            font-weight: 600;
            margin-top: 2px;
        }
        .mw-brand-right {
            display: flex;
            align-items: center;
            gap: 0.75rem;
            background: #0D0E12;
            border: 1px solid #D4AF37;
            border-radius: 12px;
            padding: 0.45rem 0.9rem;
        }
        .mw-brand-right img {
            height: 44px;
            width: auto;
            object-fit: contain;
            border-radius: 6px;
        }
        .mw-ai-caption {
            font-size: 0.72rem;
            color: #F5E6C4;
            font-weight: 600;
            line-height: 1.25;
            text-align: right;
        }
        .mw-ai-caption span {
            color: #D4AF37;
            font-weight: 700;
            letter-spacing: 0.02em;
        }
        @keyframes mw-gold-pulse {
            0% { box-shadow: 0 0 0 0 rgba(212, 175, 55, 0.75); opacity: 1; }
            70% { box-shadow: 0 0 0 9px rgba(212, 175, 55, 0); opacity: 0.85; }
            100% { box-shadow: 0 0 0 0 rgba(212, 175, 55, 0); opacity: 1; }
        }
        .mw-voice-status {
            display: inline-flex;
            align-items: center;
            gap: 0.45rem;
            padding: 0.22rem 0.72rem;
            border-radius: 999px;
            background: #0D0E12;
            color: #F5E6C4;
            border: 1px solid #D4AF37;
            font-size: 0.74rem;
            font-weight: 600;
        }
        .mw-pulse-dot {
            width: 9px;
            height: 9px;
            border-radius: 50%;
            background: #D4AF37;
            display: inline-block;
            animation: mw-gold-pulse 2.2s infinite;
        }
        .mw-pulse-dot.listening {
            background: #F5E6C4;
            animation: mw-gold-pulse 0.9s infinite;
        }
        .mw-est-card {
            background: #FFFFFF;
            border: 1px solid #E2E8F0;
            border-top: 3px solid #D4AF37;
            border-radius: 12px;
            padding: 0.85rem 1rem;
            margin-bottom: 0.6rem;
            font-size: 0.86rem;
            line-height: 1.45;
            overflow-wrap: break-word;
        }
        button[kind="secondary"],
        button[data-testid="stBaseButton-secondary"],
        div[data-testid="stPopover"] > button {
            color: #0F172A !important;
            background-color: #FFFFFF !important;
            border: 1px solid #CBD5E1 !important;
            border-radius: 10px !important;
            font-weight: 500 !important;
            transition: all 0.15s ease !important;
        }
        button[kind="secondary"]:hover,
        button[data-testid="stBaseButton-secondary"]:hover,
        div[data-testid="stPopover"] > button:hover {
            border-color: #8B1E3F !important;
            background-color: #F8FAFC !important;
            color: #8B1E3F !important;
        }
        button[kind="primary"],
        button[data-testid="stBaseButton-primary"] {
            background-color: #8B1E3F !important;
            border: 1px solid #8B1E3F !important;
            border-radius: 10px !important;
            color: #FFFFFF !important;
            font-weight: 600 !important;
            transition: all 0.15s ease !important;
        }
        button[kind="primary"]:hover,
        button[data-testid="stBaseButton-primary"]:hover {
            background-color: #701631 !important;
            border-color: #701631 !important;
        }
        div[data-testid="stSelectbox"] div[data-baseweb="select"] > div,
        div[data-testid="stTextInput"] input,
        div[data-testid="stTextArea"] textarea {
            background-color: #FFFFFF !important;
            color: #0F172A !important;
            border-color: #CBD5E1 !important;
            border-radius: 10px !important;
        }
        div[data-testid="stTextArea"] textarea:focus {
            border-color: #8B1E3F !important;
            box-shadow: 0 0 0 1px #8B1E3F !important;
        }
        div[data-testid="stTabs"] button[role="tab"] {
            color: #475569 !important;
            font-weight: 600 !important;
        }
        div[data-testid="stTabs"] button[role="tab"][aria-selected="true"] {
            color: #8B1E3F !important;
        }
    </style>
    """
)


# ---------------------------------------------------------------------------
# Carga cacheada de motor, exportador y metadatos de incrustación
# ---------------------------------------------------------------------------
@st.cache_resource(show_spinner="Inicializando motor IA y conectando con Power BI...")
def cargar_motor(motor_mtime: float = 0.0):
    _ = motor_mtime
    if not MOTOR_PATH.exists():
        raise FileNotFoundError(f"No se encontró el motor principal: {MOTOR_PATH}")
    spec = importlib.util.spec_from_file_location("motor_voz_gemini_mw", MOTOR_PATH)
    if spec is None or spec.loader is None:
        raise ImportError(f"No se pudo importar el módulo: {MOTOR_PATH}")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    motor = mod.MotorMarketWatch()
    return mod, motor


@st.cache_resource(show_spinner=False)
def cargar_exportador():
    if not EXPORTADOR_PATH.exists():
        raise FileNotFoundError(f"No se encontró el exportador de informes: {EXPORTADOR_PATH}")
    spec = importlib.util.spec_from_file_location("exportador_informes_mw", EXPORTADOR_PATH)
    if spec is None or spec.loader is None:
        raise ImportError(f"No se pudo importar el exportador: {EXPORTADOR_PATH}")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


@st.cache_resource(show_spinner=False)
def cargar_seguridad():
    if not SEGURIDAD_PATH.exists():
        raise FileNotFoundError(f"No se encontró el módulo de seguridad: {SEGURIDAD_PATH}")
    spec = importlib.util.spec_from_file_location("seguridad_blindaje_mw", SEGURIDAD_PATH)
    if spec is None or spec.loader is None:
        raise ImportError(f"No se pudo importar el módulo de seguridad: {SEGURIDAD_PATH}")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod, mod.AuthManager(), mod.RateLimiter(max_por_minuto=12, max_por_dia=120)


@st.cache_data(ttl=2700, show_spinner=False)
def obtener_embed_cacheado(_pbi_connector, refresh_nonce: int = 0) -> dict[str, Any]:
    return _pbi_connector.obtener_info_embed(force_refresh=(refresh_nonce > 0))


@st.cache_data(show_spinner=False)
def _cargar_imagen_b64(path_str: str) -> str:
    p = Path(path_str)
    if not p.exists():
        return ""
    return base64.b64encode(p.read_bytes()).decode("ascii")


@st.cache_data(show_spinner=False)
def cargar_biblioteca_prompts() -> list[dict[str, Any]]:
    ruta = BASE_DIR / "data" / "prompts_sectoriales.json"
    if not ruta.exists():
        return []
    try:
        data = json.loads(ruta.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def _mtime_modulos_fase2() -> float:
    rutas = [
        BASE_DIR / "agents" / "schemas.py",
        BASE_DIR / "agents" / "pbi_schema.py",
        BASE_DIR / "agents" / "agent_04_estrategia.py",
        BASE_DIR / "agents" / "orchestrator.py",
        BASE_DIR / "visuals" / "elite_charts.py",
        BASE_DIR / "reports" / "pdf_generator_elite.py",
    ]
    return max((r.stat().st_mtime for r in rutas if r.exists()), default=0.0)


@st.cache_resource(show_spinner=False)
def cargar_modulos_fase2(fase2_mtime: float = 0.0) -> dict[str, Any]:
    """Carga desacoplada de los módulos Fase 2 con recarga automática ante cambios en disco."""
    _ = fase2_mtime
    import importlib

    if str(BASE_DIR) not in sys.path:
        sys.path.insert(0, str(BASE_DIR))
    for mod_name in (
        "agents.schemas",
        "agents.pbi_schema",
        "agents.agent_01_radar",
        "agents.agent_02_tamizado",
        "agents.agent_03_fusion",
        "agents.agent_04_estrategia",
        "agents.orchestrator",
        "visuals.elite_charts",
        "reports.pdf_generator_elite",
    ):
        if mod_name in sys.modules:
            try:
                importlib.reload(sys.modules[mod_name])
            except Exception:
                pass
    from agents.agent_04_estrategia import contextualizar_matriz_para_consulta
    from agents.orchestrator import cargar_estado_radar, ejecutar_pipeline_completo
    from agents.pbi_schema import (
        calcular_query_hash,
        detectar_unidad_metrica,
        extraer_filtros_desde_consulta,
    )
    from reports.pdf_generator_elite import (
        DEFAULT_PDF_OUTPUT_PATH,
        generar_pdf_ejecutivo_3_hojas,
        generar_y_guardar_pdf_ejecutivo,
    )
    from visuals.elite_charts import construir_6_graficos_elite, exportar_6_graficos_png_300dpi

    return {
        "cargar_estado_radar": cargar_estado_radar,
        "ejecutar_pipeline_completo": ejecutar_pipeline_completo,
        "contextualizar_matriz_para_consulta": contextualizar_matriz_para_consulta,
        "calcular_query_hash": calcular_query_hash,
        "detectar_unidad_metrica": detectar_unidad_metrica,
        "extraer_filtros_desde_consulta": extraer_filtros_desde_consulta,
        "construir_6_graficos_elite": construir_6_graficos_elite,
        "exportar_6_graficos_png_300dpi": exportar_6_graficos_png_300dpi,
        "generar_pdf_ejecutivo_3_hojas": generar_pdf_ejecutivo_3_hojas,
        "generar_y_guardar_pdf_ejecutivo": generar_y_guardar_pdf_ejecutivo,
        "DEFAULT_PDF_OUTPUT_PATH": DEFAULT_PDF_OUTPUT_PATH,
    }


# ---------------------------------------------------------------------------
# Síntesis de Voz Neuronal Ecuador (edge-tts con fallback silencioso a gTTS)
# ---------------------------------------------------------------------------
async def _generar_audio_edge_async(texto: str, voz: str) -> bytes:
    import edge_tts

    comunicador = edge_tts.Communicate(text=texto, voice=voz)
    buffer = io.BytesIO()
    async for chunk in comunicador.stream():
        if chunk.get("type") == "audio":
            buffer.write(chunk["data"])
    return buffer.getvalue()


async def _generar_audio_edge_con_timeout(texto: str, voz: str, timeout_seg: float = 28.0) -> bytes:
    return await asyncio.wait_for(_generar_audio_edge_async(texto, voz), timeout=timeout_seg)


def _generar_audio_gtts_sync(texto: str) -> bytes:
    from gtts import gTTS

    buf = io.BytesIO()
    try:
        tts = gTTS(text=texto, lang="es", timeout=15)
    except TypeError:
        tts = gTTS(text=texto, lang="es")
    tts.write_to_fp(buf)
    return buf.getvalue()


def sintetizar_voz_mp3(texto: str, voz: str = "es-EC-LuisNeural") -> tuple[Optional[bytes], str]:
    texto_limpio = (texto or "").strip()
    if not texto_limpio:
        return None, "sin_texto"

    # 1. Edge TTS con timeout estricto de 28 s (briefing ejecutivo ~60 s sin cortes)
    try:
        try:
            audio_bytes = asyncio.run(_generar_audio_edge_con_timeout(texto_limpio, voz, timeout_seg=28.0))
        except RuntimeError:
            loop = asyncio.new_event_loop()
            try:
                audio_bytes = loop.run_until_complete(
                    _generar_audio_edge_con_timeout(texto_limpio, voz, timeout_seg=28.0)
                )
            finally:
                loop.close()
        if audio_bytes:
            return audio_bytes, f"edge-tts ({voz})"
    except Exception:
        pass

    # 2. Fallback gTTS con timeout estricto de 20 s
    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            fut = pool.submit(_generar_audio_gtts_sync, texto_limpio)
            data = fut.result(timeout=20.0)
        if data:
            return data, "gTTS (fallback)"
    except Exception:
        pass

    return None, "no_disponible"


# ---------------------------------------------------------------------------
# Utilidades: texto seguro, resolución PBIR, filtros Power BI y Plotly
# ---------------------------------------------------------------------------
def _normalizar_simple(texto: str) -> str:
    sin_tildes = "".join(
        ch for ch in unicodedata.normalize("NFKD", str(texto or "")) if not unicodedata.combining(ch)
    )
    return re.sub(r"\s+", " ", sin_tildes.lower()).strip()


def _escapar_dolar_markdown(texto: str) -> str:
    return re.sub(r"(?<!\\)\$", r"\\$", texto or "")


def _formatear_texto_html(texto: str) -> str:
    limpio = html.escape(str(texto or "").strip())
    limpio = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", limpio)
    return limpio


def _card_semantica(clase_borde: str, clase_clr: str, titulo: str, items: list[str]) -> str:
    li_html = "".join(
        "<li style='margin-bottom:0.32rem; color:#1E293B; "
        "overflow-wrap:break-word; word-wrap:break-word; overflow:hidden;'>"
        f"{_formatear_texto_html(x)}</li>"
        for x in items
    )
    return (
        f'<div class="mw-sem-card {clase_borde}" '
        f'style="overflow-wrap:break-word; word-wrap:break-word; overflow:hidden;">'
        f'<div class="mw-sem-hdr {clase_clr}">{html.escape(str(titulo))}</div>'
        f'<ul style="margin:0; padding-left:1.15rem; font-size:0.92rem; line-height:1.48;">{li_html}</ul>'
        f"</div>"
    )


def _resolver_pagina_id(nombre_sugerido: Optional[str], paginas: list[dict[str, str]]) -> Optional[str]:
    if not nombre_sugerido or not paginas:
        return None
    objetivo = _normalizar_simple(nombre_sugerido)
    for p in paginas:
        if _normalizar_simple(p.get("displayName", "")) == objetivo or p.get("name") == nombre_sugerido:
            return p["name"]
    for p in paginas:
        if objetivo in _normalizar_simple(p.get("displayName", "")):
            return p["name"]
    return None


def _construir_filtros_basic_pbi(filtros_sync: dict[str, Any]) -> list[dict[str, Any]]:
    filtros_pbi: list[dict[str, Any]] = []
    anios = [int(a) for a in (filtros_sync.get("anios") or []) if str(a).isdigit()]
    if anios:
        filtros_pbi.append(
            {
                "$schema": "http://powerbi.com/product/schema#basic",
                "target": {"table": "DimTiempo", "column": "Anio"},
                "operator": "In",
                "values": anios,
                "filterType": 1,
            }
        )
    provincias = [str(p).strip() for p in (filtros_sync.get("provincias") or []) if str(p).strip()]
    if provincias:
        filtros_pbi.append(
            {
                "$schema": "http://powerbi.com/product/schema#basic",
                "target": {"table": "DimUbicacion", "column": "Provincia"},
                "operator": "In",
                "values": provincias,
                "filterType": 1,
            }
        )
    cantones = [str(c).strip() for c in (filtros_sync.get("cantones") or []) if str(c).strip()]
    if cantones:
        filtros_pbi.append(
            {
                "$schema": "http://powerbi.com/product/schema#basic",
                "target": {"table": "DimUbicacion", "column": "Canton"},
                "operator": "In",
                "values": cantones,
                "filterType": 1,
            }
        )
    sectores_n1 = [str(s).strip() for s in (filtros_sync.get("sectores_ciiu_n1") or []) if str(s).strip()]
    if sectores_n1:
        filtros_pbi.append(
            {
                "$schema": "http://powerbi.com/product/schema#basic",
                "target": {"table": "DimCIIU", "column": "Nivel1_Descripcion"},
                "operator": "In",
                "values": sectores_n1,
                "filterType": 1,
            }
        )
    return filtros_pbi


def _detectar_estructura_plotly(
    df_num: pd.DataFrame,
) -> tuple[Optional[str], Optional[str], list[str]]:
    if df_num is None or df_num.empty or len(df_num.columns) < 2:
        return None, None, []

    col_tiempo: Optional[str] = None
    col_cat: Optional[str] = None
    for col in df_num.columns:
        low = str(col).lower()
        if any(tok in low for tok in ("anio", "año", "fecha", "mes", "trimestre")):
            col_tiempo = col
            break
    for col in df_num.columns:
        if col == col_tiempo:
            continue
        if not pd.api.types.is_numeric_dtype(df_num[col]):
            col_cat = col
            break

    cols_y = [
        col
        for col in df_num.columns
        if col not in (col_tiempo, col_cat)
        and pd.api.types.is_numeric_dtype(df_num[col])
        and not pd.api.types.is_bool_dtype(df_num[col])
    ]
    return col_tiempo, col_cat, cols_y


def _sanitizar_df_visual(
    df_num: Optional[pd.DataFrame],
    max_filas: int = 25,
) -> tuple[pd.DataFrame, bool]:
    """
    Limpia NaN/inf y limita a `max_filas` (25 por defecto) antes de renderizar en Plotly
    para prevenir congelamientos del navegador y excepciones por valores nulos.
    """
    if not isinstance(df_num, pd.DataFrame) or df_num.empty:
        return pd.DataFrame(), False

    fue_recortado = len(df_num) > max_filas
    df_clean = df_num.head(max_filas).copy()
    for col in df_clean.columns:
        if pd.api.types.is_numeric_dtype(df_clean[col]) and not pd.api.types.is_bool_dtype(df_clean[col]):
            serie = pd.to_numeric(df_clean[col], errors="coerce").replace([np.inf, -np.inf], np.nan)
            df_clean[col] = serie.fillna(0.0)
        else:
            df_clean[col] = df_clean[col].fillna("Sin dato")
    return df_clean, fue_recortado


def _escalar_df_plotly(df_num: pd.DataFrame, cols_y: list[str]) -> tuple[pd.DataFrame, str]:
    plot_df = df_num.copy()
    for c in cols_y:
        plot_df[c] = (
            pd.to_numeric(plot_df[c], errors="coerce")
            .replace([np.inf, -np.inf], np.nan)
            .fillna(0.0)
        )
    valid_maxes = [float(plot_df[c].abs().max()) for c in cols_y if not plot_df[c].dropna().empty]
    escala_millones = bool(valid_maxes and max(valid_maxes) >= 1_000_000)
    if escala_millones:
        for c in cols_y:
            low = c.lower()
            if not any(k in low for k in ("%", "pct", "margen", "var", "tasa")):
                plot_df[c] = plot_df[c] / 1_000_000.0
    etiqueta_y = "USD (Millones)" if escala_millones else "Valor"
    return plot_df, etiqueta_y


def _limpiar_nombre_columna(col: str) -> str:
    """Convierte nombres técnicos de Power BI/DAX en etiquetas ejecutivas legibles."""
    raw = str(col or "").strip()
    m_br = re.search(r"\[([^\]]+)\]", raw)
    base = m_br.group(1).strip() if m_br else raw
    clave = _normalizar_simple(base).replace("_", " ").strip()
    mapa = {
        "canton": "Cantón",
        "provincia": "Provincia",
        "region": "Región",
        "ciudad": "Ciudad",
        "nivel1 descripcion": "Sector CIIU",
        "nivel2 descripcion": "Subsector CIIU",
        "nivel3 descripcion": "Actividad CIIU",
        "nivel4 descripcion": "Detalle CIIU",
        "ciiu": "Sector CIIU",
        "sector": "Sector CIIU",
        "anio": "Año",
        "ano": "Año",
        "mes": "Mes",
        "mesnombre": "Mes",
        "trimestre": "Trimestre",
        "fecha": "Fecha",
        "total ventas": "Ventas USD",
        "ventas totales": "Ventas USD",
        "ventas": "Ventas USD",
        "total compras": "Compras USD",
        "compras totales": "Compras USD",
        "margen bruto": "Margen Bruto",
        "margen": "Margen",
        "variacion anual": "Variación Anual %",
        "var anual": "Variación Anual %",
        "crecimiento": "Crecimiento %",
        "participacion": "Participación %",
    }
    if clave in mapa:
        return mapa[clave]
    if "nivel1" in clave:
        return "Sector CIIU"
    if "nivel2" in clave:
        return "Subsector CIIU"
    if "canton" in clave:
        return "Cantón"
    if "provincia" in clave:
        return "Provincia"
    if "venta" in clave:
        return "Ventas USD"
    if "margen" in clave:
        return "Margen Bruto"
    if "variacion" in clave or "var " in clave:
        return "Variación %"
    if "anio" in clave or "ano" in clave:
        return "Año"
    limpio = re.sub(r"\s+", " ", base.replace("_", " ")).strip()
    return limpio[:1].upper() + limpio[1:] if limpio else "Indicador"


def _formatear_valor_kpi(valor: float, escala_millones: bool, es_pct: bool = False) -> str:
    if es_pct:
        return f"{valor:,.1f}%"
    if escala_millones:
        return f"${valor:,.1f} M"
    return f"{valor:,.1f}"


def _aplicar_leyenda_inferior(fig: go.Figure, legend_title: str = "Serie:") -> go.Figure:
    """Modo claro corporativo: 440 px, rejillas suaves #E2E8F0 y leyenda horizontal inferior con título."""
    titulo_leyenda = str(legend_title or "Serie:").strip()
    fig.update_layout(
        template="plotly_white",
        height=440,
        showlegend=True,
        font=dict(color="#0F172A"),
        legend_title_text=titulo_leyenda,
        legend=dict(
            orientation="h",
            yanchor="top",
            y=-0.26,
            xanchor="center",
            x=0.5,
            title=dict(text=titulo_leyenda, font=dict(size=11, color="#0F172A")),
            font=dict(size=11, color="#1E293B"),
        ),
        margin=dict(t=35, b=115, l=55, r=25),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
    )
    fig.update_xaxes(showgrid=False, linecolor="#CBD5E1", tickfont=dict(color="#334155"), automargin=True)
    fig.update_yaxes(gridcolor="#E2E8F0", zerolinecolor="#CBD5E1", tickfont=dict(color="#334155"), automargin=True)
    return fig


def _construir_panel_3_graficos(
    df_num_raw: Optional[pd.DataFrame],
    tipo_sug: str = "barras",
    df_leg: Optional[pd.DataFrame] = None,
) -> dict[str, Any]:
    """Construye los 3 gráficos ejecutivos Plotly con títulos dinámicos, trazabilidad y leyendas tituladas."""
    df_num, fue_recortado = _sanitizar_df_visual(df_num_raw, max_filas=25)
    if df_num.empty:
        return {
            "ok": False,
            "error_msg": "La consulta actual no devolvió filas numéricas para graficar.",
            "fue_recortado": False,
            "total_filas_raw": 0,
        }

    col_tiempo, col_cat, cols_y = _detectar_estructura_plotly(df_num)
    if (not col_tiempo and not col_cat) or not cols_y:
        return {
            "ok": False,
            "error_msg": "Se requieren al menos una dimensión y una métrica numérica para graficar.",
            "fue_recortado": fue_recortado,
            "total_filas_raw": len(df_num_raw) if isinstance(df_num_raw, pd.DataFrame) else 0,
        }

    plot_df, etiqueta_y = _escalar_df_plotly(df_num, cols_y)
    escala_millones = etiqueta_y == "USD (Millones)"
    metrica_1 = cols_y[0]
    es_pct_m1 = any(k in metrica_1.lower() for k in ("%", "pct", "margen", "var", "tasa"))
    unidad_lbl = "%" if es_pct_m1 else ("USD M" if escala_millones else "")
    metrica_lbl = _limpiar_nombre_columna(metrica_1)
    metrica_con_unidad = (
        f"{metrica_lbl} (Millones)" if (escala_millones and not es_pct_m1 and "millon" not in metrica_lbl.lower()) else metrica_lbl
    )
    tiempo_lbl = _limpiar_nombre_columna(col_tiempo) if col_tiempo else ""
    cat_lbl = _limpiar_nombre_columna(col_cat) if col_cat else ""
    dim_lbl = cat_lbl or tiempo_lbl

    if col_tiempo:
        try:
            plot_df["_t_sort"] = pd.to_numeric(plot_df[col_tiempo], errors="coerce")
            if plot_df["_t_sort"].notna().all():
                plot_df = plot_df.sort_values(by="_t_sort", ascending=True)
            else:
                plot_df = plot_df.sort_values(by=col_tiempo, ascending=True)
        except Exception:
            plot_df = plot_df.sort_values(by=col_tiempo, ascending=True)
        plot_df["_t_lbl"] = plot_df[col_tiempo].apply(
            lambda v: str(int(round(float(v)))) if pd.notna(v) and str(v).replace(".", "", 1).isdigit() else str(v)
        )

    if col_cat:
        plot_df["_cat_lbl"] = plot_df[col_cat].astype(str).apply(
            lambda s: s[:22] + "…" if len(s) > 24 else s
        )
        plot_df["_cat_full"] = plot_df[col_cat].astype(str)

    if col_cat and col_tiempo:
        df_agg = (
            plot_df.groupby(["_cat_lbl", "_cat_full"], as_index=False, sort=False)[cols_y]
            .sum()
            .sort_values(by=metrica_1, ascending=False)
            .head(25)
        )
        df_agg["_lbl"] = df_agg["_cat_lbl"]
        df_agg["_lbl_full"] = df_agg["_cat_full"]
    elif col_cat:
        df_agg = plot_df.sort_values(by=metrica_1, ascending=False).head(25).copy()
        df_agg["_lbl"] = df_agg["_cat_lbl"]
        df_agg["_lbl_full"] = df_agg["_cat_full"]
    else:
        df_agg = plot_df.head(25).copy()
        df_agg["_lbl"] = df_agg["_t_lbl"]
        df_agg["_lbl_full"] = df_agg["_t_lbl"]

    categorias_unicas = df_agg["_lbl"].drop_duplicates().tolist()
    mapa_colores = {
        cat: _PALETA_PLOTLY[i % len(_PALETA_PLOTLY)] for i, cat in enumerate(categorias_unicas)
    }

    # --- Gráfico 1: Evolución / Ranking Multivariable ---
    if col_tiempo and col_cat:
        n_periodos = int(plot_df["_t_lbl"].nunique())
        g1_titulo = f"1. Evolución de {metrica_lbl} por {cat_lbl}"
        g1_traza = f"Cruce: {tiempo_lbl} × {cat_lbl} → {metrica_con_unidad} · Fuente: Power BI (Ventas SRI Pro)"
        if n_periodos >= 2 and tipo_sug == "linea":
            fig1 = px.line(
                plot_df,
                x="_t_lbl",
                y=metrica_1,
                color="_cat_lbl",
                color_discrete_map=mapa_colores,
                markers=True,
                custom_data=["_cat_full"],
                labels={"_t_lbl": tiempo_lbl, metrica_1: etiqueta_y, "_cat_lbl": f"{cat_lbl}:"},
            )
            fig1.update_traces(
                line=dict(width=2.6),
                marker=dict(size=7),
                hovertemplate=(
                    f"<b>%{{customdata[0]}}</b><br>{tiempo_lbl}: %{{x}}<br>"
                    f"{metrica_lbl}: %{{y:,.1f}} {unidad_lbl}<br>"
                    "Fuente: Power BI · SRI Ventas Pro<extra></extra>"
                ),
            )
        else:
            fig1 = px.bar(
                plot_df,
                x="_t_lbl",
                y=metrica_1,
                color="_cat_lbl",
                color_discrete_map=mapa_colores,
                barmode="group",
                custom_data=["_cat_full"],
                labels={"_t_lbl": tiempo_lbl, metrica_1: etiqueta_y, "_cat_lbl": f"{cat_lbl}:"},
                text_auto=",.1f",
            )
            fig1.update_traces(
                textposition="outside",
                hovertemplate=(
                    f"<b>%{{customdata[0]}}</b><br>{tiempo_lbl}: %{{x}}<br>"
                    f"{metrica_lbl}: %{{y:,.1f}} {unidad_lbl}<br>"
                    "Fuente: Power BI · SRI Ventas Pro<extra></extra>"
                ),
            )
        fig1.update_xaxes(type="category", title_text=tiempo_lbl)
        fig1.update_yaxes(title_text=etiqueta_y, tickformat=",.1f")
        _aplicar_leyenda_inferior(fig1, legend_title=f"{cat_lbl}:")
    elif col_cat:
        # Solo categoría: barras horizontales ordenadas de mayor a menor (mayor arriba)
        g1_titulo = f"1. Ranking de {metrica_lbl} por {cat_lbl}"
        g1_traza = f"Cruce: {cat_lbl} × {cat_lbl} → {metrica_con_unidad} · Fuente: Power BI (Ventas SRI Pro)"
        df_h = df_agg.sort_values(by=metrica_1, ascending=False).copy()
        fig1 = go.Figure()
        for _, row in df_h.iterrows():
            val_r = float(row[metrica_1])
            lbl_r = str(row["_lbl"])
            fig1.add_trace(
                go.Bar(
                    name=lbl_r,
                    y=[lbl_r],
                    x=[val_r],
                    orientation="h",
                    customdata=[[str(row["_lbl_full"])]],
                    marker_color=mapa_colores.get(lbl_r, _PALETA_PLOTLY[0]),
                    text=[f"{val_r:,.1f}"],
                    textposition="outside",
                    cliponaxis=False,
                    hovertemplate=(
                        f"<b>%{{customdata[0]}}</b><br>{cat_lbl}: %{{y}}<br>"
                        f"{metrica_lbl}: %{{x:,.1f}} {unidad_lbl}<br>"
                        "Fuente: Power BI · SRI Ventas Pro<extra></extra>"
                    ),
                )
            )
        fig1.update_layout(barmode="overlay")
        fig1.update_yaxes(
            type="category",
            categoryorder="array",
            categoryarray=df_h["_lbl"].tolist()[::-1],
            title_text="",
        )
        fig1.update_xaxes(title_text=etiqueta_y, tickformat=",.1f", showgrid=True, gridcolor="#E2E8F0")
        _aplicar_leyenda_inferior(fig1, legend_title=f"{cat_lbl}:")
    else:
        # Solo tiempo (1 o varias métricas)
        g1_titulo = f"1. Evolución Temporal de {metrica_lbl} por {tiempo_lbl}"
        serie_g1 = "Métricas" if len(cols_y) >= 2 else metrica_lbl
        g1_traza = f"Cruce: {tiempo_lbl} × {serie_g1} → {metrica_con_unidad} · Fuente: Power BI (Ventas SRI Pro)"
        fig1 = go.Figure()
        for idx_m, m_col in enumerate(cols_y[:3]):
            m_lbl_clean = _limpiar_nombre_columna(m_col)
            es_pct_m = any(k in m_col.lower() for k in ("%", "pct", "margen", "var", "tasa"))
            u_m = "%" if es_pct_m else ("USD M" if escala_millones else "")
            if len(cols_y) >= 2 or tipo_sug == "linea":
                fig1.add_trace(
                    go.Scatter(
                        x=plot_df["_t_lbl"],
                        y=plot_df[m_col],
                        mode="lines+markers+text",
                        name=m_lbl_clean,
                        text=[f"{float(v):,.1f}" for v in plot_df[m_col]],
                        textposition="top center",
                        line=dict(color=_PALETA_PLOTLY[idx_m % len(_PALETA_PLOTLY)], width=2.6),
                        marker=dict(size=7),
                        hovertemplate=(
                            f"<b>{m_lbl_clean}</b><br>{tiempo_lbl}: %{{x}}<br>"
                            f"Valor: %{{y:,.1f}} {u_m}<br>"
                            "Fuente: Power BI · SRI Ventas Pro<extra></extra>"
                        ),
                    )
                )
            else:
                for _, row in plot_df.iterrows():
                    lbl_t = str(row["_t_lbl"])
                    val_t = float(row[m_col])
                    fig1.add_trace(
                        go.Bar(
                            name=lbl_t,
                            x=[lbl_t],
                            y=[val_t],
                            marker_color=mapa_colores.get(lbl_t, _PALETA_PLOTLY[0]),
                            text=[f"{val_t:,.1f}"],
                            textposition="outside",
                            hovertemplate=(
                                f"<b>{tiempo_lbl}: %{{x}}</b><br>{m_lbl_clean}: %{{y:,.1f}} {u_m}<br>"
                                "Fuente: Power BI · SRI Ventas Pro<extra></extra>"
                            ),
                        )
                    )
        fig1.update_xaxes(type="category", title_text=tiempo_lbl)
        fig1.update_yaxes(title_text=etiqueta_y, tickformat=",.1f")
        _aplicar_leyenda_inferior(fig1, legend_title=f"{'Métrica' if len(cols_y) >= 2 else tiempo_lbl}:")

    # --- Gráfico 2: Concentración de Mercado (Dona Ejecutiva) ---
    g2_titulo = f"2. Concentración de {metrica_lbl} por {dim_lbl}"
    g2_traza = f"Cruce: {dim_lbl} × Participación % → {metrica_con_unidad} · Fuente: Power BI (Ventas SRI Pro)"
    df_g2 = df_agg[df_agg[metrica_1].fillna(0) > 0].copy()
    if df_g2.empty:
        g2_pack: dict[str, Any] = {
            "titulo": g2_titulo,
            "trazabilidad": g2_traza,
            "fig": None,
            "vacio_msg": "Sin valores positivos para distribución porcentual.",
        }
    else:
        colores_g2 = [mapa_colores.get(c, _PALETA_PLOTLY[i % len(_PALETA_PLOTLY)]) for i, c in enumerate(df_g2["_lbl"])]
        total_g2 = float(df_g2[metrica_1].sum())
        total_fmt = _formatear_valor_kpi(total_g2, escala_millones=escala_millones, es_pct=es_pct_m1)
        fig2 = go.Figure(
            data=[
                go.Pie(
                    labels=df_g2["_lbl"],
                    values=df_g2[metrica_1],
                    customdata=df_g2["_lbl_full"],
                    hole=0.52,
                    marker=dict(colors=colores_g2, line=dict(color="#FFFFFF", width=1.5)),
                    textinfo="percent",
                    textposition="inside",
                    insidetextorientation="horizontal",
                    hovertemplate=(
                        f"<b>%{{customdata}}</b><br>{dim_lbl}: %{{label}}<br>"
                        f"{metrica_lbl}: %{{value:,.1f}} {unidad_lbl}<br>"
                        "Participación: %{percent}<br>"
                        "Fuente: Power BI · SRI Ventas Pro<extra></extra>"
                    ),
                )
            ]
        )
        fig2.add_annotation(
            text=f"<b>Total</b><br>{total_fmt}",
            x=0.5,
            y=0.5,
            xref="paper",
            yref="paper",
            showarrow=False,
            font=dict(size=12, color="#0F172A"),
        )
        _aplicar_leyenda_inferior(fig2, legend_title=f"Participación ({dim_lbl}):")
        g2_pack = {"titulo": g2_titulo, "trazabilidad": g2_traza, "fig": fig2, "vacio_msg": None}

    # --- Gráfico 3: Radar de Desempeño Estratégico (Variación % o Brecha vs. Media) ---
    g3_pack: dict[str, Any] = {"titulo": "", "trazabilidad": "", "fig": None, "metric_fallback": None}
    periodos_unicos = plot_df["_t_lbl"].drop_duplicates().tolist() if col_tiempo else []
    usar_variacion_temporal = bool(col_tiempo and col_cat and len(periodos_unicos) >= 2)

    if usar_variacion_temporal:
        p_ini, p_fin = periodos_unicos[0], periodos_unicos[-1]
        piv = (
            plot_df.groupby(["_cat_lbl", "_cat_full", "_t_lbl"], as_index=False)[metrica_1]
            .sum()
        )
        filas_var: list[dict[str, Any]] = []
        for (c_lbl, c_full), grp in piv.groupby(["_cat_lbl", "_cat_full"], sort=False):
            mapa_p = {str(r["_t_lbl"]): float(r[metrica_1]) for _, r in grp.iterrows()}
            v_ini = mapa_p.get(p_ini)
            v_fin = mapa_p.get(p_fin)
            if v_ini is not None and v_fin is not None and abs(v_ini) > 1e-9:
                var_pct = ((v_fin - v_ini) / abs(v_ini)) * 100.0
                filas_var.append(
                    {
                        "_lbl": c_lbl,
                        "_lbl_full": c_full,
                        "var_pct": var_pct,
                        "v_ini": v_ini,
                        "v_fin": v_fin,
                    }
                )
        if filas_var:
            df_var = pd.DataFrame(filas_var).sort_values(by="var_pct", ascending=False)
            g3_titulo = f"3. Variación % de {metrica_lbl} ({p_ini} vs. {p_fin})"
            g3_traza = f"Cruce: {cat_lbl} × {p_ini} vs. {p_fin} → Variación % ({metrica_lbl}) · Fuente: Power BI (Ventas SRI Pro)"
            df_pos = df_var[df_var["var_pct"] >= 0]
            df_neg = df_var[df_var["var_pct"] < 0]
            fig3 = go.Figure()
            if not df_pos.empty:
                fig3.add_trace(
                    go.Bar(
                        name="Crecimiento (≥ 0%)",
                        x=df_pos["_lbl"],
                        y=df_pos["var_pct"],
                        customdata=list(zip(df_pos["_lbl_full"], df_pos["v_ini"], df_pos["v_fin"])),
                        marker_color="#059669",
                        text=[f"{v:+.1f}%" for v in df_pos["var_pct"]],
                        textposition="outside",
                        hovertemplate=(
                            f"<b>%{{customdata[0]}}</b><br>Desempeño: Crecimiento<br>"
                            f"{p_ini}: %{{customdata[1]:,.1f}} {unidad_lbl} → {p_fin}: %{{customdata[2]:,.1f}} {unidad_lbl}<br>"
                            "Variación: %{y:+.1f}%<br>"
                            "Fuente: Power BI · SRI Ventas Pro<extra></extra>"
                        ),
                    )
                )
            if not df_neg.empty:
                fig3.add_trace(
                    go.Bar(
                        name="Contracción (< 0%)",
                        x=df_neg["_lbl"],
                        y=df_neg["var_pct"],
                        customdata=list(zip(df_neg["_lbl_full"], df_neg["v_ini"], df_neg["v_fin"])),
                        marker_color="#BE123C",
                        text=[f"{v:+.1f}%" for v in df_neg["var_pct"]],
                        textposition="outside",
                        hovertemplate=(
                            f"<b>%{{customdata[0]}}</b><br>Desempeño: Contracción<br>"
                            f"{p_ini}: %{{customdata[1]:,.1f}} {unidad_lbl} → {p_fin}: %{{customdata[2]:,.1f}} {unidad_lbl}<br>"
                            "Variación: %{y:+.1f}%<br>"
                            "Fuente: Power BI · SRI Ventas Pro<extra></extra>"
                        ),
                    )
                )
            fig3.add_hline(y=0, line_dash="dash", line_color="#64748B", line_width=1.2)
            fig3.update_layout(barmode="relative")
            fig3.update_xaxes(
                type="category",
                categoryorder="array",
                categoryarray=df_var["_lbl"].tolist(),
                title_text="",
            )
            fig3.update_yaxes(title_text="Variación %", ticksuffix="%")
            _aplicar_leyenda_inferior(fig3, legend_title="Desempeño:")
            g3_pack = {"titulo": g3_titulo, "trazabilidad": g3_traza, "fig": fig3, "metric_fallback": None}
        else:
            usar_variacion_temporal = False

    if not usar_variacion_temporal:
        vals = pd.to_numeric(df_agg[metrica_1], errors="coerce").fillna(0.0)
        media = float(vals.mean()) if not vals.empty else 0.0
        media_fmt = _formatear_valor_kpi(media, escala_millones=escala_millones, es_pct=es_pct_m1)
        g3_titulo = f"3. Brecha % vs. Promedio ({metrica_lbl})"
        g3_traza = f"Cruce: {dim_lbl} × Brecha vs. Media ({media_fmt}) → {metrica_con_unidad} · Fuente: Power BI (Ventas SRI Pro)"
        if abs(media) <= 1e-9 or len(df_agg) < 2:
            row_leg = df_leg.iloc[0] if isinstance(df_leg, pd.DataFrame) and not df_leg.empty else df_agg.iloc[0]
            g3_pack = {
                "titulo": g3_titulo,
                "trazabilidad": g3_traza,
                "fig": None,
                "metric_fallback": {
                    "label": metrica_lbl,
                    "value": str(row_leg[metrica_1]) if metrica_1 in row_leg.index else media_fmt,
                    "delta": "Registro único",
                },
            }
        else:
            df_gap = df_agg.reset_index(drop=True).copy()
            df_gap["brecha_pct"] = ((vals.reset_index(drop=True) - media) / abs(media)) * 100.0
            df_gap = df_gap.sort_values(by="brecha_pct", ascending=False)
            df_sup = df_gap[df_gap["brecha_pct"] >= 0]
            df_inf = df_gap[df_gap["brecha_pct"] < 0]
            fig3 = go.Figure()
            if not df_sup.empty:
                fig3.add_trace(
                    go.Bar(
                        name="Sobre la media",
                        x=df_sup["_lbl"],
                        y=df_sup["brecha_pct"],
                        customdata=list(zip(df_sup["_lbl_full"], df_sup[metrica_1])),
                        marker_color="#059669",
                        text=[f"{v:+.1f}%" for v in df_sup["brecha_pct"]],
                        textposition="outside",
                        hovertemplate=(
                            f"<b>%{{customdata[0]}}</b><br>Desempeño: Sobre la media<br>"
                            f"{metrica_lbl}: %{{customdata[1]:,.1f}} {unidad_lbl}<br>"
                            f"Brecha vs. Promedio ({media_fmt}): %{{y:+.1f}}%<br>"
                            "Fuente: Power BI · SRI Ventas Pro<extra></extra>"
                        ),
                    )
                )
            if not df_inf.empty:
                fig3.add_trace(
                    go.Bar(
                        name="Bajo la media",
                        x=df_inf["_lbl"],
                        y=df_inf["brecha_pct"],
                        customdata=list(zip(df_inf["_lbl_full"], df_inf[metrica_1])),
                        marker_color="#BE123C",
                        text=[f"{v:+.1f}%" for v in df_inf["brecha_pct"]],
                        textposition="outside",
                        hovertemplate=(
                            f"<b>%{{customdata[0]}}</b><br>Desempeño: Bajo la media<br>"
                            f"{metrica_lbl}: %{{customdata[1]:,.1f}} {unidad_lbl}<br>"
                            f"Brecha vs. Promedio ({media_fmt}): %{{y:+.1f}}%<br>"
                            "Fuente: Power BI · SRI Ventas Pro<extra></extra>"
                        ),
                    )
                )
            fig3.add_hline(
                y=0,
                line_dash="dot",
                line_color="#64748B",
                line_width=1.4,
                annotation_text=f"Promedio: {media_fmt}",
                annotation_position="top right",
                annotation_font=dict(size=10, color="#475569"),
            )
            fig3.update_layout(barmode="relative")
            fig3.update_xaxes(
                type="category",
                categoryorder="array",
                categoryarray=df_gap["_lbl"].tolist(),
                title_text="",
            )
            fig3.update_yaxes(title_text="Brecha vs. Media %", ticksuffix="%")
            _aplicar_leyenda_inferior(fig3, legend_title="Desempeño:")
            g3_pack = {"titulo": g3_titulo, "trazabilidad": g3_traza, "fig": fig3, "metric_fallback": None}

    return {
        "ok": True,
        "error_msg": None,
        "fue_recortado": fue_recortado,
        "total_filas_raw": len(df_num_raw) if isinstance(df_num_raw, pd.DataFrame) else len(df_num),
        "g1": {"titulo": g1_titulo, "trazabilidad": g1_traza, "fig": fig1},
        "g2": g2_pack,
        "g3": g3_pack,
    }


def renderizar_visor_powerbi_full(
    embed_info: dict[str, Any],
    modo_pbi: str,
    pagina_id: Optional[str],
    filtros_sync: dict[str, Any],
    reset_key: int = 0,
    forzar_remove_filters: bool = False,
) -> None:
    """Renderiza el visor de Power BI al 100 % del ancho de ventana y height=780."""
    usar_sdk = modo_pbi.startswith("Power BI JS SDK")

    if usar_sdk and embed_info.get("ok") and embed_info.get("embed_url") and embed_info.get("access_token"):
        filtros_js = _construir_filtros_basic_pbi(filtros_sync)
        config_js: dict[str, Any] = {
            "type": "report",
            "id": embed_info["report_id"],
            "embedUrl": embed_info["embed_url"],
            "accessToken": embed_info["access_token"],
            "settings": {
                "filterPaneEnabled": False,
                "navContentPaneEnabled": True,
                "panes": {
                    "filters": {"expanded": False, "visible": False},
                    "pageNavigation": {"visible": True},
                },
            },
        }
        if pagina_id:
            config_js["pageName"] = pagina_id
        if filtros_js:
            config_js["filters"] = filtros_js

        config_json = json.dumps(config_js, ensure_ascii=False)
        js_remove = (
            'report.on("loaded", function() { '
            'if (typeof report.removeFilters === "function") { '
            'report.removeFilters().catch(function(){}); } });'
            if (forzar_remove_filters and not filtros_js)
            else ""
        )

        html_sdk = f"""
        <!DOCTYPE html>
        <html lang="es">
        <head>
            <meta charset="utf-8" />
            <!-- pbi_reset_key: {reset_key} -->
            <style>
                html, body {{
                    margin: 0 !important;
                    padding: 0 !important;
                    border: none !important;
                    width: 100% !important;
                    height: 100% !important;
                    overflow: hidden;
                    background-color: #F8FAFC;
                    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
                }}
                #pbi-container {{
                    width: 100% !important;
                    height: 820px;
                    margin: 0 !important;
                    padding: 0 !important;
                    border: none !important;
                    border-radius: 12px;
                    overflow: hidden;
                    background: #FFFFFF;
                }}
                #pbi-container iframe {{
                    width: 100% !important;
                    height: 100% !important;
                    border: none !important;
                    margin: 0 !important;
                    padding: 0 !important;
                }}
                #pbi-error-banner {{
                    display: none;
                    padding: 12px 16px;
                    margin-bottom: 6px;
                    border-radius: 10px;
                    background: #FFF1F2;
                    border: 1px solid #FECDD3;
                    color: #9F1239;
                    font-size: 13px;
                }}
            </style>
            <script src="https://cdn.jsdelivr.net/npm/powerbi-client@2.23.1/dist/powerbi.min.js"></script>
        </head>
        <body>
            <div id="pbi-error-banner"></div>
            <div id="pbi-container"></div>
            <script>
                (function() {{
                    var banner = document.getElementById("pbi-error-banner");
                    function mostrarError(msg) {{
                        banner.style.display = "block";
                        banner.innerHTML =
                            "<strong>Aviso Power BI JS SDK:</strong> " + msg +
                            " — Puedes cambiar a <strong>Iframe Directo</strong> desde el menú lateral (☰).";
                    }}
                    if (!window["powerbi-client"]) {{
                        mostrarError("No se pudo cargar powerbi-client@2.23.1 desde CDN.");
                        return;
                    }}
                    var models = window["powerbi-client"].models;
                    var config = {config_json};
                    config.tokenType = models.TokenType.Aad;
                    config.settings = {{
                        layoutType: models.LayoutType.Custom,
                        customLayout: {{
                            displayOption: models.DisplayOption.FitToWidth
                        }},
                        filterPaneEnabled: false,
                        navContentPaneEnabled: true,
                        panes: {{
                            filters: {{ visible: false }},
                            pageNavigation: {{ visible: true }}
                        }}
                    }};
                    var container = document.getElementById("pbi-container");
                    try {{
                        powerbi.reset(container);
                        var report = powerbi.embed(container, config);
                        {js_remove}
                        report.on("error", function(event) {{
                            var detail = (event && event.detail) ? (event.detail.detailedMessage || event.detail.message || JSON.stringify(event.detail)) : "Error desconocido en reporte Power BI.";
                            mostrarError(detail);
                        }});
                    }} catch (err) {{
                        mostrarError(err && err.message ? err.message : String(err));
                    }}
                }})();
            </script>
        </body>
        </html>
        """
        components.html(html_sdk, height=820, scrolling=False)
        return

    url_iframe = embed_info.get("secure_embed_url", "")
    if pagina_id and url_iframe:
        url_iframe = f"{url_iframe}&pageName={pagina_id}"

    if not url_iframe:
        st.error("No se pudo construir la URL de incrustación de Power BI. Verifica `.env`.")
        return

    html_iframe = f"""
    <!DOCTYPE html>
    <html lang="es">
    <head>
        <meta charset="utf-8" />
        <!-- pbi_reset_key: {reset_key} -->
        <style>
            html, body {{
                margin: 0 !important;
                padding: 0 !important;
                border: none !important;
                width: 100% !important;
                height: 100% !important;
                overflow: hidden;
                background: #F8FAFC;
            }}
        </style>
    </head>
    <body>
        <iframe
            src={json.dumps(url_iframe)}
            style="width:100% !important; height:820px; margin:0; padding:0; border:none; border-radius:12px; background:#FFFFFF;"
            allowfullscreen="true"
        ></iframe>
    </body>
    </html>
    """
    components.html(html_iframe, height=820, scrolling=False)


# ---------------------------------------------------------------------------
# Inicialización de estado de sesión, motor y exportador
# ---------------------------------------------------------------------------
_DEFAULTS_STATE: dict[str, Any] = {
    "auth_user": None,
    "auth_usuario": None,
    "ultimo_acceso_ts": None,
    "auth_aviso": None,
    "historial": [],
    "mensajes": [],
    "turno_activo": None,
    "ultimo_resultado": None,
    "ultimo_audio_hash": None,
    "last_audio_md5": None,
    "ultima_transcripcion": None,
    "ultimo_error_copilot": None,
    "pending_prompt_text": None,
    "consulta_en_curso": False,
    "mic_key": 0,
    "prompt_key": 0,
    "anios": [],
    "provincias": [],
    "cantones": [],
    "sectores_ciiu_n1": [],
    "pagina_pbi_activa": None,
    "pbi_pagina_id": None,
    "pbi_filtros_sync": {},
    "pbi_reset_key": 0,
    "pbi_force_remove_filters": False,
    "pbi_refresh_nonce": 0,
    "temp_dax_val": 0.0,
    "temp_voz_val": 0.3,
    "consulta_activa": None,
    "pdf_query_hash": None,
    "pdf_ejecutivo_bytes": None,
    "pdf_ejecutivo_path": str(BASE_DIR / "exports" / "MarketWatch_AI_Reporte_Ejecutivo.pdf"),
    "pdf_ejecutivo_pages": None,
}
for _k, _v in _DEFAULTS_STATE.items():
    if _k not in st.session_state:
        st.session_state[_k] = _v
st.session_state["consulta_en_curso"] = False

# ---------------------------------------------------------------------------
# Capa de Seguridad Interna (siempre activa) + Gate de Login opcional (MW_REQUIRE_LOGIN)
# ---------------------------------------------------------------------------
try:
    mod_seg, auth_mgr, rate_limiter = cargar_seguridad()
except Exception as exc:
    st.error(f"Error crítico inicializando la capa de seguridad: {exc}")
    st.stop()

if not REQUIRE_LOGIN:
    if not st.session_state.get("auth_user"):
        perfil_directo = {
            "email": "ejecutivo@marketwatch.ec",
            "rol": "admin",
            "autenticado": True,
            "metodo": "Acceso Directo (Blindaje activo)",
        }
        st.session_state["auth_user"] = perfil_directo
        st.session_state["auth_usuario"] = perfil_directo
        st.session_state["ultimo_acceso_ts"] = time.time()
else:
    if st.session_state.auth_usuario is None:
        try:
            hdrs_ctx = dict(st.context.headers) if hasattr(st, "context") and st.context.headers else {}
        except Exception:
            hdrs_ctx = {}
        usuario_iap = auth_mgr.detectar_usuario_iap(hdrs_ctx)
        if usuario_iap is not None:
            usuario_iap["autenticado"] = True
            st.session_state.auth_usuario = usuario_iap
            st.session_state.auth_user = usuario_iap
            st.session_state.ultimo_acceso_ts = time.time()
            mod_seg.registrar_evento_seguridad(
                evento="LOGIN_OK",
                usuario=usuario_iap["email"],
                rol=usuario_iap["rol"],
                detalle="Acceso automático verificado vía Google Cloud IAP.",
                riesgo="BAJO",
            )

    if st.session_state.auth_usuario is not None and mod_seg.sesion_expirada(st.session_state.ultimo_acceso_ts):
        u_exp = st.session_state.auth_usuario
        mod_seg.registrar_evento_seguridad(
            evento="SESSION_EXPIRED",
            usuario=u_exp.get("email", "anonimo"),
            rol=u_exp.get("rol", "cliente"),
            detalle="Sesión expirada automáticamente por 30 minutos de inactividad.",
            riesgo="BAJO",
        )
        st.session_state.auth_usuario = None
        st.session_state.auth_user = None
        st.session_state.ultimo_acceso_ts = None
        st.session_state.auth_aviso = "Tu sesión expiró por inactividad (30 min). Inicia sesión nuevamente."

    if st.session_state.auth_usuario is None:
        _, col_gate, _ = st.columns([1.15, 2.1, 1.15])
        with col_gate:
            st.html("<div style='height:2.2rem;'></div>")
            with st.container(border=True):
                st.html(
                    '<div class="mw-copilot-bar"></div>'
                    '<div style="margin-bottom:0.45rem;">'
                    '<span class="mw-top-bar-title">🛡️ Market Watch AI Voice — Acceso Corporativo</span><br/>'
                    '<span class="mw-top-bar-sub">'
                    "Blindaje AppSec · OWASP LLM Top 10 · Cumplimiento LOPDP Ecuador"
                    "</span></div>"
                )
                if st.session_state.auth_aviso:
                    st.warning(st.session_state.auth_aviso)
                    st.session_state.auth_aviso = None

                with st.form("form_login_corporativo", clear_on_submit=False):
                    correo_in = st.text_input(
                        "Usuario o correo corporativo",
                        placeholder="gonzalo o usuario@marketwatch.ec",
                    )
                    clave_in = st.text_input(
                        "Contraseña",
                        type="password",
                        placeholder="••••••••••••",
                    )
                    totp_in = st.text_input(
                        "Código 2FA (opcional — solo si tu cuenta tiene TOTP activo)",
                        placeholder="6 dígitos (Google / Microsoft Authenticator)",
                    )
                    acepto_lopdp = st.checkbox(
                        "Acepto el Aviso de Privacidad (LOPDP Ecuador) y Términos de Uso: "
                        "confirmo que el audio de voz se procesa únicamente en memoria sin almacenamiento "
                        "y que los informes generados por IA constituyen apoyo gerencial sujeto a validación.",
                        value=False,
                    )
                    ingresar = st.form_submit_button(
                        "🔐 Ingresar a Market Watch",
                        type="primary",
                        width="stretch",
                    )

                    if ingresar:
                        if not acepto_lopdp:
                            st.error(
                                "Debes aceptar el Aviso de Privacidad (LOPDP Ecuador) y los Términos de Uso para continuar."
                            )
                        else:
                            res_auth = auth_mgr.autenticar(correo_in, clave_in, codigo_totp=totp_in)
                            if res_auth.get("ok") and res_auth.get("usuario"):
                                usr_ok = dict(res_auth["usuario"])
                                usr_ok["autenticado"] = True
                                st.session_state.auth_usuario = usr_ok
                                st.session_state.auth_user = usr_ok
                                st.session_state.ultimo_acceso_ts = time.time()
                                st.rerun()
                            else:
                                st.error(res_auth.get("motivo") or "Acceso denegado.")

                st.caption(
                    "Protegido por hash bcrypt, bloqueo anti-fuerza bruta (5 intentos / 15 min), "
                    "Prompt Firewall, DAX Firewall de solo lectura y compatibilidad con Google Cloud IAP."
                )
        st.stop()

# Sesión activa (siempre con strings válidos para RateLimiter y auditoría)
st.session_state.ultimo_acceso_ts = time.time()
usuario_actual: dict[str, Any] = (
    st.session_state.get("auth_user")
    if isinstance(st.session_state.get("auth_user"), dict)
    else (
        st.session_state.get("auth_usuario")
        if isinstance(st.session_state.get("auth_usuario"), dict)
        else {"email": "ejecutivo@marketwatch.ec", "rol": "admin", "autenticado": True}
    )
)
user_email = str(usuario_actual.get("email") or "ejecutivo@marketwatch.ec").strip()
user_rol = str(usuario_actual.get("rol") or "admin").strip()
user_metodo = str(usuario_actual.get("metodo") or "Blindaje activo").strip()


def _cerrar_sesion_usuario() -> None:
    mod_seg.registrar_evento_seguridad(
        evento="LOGOUT",
        usuario=user_email,
        rol=user_rol,
        detalle="Cierre de sesión voluntario por el usuario.",
        riesgo="BAJO",
    )
    st.session_state.auth_usuario = None
    st.session_state.auth_user = None
    st.session_state.ultimo_acceso_ts = None
    st.session_state.turno_activo = None
    st.session_state.ultimo_resultado = None
    st.session_state.historial = []
    st.session_state.mensajes = []
    st.session_state.ultimo_audio_hash = None
    st.session_state.last_audio_md5 = None
    st.session_state.consulta_en_curso = False
    st.session_state.mic_key += 1


try:
    mod_motor, motor = cargar_motor(MOTOR_PATH.stat().st_mtime)
    mod_exp = cargar_exportador()
    modelos_disponibles = motor.listar_modelos_disponibles()
except Exception as exc:
    st.error(f"No se pudo inicializar Market Watch: {mod_seg.sanitizar_salida(exc)}")
    st.stop()

embed_info = obtener_embed_cacheado(motor.pbi, st.session_state.pbi_refresh_nonce)
paginas_pbi = embed_info.get("paginas") or []


def _limpiar_todos_filtros_pbi() -> None:
    st.session_state.anios = []
    st.session_state.provincias = []
    st.session_state.cantones = []
    st.session_state.sectores_ciiu_n1 = []
    st.session_state.pagina_pbi_activa = None
    st.session_state.pbi_pagina_id = None
    st.session_state.pbi_filtros_sync = {}
    st.session_state.sel_pagina_pbi = None
    st.session_state.pbi_reset_key += 1
    st.session_state.pbi_force_remove_filters = True


def _aplicar_sincronizacion_pbi(filtros_det: dict[str, Any]) -> bool:
    anios = filtros_det.get("anios") or []
    provs = filtros_det.get("provincias") or []
    cantones = filtros_det.get("cantones") or []
    sectores_n1 = filtros_det.get("sectores_ciiu_n1") or []
    pag_sug = filtros_det.get("pagina_pbi_sugerida")
    pag_id = _resolver_pagina_id(pag_sug, paginas_pbi)

    if not any((anios, provs, cantones, sectores_n1, pag_id)):
        return False

    st.session_state.anios = list(anios)
    st.session_state.provincias = list(provs)
    st.session_state.cantones = list(cantones)
    st.session_state.sectores_ciiu_n1 = list(sectores_n1)
    st.session_state.pbi_filtros_sync = {
        "anios": list(anios),
        "provincias": list(provs),
        "cantones": list(cantones),
        "sectores_ciiu_n1": list(sectores_n1),
    }
    if pag_id:
        st.session_state.pbi_pagina_id = pag_id
        st.session_state.pagina_pbi_activa = pag_id
    st.session_state.pbi_force_remove_filters = False
    return True


# ---------------------------------------------------------------------------
# Sidebar Colapsable (respaldo de Motor Power BI, Voz Ecuador y Perfil)
# ---------------------------------------------------------------------------
with st.sidebar:
    st.title(":material/tune: Ajustes Market Watch")
    st.caption("🛡️ Blindaje activo (Prompt/DAX Firewall + Rate Limit)")
    if REQUIRE_LOGIN:
        st.caption(f"👤 **{user_email}** (`{user_rol}` · {user_metodo})")
        if st.button("🔒 Cerrar sesión", width="stretch", key="btn_logout_sidebar"):
            _cerrar_sesion_usuario()
            st.rerun()
    st.divider()
    modo_pbi = st.radio(
        "Motor Power BI",
        options=[
            "Power BI JS SDK (Token AAD)",
            "Iframe Directo (Sesión Microsoft)",
        ],
        index=0,
    )
    if st.button("Renovar token Power BI", icon=":material/refresh:", width="stretch"):
        st.session_state.pbi_refresh_nonce += 1
        st.rerun()

    st.divider()
    MODOS_PERFIL = {
        "Automático (Smart Router)": "automatico",
        "Día a día (Rápido)": "rapido",
        "Análisis más detallado": "detallado",
    }
    modo_label = st.radio("Perfil por defecto (Automático)", options=list(MODOS_PERFIL.keys()), index=0)
    perfil_sidebar = MODOS_PERFIL[modo_label]
    st.caption(f"Modelos activos en tu API Key: **{len(modelos_disponibles)}**")

    st.divider()
    voz_activa = st.toggle("Voz neuronal Ecuador (TTS)", value=True)
    voz_ecuador = st.selectbox(
        "Voz seleccionada",
        options=["es-EC-LuisNeural", "es-EC-AndreaNeural"],
        disabled=not voz_activa,
    )

    st.divider()
    if st.button("Borrar todo el historial", icon=":material/delete_sweep:", width="stretch"):
        st.session_state.historial = []
        st.session_state.mensajes = []
        st.session_state.turno_activo = None
        st.session_state.ultimo_resultado = None
        st.session_state.ultimo_audio_hash = None
        st.session_state.last_audio_md5 = None
        st.session_state.pending_prompt_text = None
        st.session_state.consulta_en_curso = False
        st.session_state.mic_key += 1
        st.session_state.prompt_key += 1
        st.rerun()


# ===========================================================================
# BLOQUE 1 — CABECERA EJECUTIVA CO-BRANDED (MARKET WATCH × AI STUDIO)
# ===========================================================================
report_name = embed_info.get("report_name") or "Ventas SRI Pro"
filtros_activos = st.session_state.pbi_filtros_sync or {}

logo_mw_b64 = _cargar_imagen_b64(str(BASE_DIR / "assets" / "logo_marketwatch.jpg"))
logo_ai_file = (
    BASE_DIR / "assets" / "logo_ai_studio.jpg"
    if (BASE_DIR / "assets" / "logo_ai_studio.jpg").exists()
    else BASE_DIR / "assets" / "AI STUDIO LOGO.png"
)
logo_ai_b64 = _cargar_imagen_b64(str(logo_ai_file))
logo_ai_mime = "image/jpeg" if logo_ai_file.suffix.lower() in (".jpg", ".jpeg") else "image/png"

chips: list[str] = []
if filtros_activos.get("anios"):
    chips.append("Año " + ",".join(str(x) for x in filtros_activos["anios"]))
if filtros_activos.get("provincias"):
    chips.extend(str(x) for x in filtros_activos["provincias"])
if filtros_activos.get("cantones"):
    chips.extend(str(x) for x in filtros_activos["cantones"])
if filtros_activos.get("sectores_ciiu_n1"):
    for s in filtros_activos["sectores_ciiu_n1"]:
        s_str = str(s)
        chips.append(s_str[:28] + "…" if len(s_str) > 30 else s_str)
chips_html = " ".join(f'<span class="mw-badge">{html.escape(c)}</span>' for c in chips)

img_mw_html = (
    f'<img src="data:image/jpeg;base64,{logo_mw_b64}" alt="Market Watch" />'
    if logo_mw_b64
    else ""
)
img_ai_html = (
    f'<img src="data:{logo_ai_mime};base64,{logo_ai_b64}" alt="AI Studio Human Prime" />'
    if logo_ai_b64
    else ""
)

st.html(
    f'<div class="mw-cobrand-banner">'
    f'  <div class="mw-brand-left">'
    f"    {img_mw_html}"
    f'    <div class="mw-brand-title-block">'
    f'      <div class="mw-brand-main">Market Watch · Inteligencia Económica Multi-Agente</div>'
    f'      <div class="mw-brand-sub">Modelo Power BI ({html.escape(report_name)}) · Radar Quincenal × Playbook McKinsey</div>'
    f'      <div style="margin-top:4px; display:flex; flex-wrap:wrap; gap:0.35rem;">{chips_html}</div>'
    f"    </div>"
    f"  </div>"
    f'  <div class="mw-brand-right">'
    f'    <div class="mw-ai-caption">Desarrollado por<br/><span>AI Studio — Human Prime</span><br/>Arquitectura de IA</div>'
    f"    {img_ai_html}"
    f"  </div>"
    f"</div>"
)

if REQUIRE_LOGIN:
    b1_tit, b1_pag, b1_clr, b1_out = st.columns([2.6, 2.2, 1.0, 0.85], vertical_alignment="center")
else:
    b1_tit, b1_pag, b1_clr = st.columns([3.0, 2.3, 1.0], vertical_alignment="center")
    b1_out = None

with b1_tit:
    escuchando_estado = bool(st.session_state.get("consulta_en_curso") or st.session_state.get("ultima_transcripcion"))
    clase_pulso = "mw-pulse-dot listening" if escuchando_estado else "mw-pulse-dot"
    txt_pulso = "Copiloto de Voz · Activo" if escuchando_estado else "Copiloto de Voz · Listo"
    st.html(
        f'<div style="display:flex; flex-wrap:wrap; align-items:center; gap:0.55rem;">'
        f'<span class="mw-voice-status"><span class="{clase_pulso}"></span>{txt_pulso}</span>'
        f'<span class="mw-top-bar-sub">13 páginas Power BI · 4 Agentes IA · 6 Gráficos 300 DPI</span>'
        f"</div>"
    )

with b1_pag:
    if paginas_pbi:
        opciones_pag = [None] + [p["name"] for p in paginas_pbi]
        nombres_pag = {p["name"]: p["displayName"] for p in paginas_pbi}
        idx_actual = (
            opciones_pag.index(st.session_state.pbi_pagina_id)
            if st.session_state.pbi_pagina_id in opciones_pag
            else 0
        )
        pag_sel = st.selectbox(
            "Página PBIR",
            options=opciones_pag,
            index=idx_actual,
            format_func=lambda pid: "Página por defecto (Consolidado)" if pid is None else nombres_pag.get(pid, pid),
            label_visibility="collapsed",
            key="sel_pagina_pbi",
        )
        st.session_state.pbi_pagina_id = pag_sel
        st.session_state.pagina_pbi_activa = pag_sel

with b1_clr:
    if st.button(
        "🧹 Limpiar filtros",
        type="secondary",
        width="stretch",
        key="btn_limpiar_filtros_pbi",
    ):
        _limpiar_todos_filtros_pbi()
        st.rerun()

if REQUIRE_LOGIN and b1_out is not None:
    with b1_out:
        if st.button(
            "🔒 Salir",
            width="stretch",
            key="btn_logout_header",
        ):
            _cerrar_sesion_usuario()
            st.rerun()


# ===========================================================================
# BLOQUE 2 — POWER BI (100 % ANCHO REAL FULL-BLEED, height=820)
# ===========================================================================
try:
    if not embed_info.get("ok") and modo_pbi.startswith("Power BI JS SDK"):
        st.warning(
            f"No se pudo obtener embedUrl con token AAD ({mod_seg.sanitizar_salida(embed_info.get('error'))}). "
            "Mostrando respaldo de Iframe Directo."
        )

    renderizar_visor_powerbi_full(
        embed_info=embed_info,
        modo_pbi=modo_pbi,
        pagina_id=st.session_state.pbi_pagina_id,
        filtros_sync=st.session_state.pbi_filtros_sync,
        reset_key=st.session_state.pbi_reset_key,
        forzar_remove_filters=bool(st.session_state.pbi_force_remove_filters),
    )
    if st.session_state.pbi_force_remove_filters:
        st.session_state.pbi_force_remove_filters = False
except Exception as exc_pbi:
    st.error(f"Error protegido al renderizar Power BI: {mod_seg.sanitizar_salida(str(exc_pbi))}")


# ===========================================================================
# BLOQUE 3 — COPILOTO DE GEMINI VOZ (100 % ANCHO, UX MINIMALISTA SIN FRICCIÓN)
# ===========================================================================
with st.container(border=True):
    st.html('<div class="mw-copilot-bar"></div>')

    opciones_modelo = ["__AUTO__"] + [m["id"] for m in modelos_disponibles]
    etiquetas_modelo = {"__AUTO__": "Automático (Smart Router)"}
    for m in modelos_disponibles:
        etiquetas_modelo[m["id"]] = f"{m['id']} ({m['categoria']})"

    sel_prev = st.session_state.get("sel_modelo_directo", "__AUTO__")
    raz_prev = st.session_state.get("sel_raz_directo", "bajo")
    badge_modelo = sel_prev if sel_prev != "__AUTO__" else perfil_sidebar.capitalize()

    # Fila superior minimalista: Título + píldora discreta + [⚙️ Motor IA] + [🔄 Nueva consulta]
    f1_tit, f1_cfg, f1_new = st.columns([4.4, 1.05, 1.15], vertical_alignment="center")
    with f1_tit:
        st.html(
            f'<div style="display:flex; flex-wrap:wrap; align-items:center; gap:0.55rem;">'
            f'<span class="mw-section-title" style="margin:0;">Market Watch Copilot</span>'
            f'<span class="mw-badge mw-badge-ok">{badge_modelo} · {raz_prev.capitalize()}</span>'
            f"</div>"
        )
    with f1_cfg:
        with st.popover("⚙️ Motor IA", width="stretch"):
            modelo_directo = st.selectbox(
                "Modelo Gemini",
                options=opciones_modelo,
                format_func=lambda opt: etiquetas_modelo.get(opt, opt),
                key="sel_modelo_directo",
            )
            nivel_raz_sel = st.selectbox(
                "Nivel de razonamiento",
                options=["bajo", "medio", "alto"],
                format_func=lambda r: {"bajo": "Bajo", "medio": "Medio", "alto": "Alto"}[r],
                key="sel_raz_directo",
            )
            temp_dax = st.slider(
                "Temperatura DAX (Precisión)",
                min_value=0.0,
                max_value=1.0,
                value=float(st.session_state.temp_dax_val),
                step=0.1,
                key="slider_temp_dax_pop",
            )
            temp_voz = st.slider(
                "Temperatura Voz / Análisis",
                min_value=0.0,
                max_value=1.0,
                value=float(st.session_state.temp_voz_val),
                step=0.1,
                key="slider_temp_voz_pop",
            )
            st.session_state.temp_dax_val = temp_dax
            st.session_state.temp_voz_val = temp_voz
            if temp_dax > 0.3:
                st.warning("Temp DAX > 0.3 puede variar sintaxis. Recomendado: 0.0–0.2.")
            auto_sync = st.toggle(
                "Auto-sincronizar Power BI",
                value=False,
                key="toggle_auto_sync_pbi",
            )
    with f1_new:
        if st.button(
            "🔄 Nueva consulta",
            width="stretch",
            key="btn_nueva_consulta_limpiar",
        ):
            st.session_state.turno_activo = None
            st.session_state.ultimo_resultado = None
            st.session_state.consulta_activa = None
            st.session_state.pdf_query_hash = None
            st.session_state.pop("pdf_ejecutivo_bytes", None)
            st.session_state.ultimo_audio_hash = None
            st.session_state.last_audio_md5 = None
            st.session_state.ultima_transcripcion = None
            st.session_state.ultimo_error_copilot = None
            st.session_state.pending_prompt_text = None
            st.session_state["consulta_en_curso"] = False
            st.session_state.mic_key += 1
            st.session_state.prompt_key += 1
            st.rerun()

    if modelo_directo != "__AUTO__":
        perfil_ef = "manual"
        modelo_manual_ef: Optional[str] = modelo_directo
    else:
        perfil_ef = perfil_sidebar
        modelo_manual_ef = None

    def _ejecutar_consulta_completa(
        pregunta: str,
        origen: str = "Consulta Libre",
        filtros_hint: Optional[dict[str, Any]] = None,
    ) -> bool:
        """Pipeline unificado (RateLimiter + Firewall + Power BI + Gemini + TTS + estado reactivo `consulta_activa`)."""
        st.session_state["consulta_en_curso"] = False

        pregunta_limpia = str(pregunta or "").strip()
        if not pregunta_limpia:
            st.warning("Escribe una consulta o graba un audio primero.")
            return False

        rl_check = rate_limiter.verificar_y_registrar(user_email, rol=user_rol)
        if not rl_check.get("permitido", False):
            aviso_rl = str(rl_check.get("motivo") or "Límite de consultas alcanzado.")
            st.session_state.ultimo_error_copilot = aviso_rl
            st.warning(aviso_rl)
            return False

        st.session_state["consulta_en_curso"] = True
        try:
            cfg_inf = mod_motor.ConfiguracionInferencia(
                perfil=perfil_ef,
                modelo_manual=modelo_manual_ef,
                nivel_razonamiento=nivel_raz_sel,
                temperatura_dax=st.session_state.temp_dax_val,
                temperatura_voz=st.session_state.temp_voz_val,
            )
            with st.spinner("Analizando datos en Power BI con Gemini..."):
                try:
                    res = motor.responder_pregunta(
                        pregunta_limpia,
                        cfg=cfg_inf,
                        usuario=user_email,
                        rol=user_rol,
                    )
                except Exception as exc:
                    err_seguro = mod_seg.sanitizar_salida(exc)
                    res = {
                        "ok": False,
                        "pregunta": pregunta_limpia,
                        "dax": "",
                        "intencion": "",
                        "tipo_grafico": "tabla",
                        "filtros_detectados": {},
                        "df": pd.DataFrame(),
                        "df_numerico": pd.DataFrame(),
                        "respuesta_ejecutiva": f"Error al ejecutar la consulta: {err_seguro}",
                        "secciones_informe": {},
                        "informe_detallado": "",
                        "guion_voz": "",
                        "telemetria": {"latencia_total_ms": 0.0},
                        "error": err_seguro,
                    }

                audio_mp3: Optional[bytes] = None
                tts_engine = ""
                if voz_activa and res.get("guion_voz"):
                    try:
                        audio_mp3, tts_engine = sintetizar_voz_mp3(res["guion_voz"], voz=voz_ecuador)
                    except Exception:
                        audio_mp3, tts_engine = None, "no_disponible"

            res["audio_bytes"] = audio_mp3
            res["motor_tts"] = tts_engine
            res["autoplay_pendiente"] = True

            # Historial liviano en RAM: máximo 8 turnos, SIN binarios ni DataFrames
            tel_res = res.get("telemetria") or {}
            entrada_liviana = {
                "pregunta": pregunta_limpia,
                "respuesta_ejecutiva": str(res.get("respuesta_ejecutiva") or ""),
                "modelo_dax": str(tel_res.get("modelo_dax_usado") or "Gemini"),
                "latencia_total_ms": float(tel_res.get("latencia_total_ms") or 0.0),
                "dax": str(res.get("dax") or ""),
                "ok": bool(res.get("ok")),
            }
            hist = list(st.session_state.get("historial") or [])
            hist.append(entrada_liviana)
            hist = hist[-8:]
            st.session_state["historial"] = hist
            st.session_state["mensajes"] = hist

            nuevo_item = {"pregunta": pregunta_limpia, "payload": res}
            st.session_state.turno_activo = nuevo_item
            st.session_state.ultimo_resultado = res
            st.session_state.ultimo_error_copilot = (
                None if res.get("ok") else (res.get("error") or res.get("respuesta_ejecutiva"))
            )

            # Estado canónico reactivo `consulta_activa` + invalidación estricta de caché PDF
            try:
                f2_q = cargar_modulos_fase2(_mtime_modulos_fase2())
                df_cruce_q = (
                    res.get("df_numerico")
                    if isinstance(res.get("df_numerico"), pd.DataFrame) and not res.get("df_numerico").empty
                    else res.get("df")
                )
                f_base_q = dict(st.session_state.pbi_filtros_sync or {})
                f_base_q.update(res.get("filtros_detectados") or {})
                if filtros_hint:
                    f_base_q.update({k: v for k, v in filtros_hint.items() if v})
                filtros_canon = f2_q["extraer_filtros_desde_consulta"](
                    pregunta_limpia,
                    df_cruce=df_cruce_q,
                    filtros_base=f_base_q,
                )
                unidad_q = f2_q["detectar_unidad_metrica"](df_cruce_q, pregunta=pregunta_limpia)
                q_hash = f2_q["calcular_query_hash"](pregunta_limpia, filtros_canon, df_cruce_q)
                st.session_state["consulta_activa"] = {
                    "origen": origen,
                    "pregunta_exacta": pregunta_limpia,
                    "filtros_detectados": filtros_canon,
                    "df_cruce": df_cruce_q,
                    "unidad_metrica": unidad_q,
                    "respuesta_copiloto": str(res.get("respuesta_ejecutiva") or ""),
                    "query_hash": q_hash,
                }
                if q_hash != st.session_state.get("pdf_query_hash"):
                    st.session_state.pop("pdf_ejecutivo_bytes", None)
                    st.session_state.pop("pdf_ejecutivo_pages", None)
            except Exception:
                st.session_state.pop("pdf_ejecutivo_bytes", None)

            if auto_sync and res.get("ok"):
                _aplicar_sincronizacion_pbi(res.get("filtros_detectados") or {})
            return True
        finally:
            st.session_state["consulta_en_curso"] = False

    try:
        if st.session_state.get("ultimo_error_copilot"):
            st.error(mod_seg.sanitizar_salida(st.session_state.ultimo_error_copilot))

        # Zona principal de acción: [1.8 Ventana de Prompt + Enviar] | [1.0 Micrófono]
        col_prompt, col_mic = st.columns([1.8, 1.0], gap="medium", vertical_alignment="top")

        with col_prompt:
            current_prompt_key = f"prompt_input_{st.session_state.prompt_key}"
            if st.session_state.get("pending_prompt_text") is not None:
                st.session_state[current_prompt_key] = st.session_state.pop("pending_prompt_text")

            st.text_area(
                "Escribe tu consulta o prompt",
                height=95,
                placeholder=(
                    "Ejemplo: Analiza las ventas del sector construcción en Quito, Guayaquil y Cuenca "
                    "entre 2023 y 2025 y dame riesgos y oportunidades..."
                ),
                key=current_prompt_key,
            )
            if st.button(
                "Enviar consulta",
                type="primary",
                icon=":material/send:",
                width="stretch",
                key="btn_enviar_consulta_prompt",
            ):
                texto_prompt = str(st.session_state.get(current_prompt_key, "") or "").strip()
                if not texto_prompt:
                    st.warning("Escribe una consulta o graba un audio primero.")
                else:
                    st.session_state.ultima_transcripcion = None
                    if _ejecutar_consulta_completa(texto_prompt, origen="Consulta Libre"):
                        st.session_state.prompt_key += 1
                        st.rerun()

        with col_mic:
            audio_file = st.audio_input(
                "Habla con Market Watch",
                key=f"mic_{st.session_state.mic_key}",
            )
            st.caption("Graba y suelta para consultar por voz · Procesado en memoria (LOPDP)")
            if st.session_state.get("ultima_transcripcion"):
                st.caption(f"🎙️ **Última transcripción:** {st.session_state.ultima_transcripcion}")

            if audio_file is not None:
                audio_bytes = audio_file.getvalue()
                if not audio_bytes:
                    st.error("No se pudo transcribir el audio: el archivo grabado está vacío (0 bytes).")
                elif len(audio_bytes) > 5 * 1024 * 1024:
                    st.error("No se pudo transcribir el audio: supera el límite máximo permitido de 5 MB.")
                else:
                    audio_hash = hashlib.md5(audio_bytes).hexdigest()
                    if audio_hash != st.session_state.get("last_audio_md5"):
                        st.session_state["last_audio_md5"] = audio_hash
                        st.session_state["ultimo_audio_hash"] = audio_hash
                        mime_type = getattr(audio_file, "type", None) or "audio/wav"
                        texto_transcrito = ""
                        err_transcripcion: Optional[str] = None
                        with st.spinner("Transcribiendo audio con Gemini..."):
                            try:
                                cfg_tr = mod_motor.ConfiguracionInferencia(
                                    perfil=perfil_ef,
                                    modelo_manual=modelo_manual_ef,
                                    nivel_razonamiento="bajo",
                                    temperatura_dax=st.session_state.temp_dax_val,
                                    temperatura_voz=st.session_state.temp_voz_val,
                                )
                                texto_transcrito = motor.transcribir_audio(
                                    audio_bytes,
                                    mime_type=mime_type,
                                    cfg=cfg_tr,
                                    usuario=user_email,
                                    rol=user_rol,
                                )
                            except Exception as exc:
                                err_transcripcion = mod_seg.sanitizar_salida(exc)

                        if err_transcripcion:
                            st.session_state.ultimo_error_copilot = f"No se pudo transcribir el audio: {err_transcripcion}"
                            st.error(st.session_state.ultimo_error_copilot)
                        elif not texto_transcrito.strip():
                            st.session_state.ultimo_error_copilot = (
                                "No se pudo transcribir el audio: no se detectó voz clara. Intenta grabar nuevamente."
                            )
                            st.error(st.session_state.ultimo_error_copilot)
                        else:
                            texto_limpio_voz = texto_transcrito.strip()
                            st.session_state.ultima_transcripcion = texto_limpio_voz
                            st.session_state["pending_prompt_text"] = texto_limpio_voz
                            st.info(f"🎙️ Transcripción detectada: **{texto_limpio_voz}**")
                            if _ejecutar_consulta_completa(texto_limpio_voz, origen="Voz"):
                                st.rerun()

        # Fila horizontal delgada con los 4 accesos rápidos sobrios
        qa1, qa2, qa3, qa4 = st.columns(4, gap="small")
        pregunta_rapida: Optional[str] = None
        if qa1.button("Macro 21-25", width="stretch", key="demo_macro_21_25"):
            pregunta_rapida = (
                "¿Cómo evolucionaron las ventas totales de Ecuador entre 2021 y 2025?"
            )
        if qa2.button("Top CIIU 25", width="stretch", key="demo_top_ciiu_25"):
            pregunta_rapida = (
                "¿Cuáles fueron los 5 macrosectores CIIU con mayores ventas totales en 2025?"
            )
        if qa3.button("Top Provincias 25", width="stretch", key="demo_top_prov_25"):
            pregunta_rapida = (
                "¿Cuáles fueron las 5 provincias con mayores ventas totales en 2025?"
            )
        if qa4.button("Margen Bruto 25", width="stretch", key="demo_margen_25"):
            pregunta_rapida = (
                "¿Cuál fue el margen bruto y la variación anual de ventas por macrosector CIIU en 2025?"
            )

        if pregunta_rapida:
            st.session_state.ultima_transcripcion = None
            if _ejecutar_consulta_completa(pregunta_rapida, origen="Consulta Libre"):
                st.rerun()

        # Selector en cascada de Biblioteca de Prompts Sectoriales (>= 200 cruces, @st.cache_data)
        prompts_lib = cargar_biblioteca_prompts()
        if prompts_lib:
            with st.expander(f"📚 Biblioteca de Prompts Ejecutivos ({len(prompts_lib)} cruces reales Power BI — Ejecución en 1 clic)", expanded=False):
                ventanas_disp = list(dict.fromkeys(p["ventana_pbi"] for p in prompts_lib))
                p_c1, p_c2, p_c3, p_c4 = st.columns([1.2, 1.7, 1.5, 1.0], vertical_alignment="bottom")
                with p_c1:
                    vent_sel = st.selectbox("Ventana PBI", options=ventanas_disp, key="cascade_ventana_pbi")
                macros_disp = list(
                    dict.fromkeys(p["macrosector_ciiu"] for p in prompts_lib if p["ventana_pbi"] == vent_sel)
                )
                with p_c2:
                    macro_sel = st.selectbox(
                        "Macrosector CIIU",
                        options=macros_disp,
                        format_func=lambda s: s[:48] + "…" if len(s) > 50 else s,
                        key="cascade_macro_ciiu",
                    )
                cruces_disp = [
                    p
                    for p in prompts_lib
                    if p["ventana_pbi"] == vent_sel and p["macrosector_ciiu"] == macro_sel
                ]
                with p_c3:
                    cruce_idx = st.selectbox(
                        "Tipo de Cruce",
                        options=list(range(len(cruces_disp))),
                        format_func=lambda i: cruces_disp[i]["tipo_cruce"],
                        key="cascade_tipo_cruce",
                    )
                prompt_elegido = cruces_disp[cruce_idx]
                with p_c4:
                    if st.button("⚡ Ejecutar", type="primary", width="stretch", key="btn_exec_prompt_cascada"):
                        st.session_state.ultima_transcripcion = None
                        origen_prm = f"Biblioteca de Prompts ({prompt_elegido.get('id', 'PRM')})"
                        hint_prm = {
                            "macrosector": prompt_elegido.get("macrosector_ciiu", ""),
                            "ventana_pbi": prompt_elegido.get("ventana_pbi", ""),
                        }
                        if _ejecutar_consulta_completa(
                            prompt_elegido["prompt"],
                            origen=origen_prm,
                            filtros_hint=hint_prm,
                        ):
                            st.rerun()
                st.caption(f"**Prompt seleccionado:** {prompt_elegido['prompt']}")

        # Fila 3 (visible cuando hay respuesta): Voz + Resumen corto (3 líneas) + Reflejar en Power BI
        activo = st.session_state.turno_activo
        if activo is not None:
            turno = activo["payload"]
            tel = turno.get("telemetria") or {}
            idx_uid = len(st.session_state.get("historial") or [])

            st.divider()
            f3_aud, f3_res, f3_sync = st.columns([1.4, 3.0, 1.2], vertical_alignment="center", gap="medium")

            with f3_aud:
                if turno.get("audio_bytes"):
                    st.audio(
                        turno["audio_bytes"],
                        format="audio/mp3",
                        autoplay=bool(turno.get("autoplay_pendiente", False)),
                        alt="Respuesta hablada del asistente Market Watch",
                    )
                    turno["autoplay_pendiente"] = False
                    if turno.get("motor_tts"):
                        st.caption(f"Voz: {turno['motor_tts']}")
                else:
                    st.caption("Audio desactivado o no disponible.")

            with f3_res:
                st.caption(f"**Consulta:** {activo['pregunta']}")
                if turno.get("ok"):
                    st.markdown(_escapar_dolar_markdown(turno.get("respuesta_ejecutiva", "")))
                else:
                    st.error(turno.get("respuesta_ejecutiva") or "No se pudo completar la consulta.")
                if modelo_directo != "__AUTO__" and tel.get("modelo_dax_usado") and tel.get("modelo_dax_usado") != modelo_directo:
                    st.warning(f"Fallback automático: `{modelo_directo}` → `{tel.get('modelo_dax_usado')}`.")

            with f3_sync:
                filtros_det = turno.get("filtros_detectados") or {}
                resumen_sync: list[str] = []
                if filtros_det.get("anios"):
                    resumen_sync.append("Año: " + ",".join(str(a) for a in filtros_det["anios"]))
                if filtros_det.get("provincias"):
                    resumen_sync.append("Prov: " + ",".join(filtros_det["provincias"]))
                if filtros_det.get("cantones"):
                    resumen_sync.append("Cantón: " + ",".join(filtros_det["cantones"]))
                if filtros_det.get("sectores_ciiu_n1"):
                    resumen_sync.append("Sector: " + ",".join(filtros_det["sectores_ciiu_n1"]))
                if filtros_det.get("pagina_pbi_sugerida"):
                    resumen_sync.append(f"Pág: {filtros_det['pagina_pbi_sugerida']}")

                if resumen_sync:
                    st.caption(" · ".join(resumen_sync))
                if st.button(
                    "🎯 Reflejar en Power BI",
                    width="stretch",
                    disabled=(not bool(resumen_sync)),
                    key=f"btn_reflejar_pbi_{idx_uid}",
                ):
                    if _aplicar_sincronizacion_pbi(filtros_det):
                        st.rerun()
    except Exception as exc_cop:
        st.error(f"Error protegido en el Copiloto IA: {mod_seg.sanitizar_salida(str(exc_cop))}")


# ===========================================================================
# BLOQUE 4 — PANEL ANALÍTICO: 6 GRÁFICOS EN VIVO (3 FILAS × 2 COLUMNAS, height=480)
# ===========================================================================
RADAR_DIR_ABS = BASE_DIR / "data" / "radar"
PDF_EXPORT_ABS = BASE_DIR / "exports" / "MarketWatch_AI_Reporte_Ejecutivo.pdf"

activo = st.session_state.turno_activo
consulta_activa: Optional[dict[str, Any]] = st.session_state.get("consulta_activa")
q_hash_activo = (
    str(consulta_activa.get("query_hash") or "")
    if isinstance(consulta_activa, dict)
    else ""
)
# REGLA DE INVALIDACIÓN ESTRICTA: nunca permitir descargar un PDF de una consulta anterior
if q_hash_activo and q_hash_activo != st.session_state.get("pdf_query_hash"):
    st.session_state.pop("pdf_ejecutivo_bytes", None)
    st.session_state.pop("pdf_ejecutivo_pages", None)

f2_mods = None
estado_radar: dict[str, Any] = {"disponible": False, "error": None}
df_pbi_activo = (
    consulta_activa.get("df_cruce")
    if isinstance(consulta_activa, dict) and consulta_activa.get("df_cruce") is not None
    else (
        (activo.get("payload") or {}).get("df_numerico")
        if isinstance(activo, dict)
        else None
    )
)
pack_elite: Optional[dict[str, Any]] = None
matriz_contextual_ui = None
cruce_titulo_activo = ""

try:
    f2_mods = cargar_modulos_fase2(_mtime_modulos_fase2())
    estado_radar = f2_mods["cargar_estado_radar"](RADAR_DIR_ABS)
    if estado_radar.get("error"):
        st.error(f"Error leyendo caché de Radar en {RADAR_DIR_ABS}: {estado_radar['error']}")
    if not estado_radar.get("disponible"):
        estado_radar = f2_mods["ejecutar_pipeline_completo"](
            force_radar=False,
            df_pbi=df_pbi_activo,
            filtros_corte=st.session_state.pbi_filtros_sync or {},
            usar_llm=False,
            radar_dir=RADAR_DIR_ABS,
        )

    pack_elite = f2_mods["construir_6_graficos_elite"](
        df_pbi=df_pbi_activo,
        radar_tamizado=estado_radar.get("radar_tamizado"),
        consulta_activa=consulta_activa,
    )
    if estado_radar.get("matriz_estrategica") is not None:
        if isinstance(consulta_activa, dict) and consulta_activa.get("pregunta_exacta"):
            matriz_contextual_ui = f2_mods["contextualizar_matriz_para_consulta"](
                consulta_activa=consulta_activa,
                matriz_base=estado_radar["matriz_estrategica"],
                noticias_tamizadas=estado_radar.get("radar_tamizado"),
                usar_llm=False,
            )
        else:
            matriz_contextual_ui = estado_radar["matriz_estrategica"]

    cruce_titulo_activo = (
        str((consulta_activa.get("filtros_detectados") or {}).get("macrosector") or "Consulta Activa")
        if isinstance(consulta_activa, dict) and consulta_activa.get("pregunta_exacta")
        else ""
    )
    lbl_btn_pdf_top = (
        f"📄 Generar PDF de esta Consulta (4 Páginas)"
        if cruce_titulo_activo
        else "📄 Generar PDF Ejecutivo (4 Páginas)"
    )

    with st.container(border=True):
        rh_l, rh_r1, rh_r2, rh_r3 = st.columns([2.4, 1.15, 1.3, 1.45], vertical_alignment="center")
        with rh_l:
            fecha_rad = (
                estado_radar["radar_raw"].fecha_corte
                if estado_radar.get("radar_raw") is not None
                else "Sin corte"
            )
            n_aprob = (
                estado_radar["radar_tamizado"].total_aprobados
                if estado_radar.get("radar_tamizado") is not None
                else 0
            )
            st.html(
                f'<div class="mw-section-title" style="margin:0;">📊 Panel Analítico — 6 Gráficos en Vivo (3×2 · 300 DPI)</div>'
                f'<div style="font-size:0.80rem; color:#475569;">Corte Radar Quincenal: <b>{html.escape(str(fecha_rad))}</b> · '
                f'Alertas verificadas (≥7.0): <b>{n_aprob}</b> · Separación probatoria <code>[DATO DURO PBI/SRI]</code> vs. <code>[CONTEXTO RADAR VERIFICADO]</code></div>'
            )
        with rh_r1:
            if st.button("🔄 Actualizar Radar", width="stretch", key="btn_actualizar_radar_f2"):
                with st.spinner("Ejecutando pipeline de 4 agentes (Radar → Tamizado → Fusión → McKinsey)..."):
                    f2_mods["ejecutar_pipeline_completo"](
                        force_radar=True,
                        df_pbi=df_pbi_activo,
                        filtros_corte=st.session_state.pbi_filtros_sync or {},
                        usar_llm=True,
                        radar_dir=RADAR_DIR_ABS,
                    )
                st.rerun()
        with rh_r2:
            if st.button("🔊 Escuchar Resumen Ejecutivo", width="stretch", key="btn_audio_resumen_30s"):
                mat_aud = estado_radar.get("matriz_estrategica")
                guion_30s = (
                    mat_aud.guion_audio_ejecutivo_30s
                    if mat_aud is not None
                    else (
                        (activo.get("payload") or {}).get("guion_voz", "")
                        if isinstance(activo, dict)
                        else ""
                    )
                )
                if guion_30s:
                    with st.spinner("Sintetizando resumen ejecutivo (20–30 s)..."):
                        aud_b, aud_eng = sintetizar_voz_mp3(guion_30s, voz=voz_ecuador)
                    st.session_state["audio_resumen_ejecutivo_bytes"] = aud_b
                    st.session_state["audio_resumen_ejecutivo_eng"] = aud_eng
                else:
                    st.warning("Ejecuta 'Actualizar Radar' primero para sintetizar el resumen ejecutivo.")
        with rh_r3:
            if st.button(
                lbl_btn_pdf_top,
                type="primary",
                width="stretch",
                key="btn_generar_pdf_3p_top",
            ):
                with st.spinner("Generando 6 gráficos en 300 DPI y compilando PDF Ejecutivo de 4 páginas..."):
                    try:
                        res_pdf = f2_mods["generar_y_guardar_pdf_ejecutivo"](
                            df_pbi=df_pbi_activo,
                            filtros_corte=st.session_state.pbi_filtros_sync or {},
                            radar_dir=RADAR_DIR_ABS,
                            output_path=PDF_EXPORT_ABS,
                            consulta_activa=consulta_activa,
                            usar_llm_contexto=True,
                        )
                        st.session_state["pdf_ejecutivo_bytes"] = res_pdf["pdf_bytes"]
                        st.session_state["pdf_ejecutivo_path"] = res_pdf["pdf_path"]
                        st.session_state["pdf_ejecutivo_pages"] = res_pdf["pages"]
                        st.session_state["pdf_query_hash"] = q_hash_activo
                        st.success(
                            f"PDF de esta consulta validado ({res_pdf['pages']} páginas exactas · "
                            f"{res_pdf['size_bytes'] / 1024:.1f} KB) guardado en exports/."
                        )
                    except Exception as exc_pdf_top:
                        st.error(f"Error generando PDF Ejecutivo (4 Páginas): {exc_pdf_top}")

        if cruce_titulo_activo and isinstance(consulta_activa, dict):
            st.caption(
                f"🔗 **Acoplamiento reactivo activo:** `{consulta_activa.get('origen', 'Consulta')}` · "
                f"Cruce: **{cruce_titulo_activo}** · Unidad: `{consulta_activa.get('unidad_metrica', 'USD_M')}`"
            )

        # Botones persistentes FUERA del if st.button (descarga + abrir en visor local Windows)
        if st.session_state.get("pdf_ejecutivo_bytes"):
            p_dl, p_open = st.columns([2.2, 1.4], gap="small")
            with p_dl:
                st.download_button(
                    label="⬇️ Descargar PDF Ejecutivo (4 Páginas)",
                    data=st.session_state["pdf_ejecutivo_bytes"],
                    file_name="MarketWatch_AI_Inteligencia_Economica.pdf",
                    mime="application/pdf",
                    type="primary",
                    width="stretch",
                    key="dl_pdf_ejecutivo_3p_top",
                )
            with p_open:
                if st.button("📂 Abrir PDF en visor local", width="stretch", key="btn_abrir_pdf_local_top"):
                    ruta_pdf_local = Path(st.session_state.get("pdf_ejecutivo_path") or str(PDF_EXPORT_ABS))
                    try:
                        if not ruta_pdf_local.exists():
                            ruta_pdf_local.parent.mkdir(parents=True, exist_ok=True)
                            ruta_pdf_local.write_bytes(st.session_state["pdf_ejecutivo_bytes"])
                        if hasattr(os, "startfile"):
                            os.startfile(str(ruta_pdf_local))
                            st.info(f"Abriendo PDF en visor local: {ruta_pdf_local.name}")
                        else:
                            st.info("Usa el botón 'Descargar PDF Ejecutivo (3 Páginas)' en este entorno.")
                    except Exception as exc_open:
                        st.error(f"No se pudo abrir el visor local: {exc_open}")

        if st.session_state.get("audio_resumen_ejecutivo_bytes"):
            st.audio(
                st.session_state["audio_resumen_ejecutivo_bytes"],
                format="audio/mp3",
                autoplay=True,
                alt="Resumen ejecutivo hablado (20–30 s)",
            )

        kpis_e = pack_elite["kpis"]
        ek1, ek2, ek3, ek4 = st.columns(4)
        ek1.metric(kpis_e.get("kpi_1_titulo", "KPI Mes"), kpis_e["kpi_mes_valor"], kpis_e["kpi_mes_var"])
        ek2.metric(kpis_e.get("kpi_2_titulo", "KPI YTD"), kpis_e["kpi_ytd_valor"], kpis_e["kpi_ytd_var"])
        ek3.metric(kpis_e.get("kpi_3_titulo", "KPI 12M (Ult12 Ms)"), kpis_e["kpi_12m_valor"], kpis_e["kpi_12m_var"])
        ek4.metric(
            kpis_e.get("kpi_4_titulo", "% Margen Operativo"),
            kpis_e["margen_operativo"],
            kpis_e.get("margen_sub", "Modelo PBI SRI Pro"),
        )

        # Rejilla espaciosa de 3 filas × 2 columnas (gap="large", height=480, cero solapamientos)
        figs_e = pack_elite["figuras"]
        r1a, r1b = st.columns(2, gap="large")
        with r1a:
            with st.container(border=True):
                st.plotly_chart(figs_e["g1_cascada_yoy"], width="stretch", key="elite_g1")
        with r1b:
            with st.container(border=True):
                st.plotly_chart(figs_e["g2_pareto_8020"], width="stretch", key="elite_g2")

        r2a, r2b = st.columns(2, gap="large")
        with r2a:
            with st.container(border=True):
                st.plotly_chart(figs_e["g3_brecha_promedio"], width="stretch", key="elite_g3")
        with r2b:
            with st.container(border=True):
                st.plotly_chart(figs_e["g4_matriz_bcg"], width="stretch", key="elite_g4")

        r3a, r3b = st.columns(2, gap="large")
        with r3a:
            with st.container(border=True):
                st.plotly_chart(figs_e["g5_heatmap_ytd"], width="stretch", key="elite_g5")
        with r3b:
            with st.container(border=True):
                st.plotly_chart(figs_e["g6_serie_radar_overlay"], width="stretch", key="elite_g6")
except Exception as exc_f2:
    st.error(f"Error en el Panel de 6 Gráficos: {exc_f2}")


# ===========================================================================
# BLOQUE 5 — RADAR ESTRATÉGICO Y MATRIZ DE DECISIÓN (SIEMPRE VISIBLE EN FLUJO PRINCIPAL)
# ===========================================================================
with st.container(border=True):
    st.markdown("### 🏛️ Radar Estratégico y Matriz de Decisión")

    # Controles directos del PDF Ejecutivo (3 Páginas) siempre accesibles en el Dossier
    pdf_c1, pdf_c2 = st.columns([2.6, 1.5], vertical_alignment="center")
    with pdf_c1:
        st.caption(
            "Dossier Ejecutivo Multi-Agente — Power BI (Ventas SRI Pro) × Radar Quincenal · "
            "MarketWatch × AI Studio — Human Prime"
        )
    with pdf_c2:
        lbl_btn_pdf_dossier = (
            f"📄 Generar PDF de esta Consulta (4 Páginas) · {cruce_titulo_activo}"
            if cruce_titulo_activo
            else "📄 Generar / Descargar PDF Ejecutivo (4 Páginas)"
        )
        if st.button(
            lbl_btn_pdf_dossier,
            type="primary",
            width="stretch",
            key="btn_generar_pdf_3p_dossier",
        ):
            if f2_mods is None:
                st.error("Módulos Fase 2 no inicializados.")
            else:
                with st.spinner("Generando 6 gráficos en 300 DPI y PDF Ejecutivo de 4 páginas..."):
                    try:
                        res_pdf_d = f2_mods["generar_y_guardar_pdf_ejecutivo"](
                            df_pbi=df_pbi_activo,
                            filtros_corte=st.session_state.pbi_filtros_sync or {},
                            radar_dir=RADAR_DIR_ABS,
                            output_path=PDF_EXPORT_ABS,
                            consulta_activa=consulta_activa,
                            usar_llm_contexto=True,
                        )
                        st.session_state["pdf_ejecutivo_bytes"] = res_pdf_d["pdf_bytes"]
                        st.session_state["pdf_ejecutivo_path"] = res_pdf_d["pdf_path"]
                        st.session_state["pdf_ejecutivo_pages"] = res_pdf_d["pages"]
                        st.session_state["pdf_query_hash"] = q_hash_activo
                        st.success(
                            f"PDF listo ({res_pdf_d['pages']} páginas exactas · "
                            f"{res_pdf_d['size_bytes'] / 1024:.1f} KB)."
                        )
                    except Exception as exc_pdf_d:
                        st.error(f"Error generando PDF Ejecutivo (4 Páginas): {exc_pdf_d}")

    # Descarga y apertura local persistentes (siempre FUERA del if st.button)
    if st.session_state.get("pdf_ejecutivo_bytes"):
        d_dl, d_open = st.columns([2.2, 1.4], gap="small")
        with d_dl:
            st.download_button(
                label="Descargar PDF Ejecutivo (4 Páginas)",
                data=st.session_state["pdf_ejecutivo_bytes"],
                file_name="MarketWatch_AI_Inteligencia_Economica.pdf",
                mime="application/pdf",
                type="primary",
                width="stretch",
                key="dl_pdf_ejecutivo_3p_dossier",
            )
        with d_open:
            if st.button("📂 Abrir PDF en visor local", width="stretch", key="btn_abrir_pdf_local_dossier"):
                ruta_d = Path(st.session_state.get("pdf_ejecutivo_path") or str(PDF_EXPORT_ABS))
                try:
                    if not ruta_d.exists():
                        ruta_d.parent.mkdir(parents=True, exist_ok=True)
                        ruta_d.write_bytes(st.session_state["pdf_ejecutivo_bytes"])
                    if hasattr(os, "startfile"):
                        os.startfile(str(ruta_d))
                        st.info(f"Abriendo PDF en visor local: {ruta_d.name}")
                    else:
                        st.info("Usa el botón 'Descargar PDF Ejecutivo (3 Páginas)' en este entorno.")
                except Exception as exc_od:
                    st.error(f"No se pudo abrir el visor local: {exc_od}")

    st.divider()

    mat_obj = matriz_contextual_ui if matriz_contextual_ui is not None else (
        estado_radar.get("matriz_estrategica") if isinstance(estado_radar, dict) else None
    )
    if mat_obj is None:
        st.error(
            f"No se pudo cargar `04_matriz_estrategica.json` desde {RADAR_DIR_ABS}. "
            f"Detalle: {estado_radar.get('error') or 'archivo ausente'}. "
            "Haz clic en '🔄 Actualizar Radar' para regenerarlo."
        )
    else:
        st.info(mat_obj.sintesis_directiva)

        # (a) TABLA CONSOLIDADA DE PONDERACIONES Y PRIORIZACIÓN (7 COLUMNAS · 100.0% POR CATEGORÍA)
        st.markdown("#### a) Tabla Consolidada de Ponderaciones y Priorización (100.0% por Categoría)")
        _badge_prio = lambda p: f"🔴 {p}" if p == "CRÍTICO" else (f"🟠 {p}" if p == "ALTO" else f"🟡 {p}")
        filas_cons: list[dict[str, Any]] = []
        for o in sorted(mat_obj.oportunidades_alto_retorno, key=lambda x: -x.score_ponderado):
            filas_cons.append({
                "Categoría": "Oportunidades",
                "Factor/Iniciativa": f"#{o.ranking_importancia} {o.id} · {o.titulo}",
                "Peso %": f"{o.peso_pct:.1f}%",
                "Impacto": f"{o.impacto_1_10:.1f}",
                "Prob./Urg.": f"{o.urgencia_o_probabilidad_1_10:.1f}",
                "Score": f"{o.score_ponderado:.2f}",
                "Prioridad": _badge_prio(o.nivel_prioridad),
            })
        for r in sorted(mat_obj.riesgos_criticos, key=lambda x: -x.score_ponderado):
            filas_cons.append({
                "Categoría": "Riesgos",
                "Factor/Iniciativa": f"#{r.ranking_importancia} {r.id} · {r.titulo}",
                "Peso %": f"{r.peso_pct:.1f}%",
                "Impacto": f"{r.impacto_1_10:.1f}",
                "Prob./Urg.": f"{r.urgencia_o_probabilidad_1_10:.1f}",
                "Score": f"{r.score_ponderado:.2f}",
                "Prioridad": _badge_prio(r.nivel_prioridad),
            })
        for m in sorted(mat_obj.mitigaciones_accionables, key=lambda x: -x.score_ponderado):
            filas_cons.append({
                "Categoría": "Mitigaciones",
                "Factor/Iniciativa": f"#{m.ranking_importancia} {m.id}→{m.riesgo_id} · {m.titulo}",
                "Peso %": f"{m.peso_pct:.1f}%",
                "Impacto": f"{m.impacto_1_10:.1f}",
                "Prob./Urg.": f"{m.urgencia_o_probabilidad_1_10:.1f}",
                "Score": f"{m.score_ponderado:.2f}",
                "Prioridad": _badge_prio(m.nivel_prioridad),
            })
        for e in sorted(mat_obj.estrategias_profundas, key=lambda x: -x.score_ponderado):
            filas_cons.append({
                "Categoría": f"Estrategias ({e.horizonte.split(' ')[0]})",
                "Factor/Iniciativa": f"#{e.ranking_importancia} {e.id} · {e.titulo_ejecutivo}",
                "Peso %": f"{e.peso_pct:.1f}%",
                "Impacto": f"{e.impacto_1_10:.1f}",
                "Prob./Urg.": f"{e.urgencia_o_probabilidad_1_10:.1f}",
                "Score": f"{e.score_ponderado:.2f}",
                "Prioridad": _badge_prio(e.nivel_prioridad),
            })
        st.dataframe(pd.DataFrame(filas_cons), width="stretch", hide_index=True)

        # (b) 4 BLOQUES EXPANDIDOS Y VISIBLES: OPORTUNIDADES, RIESGOS, MITIGACIONES Y 9 ESTRATEGIAS
        st.markdown("#### b) Matriz de Oportunidades, Riesgos, Mitigaciones y Playbook de 9 Estrategias Accionables")
        c_op, c_ri = st.columns(2, gap="medium")
        with c_op:
            st.markdown("##### Oportunidades de Alto Retorno (5 · Suma 100.0%)")
            st.html(
                _card_semantica(
                    "mw-sem-op",
                    "mw-clr-op",
                    "Oportunidades (Ranking · 100%)",
                    [
                        f"**#{o.ranking_importancia} {o.id} [{o.peso_pct:.1f}% · Score {o.score_ponderado:.2f} · {o.nivel_prioridad}]:** "
                        f"{o.titulo} ({o.territorio} · {o.ventana_captura}) — {o.tamano_estimado_pbi}"
                        for o in sorted(mat_obj.oportunidades_alto_retorno, key=lambda x: -x.score_ponderado)
                    ],
                )
            )
        with c_ri:
            st.markdown("##### Riesgos Críticos (5 · Suma 100.0%)")
            st.html(
                _card_semantica(
                    "mw-sem-ri",
                    "mw-clr-ri",
                    "Riesgos Críticos (Ranking · 100%)",
                    [
                        f"**#{r.ranking_importancia} {r.id} [{r.peso_pct:.1f}% · Score {r.score_ponderado:.2f} · {r.nivel_prioridad}]:** "
                        f"{r.titulo} — Var: {r.variable_pbi_afectada} · Señal: {r.senal_temprana}"
                        for r in sorted(mat_obj.riesgos_criticos, key=lambda x: -x.score_ponderado)
                    ],
                )
            )

        st.markdown("##### Estrategias de Mitigación 1 a 1 (5 · Suma 100.0%)")
        st.html(
            _card_semantica(
                "mw-sem-mi",
                "mw-clr-mi",
                "Estrategias de Mitigación (Vinculadas R1–R5 · 100%)",
                [
                    f"**#{m.ranking_importancia} {m.id}→{m.riesgo_id} [{m.peso_pct:.1f}% · Score {m.score_ponderado:.2f} · {m.nivel_prioridad}]:** "
                    f"{m.titulo} — {m.accion_concreta} ({m.responsable} · {m.plazo})"
                    for m in sorted(mat_obj.mitigaciones_accionables, key=lambda x: -x.score_ponderado)
                ],
            )
        )

        st.markdown("##### Playbook de 9 Estrategias Accionables (Corto, Mediano y Largo Plazo · Suma 100.0%)")
        for hor in ("Corto Plazo (0–90 días)", "Mediano Plazo (3–12 meses)", "Largo Plazo (12–36 meses)"):
            st.markdown(f"**{hor}**")
            ests_h = sorted(
                [e for e in mat_obj.estrategias_profundas if e.horizonte == hor],
                key=lambda x: -x.score_ponderado,
            )
            ecols = st.columns(3, gap="small")
            for col_e, est in zip(ecols, ests_h):
                with col_e:
                    st.html(
                        f'<div class="mw-est-card">'
                        f'<div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:4px;">'
                        f'  <span style="font-weight:700; color:#9E2A2B;">#{est.ranking_importancia} · {html.escape(est.id)} · {html.escape(est.nivel_prioridad)}</span>'
                        f'  <span class="mw-badge mw-badge-brand">Peso {est.peso_pct:.1f}% · Score {est.score_ponderado:.2f}/10</span>'
                        f"</div>"
                        f'<div style="font-weight:700; color:#0D0E12; margin-bottom:4px;">{html.escape(est.titulo_ejecutivo)}</div>'
                        f'<div style="font-size:0.78rem; color:#475569; margin-bottom:4px;">Impacto: <b>{est.impacto_1_10:.1f}/10</b> · Urgencia: <b>{est.urgencia_o_probabilidad_1_10:.1f}/10</b></div>'
                        f'<div><b>Qué y por qué:</b> {html.escape(est.que_y_por_que_hacerlo)}</div>'
                        f'<div style="margin-top:4px;"><b>Cómo:</b> {html.escape(est.como_hacerlo)}</div>'
                        f'<div style="margin-top:4px;"><b>Cuándo:</b> {html.escape(est.cuando_hacerlo)}</div>'
                        f'<div style="margin-top:4px;"><b>Dónde:</b> {html.escape(est.donde_hacerlo)}</div>'
                        f'<div style="margin-top:4px; color:#0D0E12;"><b>KPI y Dueño:</b> {html.escape(est.kpi_y_responsable)}</div>'
                        f"</div>"
                    )

        # (c) CONCLUSIONES EJECUTIVAS EXTENSAS Y RECOMENDACIONES DIRECTIVAS EXTENSAS
        st.markdown("#### c) Conclusiones Ejecutivas Extensas y Recomendaciones Directivas Extensas")
        col_conc, col_rec = st.columns(2, gap="large")
        with col_conc:
            with st.container(border=True):
                st.markdown("##### Conclusiones Ejecutivas Extensas")
                st.markdown(_escapar_dolar_markdown(mat_obj.conclusiones_ejecutivas_extensas))
        with col_rec:
            with st.container(border=True):
                st.markdown("##### Recomendaciones Directivas Extensas")
                st.markdown(_escapar_dolar_markdown(mat_obj.recomendaciones_directivas_extensas))


# ===========================================================================
# BLOQUE 5B — ANEXOS OPERATIVOS (CONSULTA EN VIVO, RADAR/FUSIÓN, TABLA Y AUDITORÍA DAX)
# ===========================================================================
try:
    with st.container(border=True):
        tab_inf, tab_rad_fus, tab_tbl, tab_aud = st.tabs(
            [
                "📑 Síntesis de Consulta Viva (Word/Excel)",
                "📡 Radar Quincenal & 🔗 Fusión PBI + Radar",
                "📊 Tabla de Datos",
                "🔍 Auditoría DAX",
            ]
        )

        with tab_inf:
            turno = activo["payload"] if isinstance(activo, dict) else None
            hist_sesion = list(st.session_state.get("historial") or [])
            idx_uid = len(hist_sesion)
            if turno and turno.get("ok"):
                d_lbl, d_doc, d_xls = st.columns([3.4, 1.1, 1.1], vertical_alignment="center")
                with d_lbl:
                    st.markdown(f"**Consulta activa:** {_escapar_dolar_markdown(activo['pregunta'])}")
                try:
                    docx_bytes = mod_exp.generar_docx_informe(turno)
                    xlsx_bytes = mod_exp.generar_excel_con_graficos(turno)
                    with d_doc:
                        st.download_button(
                            label="📝 Word",
                            data=docx_bytes,
                            file_name=f"marketwatch_informe_{idx_uid}.docx",
                            mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                            width="stretch",
                            key=f"dl_docx_b5_{idx_uid}",
                        )
                    with d_xls:
                        st.download_button(
                            label="📊 Excel",
                            data=xlsx_bytes,
                            file_name=f"marketwatch_bi_{idx_uid}.xlsx",
                            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                            width="stretch",
                            key=f"dl_xlsx_b5_{idx_uid}",
                        )
                except Exception as exc_exp:
                    st.error(f"Error generando Word/Excel: {mod_seg.sanitizar_salida(str(exc_exp))}")
                sec = mod_exp._extraer_secciones_estructuradas(turno)
                st.markdown("#### 1. Evidencia Cuantitativa de la Consulta (Datos Reales Power BI)")
                st.markdown(_escapar_dolar_markdown(sec["evidencia_cuantitativa"]))
                st.markdown("#### 2. Cruce de Variables e Impacto Sectorial")
                st.markdown(_escapar_dolar_markdown(sec["cruce_variables"]))
            else:
                st.caption("Ejecuta una consulta por voz o texto en el Copiloto superior para ver su evidencia específica y exportar Word/Excel.")

        # --- Tab 2: Radar Quincenal & Fusión PBI + Radar ---
        with tab_rad_fus:
            tam_obj = estado_radar.get("radar_tamizado")
            fus_obj = estado_radar.get("fusion_evidencia")
            r_col, f_col = st.columns(2, gap="large")
            with r_col:
                st.markdown("##### 📡 Alertas Verificadas del Radar Quincenal (Score ≥ 7.0)")
                if tam_obj and tam_obj.eventos_aprobados:
                    st.caption(
                        f"Evaluados: **{tam_obj.total_evaluados}** · Aprobados (≥ {tam_obj.umbral_minimo}): "
                        f"**{tam_obj.total_aprobados}** · Descartados: **{tam_obj.total_descartados}**"
                    )
                    for ev in tam_obj.eventos_aprobados[:12]:
                        pol_badge = "🟢" if ev.polaridad == "Positiva" else ("🔴" if ev.polaridad == "Negativa" else "🟡")
                        st.markdown(
                            f"{pol_badge} **[{ev.score_relevancia:.1f}/10 · {ev.polaridad}]** "
                            f"[{ev.titular}]({ev.url}) — *{ev.fuente} ({ev.fecha})*  \n"
                            f"Sector: `{ev.Nivel1_Descripcion[:55]}` · {ev.impacto_esperado}"
                        )
                else:
                    st.info("Haz clic en **🔄 Actualizar Radar** para poblar eventos verificados.")
            with f_col:
                st.markdown("##### 🔗 Fusión de Evidencia (`[DATO DURO PBI/SRI]` vs. `[CONTEXTO RADAR VERIFICADO]`)")
                if fus_obj and fus_obj.hallazgos:
                    for h in fus_obj.hallazgos:
                        st.markdown(f"**{h.id} · {h.macrosector_ciiu}** ({h.territorio}) — _{h.relacion_probatoria}_")
                        st.markdown(f"- {h.dato_duro_pbi}")
                        st.markdown(f"- {h.contexto_radar_verificado}")
                        if h.citas_radar:
                            links = " · ".join(f"[{c.fuente} ({c.fecha_publicacion})]({c.url})" for c in h.citas_radar)
                            st.caption(f"Fuentes verificadas: {links}")
                        st.divider()
                else:
                    st.info("Sin hallazgos fusionados todavía.")

        if activo is None:
            with tab_tbl:
                st.caption("Sin tabla de consulta viva todavía. Ejecuta una consulta en el Copiloto superior.")
            with tab_aud:
                st.caption("Sin telemetría de consulta viva todavía.")
        else:
            turno = activo["payload"]
            tel = turno.get("telemetria") or {}
            hist_sesion = list(st.session_state.get("historial") or [])
            idx_uid = len(hist_sesion)

            # --- Tab 2: Tabla de Datos (tope 500 filas en pantalla; Excel conserva completo) ---
            with tab_tbl:
                df_leg = turno.get("df")
                df_num = turno.get("df_numerico")
                if isinstance(df_leg, pd.DataFrame) and not df_leg.empty:
                    k1, k2, k3 = st.columns(3)
                    k1.metric("Registros devueltos", f"{len(df_leg)}")
                    k2.metric("Columnas", f"{len(df_leg.columns)}")
                    if isinstance(df_num, pd.DataFrame) and not df_num.empty:
                        _, _, cols_m = _detectar_estructura_plotly(df_num)
                        if cols_m:
                            total_m = float(
                                pd.to_numeric(df_num[cols_m[0]], errors="coerce")
                                .replace([np.inf, -np.inf], np.nan)
                                .fillna(0.0)
                                .sum()
                            )
                            etq_tot = (
                                f"${total_m / 1_000_000:,.1f} M"
                                if abs(total_m) >= 1_000_000
                                else f"{total_m:,.2f}"
                            )
                            k3.metric(f"Suma {cols_m[0].replace('_', ' ')}", etq_tot)
                        else:
                            k3.metric("Estado Power BI", "OK")
                    else:
                        k3.metric("Estado Power BI", "OK")

                    if len(df_leg) > 500:
                        st.caption(
                            f"Mostrando las primeras 500 filas de {len(df_leg)} para mantener fluidez del navegador "
                            "(descarga el Excel para obtener la tabla completa)."
                        )
                    st.dataframe(df_leg.head(500), width="stretch", hide_index=True)
                else:
                    st.caption("Sin tabla de datos para esta consulta.")

            # --- Tab 3: Auditoría DAX + Historial liviano (máx. 8 turnos, sin binarios) ---
            with tab_aud:
                a1, a2, a3, a4 = st.columns(4)
                a1.metric("Modelo DAX", tel.get("modelo_dax_usado") or "N/A")
                a2.metric("Modelo Voz", tel.get("modelo_voz_usado") or "N/A")
                a3.metric("Razonamiento", str(tel.get("nivel_razonamiento", "N/A")).capitalize())
                a4.metric("Latencia total", f"{tel.get('latencia_total_ms', 0):,.0f} ms")

                st.caption(
                    f"Perfil: `{tel.get('perfil', 'N/A')}` · "
                    f"Temperaturas DAX/Voz: `{tel.get('temperatura_dax', 0.0)}` / `{tel.get('temperatura_voz', 0.3)}` · "
                    f"Reintentos DAX: `{tel.get('reintentos_dax', 0)}` · "
                    f"Desglose: DAX `{tel.get('latencia_dax_ms', 0):,.0f} ms` · "
                    f"Power BI `{tel.get('latencia_pbi_ms', 0):,.0f} ms` · "
                    f"Voz `{tel.get('latencia_voz_ms', 0):,.0f} ms`"
                )

                ajustes_compat = tel.get("ajustes_compatibilidad") or []
                if ajustes_compat:
                    st.info("Ajustes automáticos:\n- " + "\n- ".join(ajustes_compat))

                if turno.get("dax"):
                    st.code(turno["dax"], language="sql")

                if turno.get("guion_voz"):
                    st.caption(f"Guion hablado ({len(turno['guion_voz'].split())} palabras): {turno['guion_voz']}")

                if hist_sesion:
                    st.divider()
                    st.markdown(f"**Historial liviano de sesión (últimas {len(hist_sesion)} de máx. 8 consultas)**")
                    with st.container(height=320, border=True):
                        for i in range(len(hist_sesion) - 1, -1, -1):
                            item = hist_sesion[i]
                            with st.chat_message("user"):
                                st.markdown(item.get("pregunta", ""))
                            with st.chat_message("assistant"):
                                st.markdown(_escapar_dolar_markdown(item.get("respuesta_ejecutiva", "")))
                                st.caption(
                                    f"{item.get('modelo_dax', 'Gemini')} · "
                                    f"{item.get('latencia_total_ms', 0):,.0f} ms"
                                )
except Exception as exc_inf:
    st.error(f"Error protegido en el Informe Ejecutivo: {mod_seg.sanitizar_salida(str(exc_inf))}")

# Pie legal discreto (LOPDP Ecuador + Descargo de IA + Blindaje activo)
st.html(
    """
    <div style="margin-top:0.85rem; padding:0.7rem 1rem; background:#FFFFFF; border:1px solid #E2E8F0;
                border-radius:12px; color:#64748B; font-size:0.77rem; line-height:1.48;
                display:flex; flex-wrap:wrap; justify-content:space-between; align-items:center; gap:0.5rem;">
        <div>
            <strong style="color:#334155;">Aviso Legal y Cumplimiento LOPDP Ecuador:</strong>
            El audio del micrófono se procesa exclusivamente en memoria (cero almacenamiento en disco).
            Las cifras provienen del modelo semántico oficial de Power BI (Ventas SRI Pro); la interpretación estratégica
            generada por IA constituye apoyo gerencial y debe validarse antes de decisiones vinculantes.
        </div>
        <span class="mw-badge mw-badge-ok">🛡️ Blindaje activo</span>
    </div>
    """
)
