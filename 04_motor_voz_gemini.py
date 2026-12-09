"""
Motor NL-to-DAX, Registro Dinámico de Modelos Gemini, Audio y Síntesis Ejecutiva (Market Watch).

Arquitectura de producción:
  1. ModelRegistry: descubrimiento en vivo vía `client.models.list()` (cero modelos inventados),
     clasificación dinámica (rapido / balanceado / profundo) y perfiles ejecutivos
     (automatico / rapido / detallado / manual).
  2. ConfiguracionInferencia: control explícito de perfil, nivel de razonamiento (bajo / medio / alto)
     y temperaturas independientes para DAX y Voz/Síntesis.
  3. Adaptador defensivo `_llamar_gemini_seguro`: degradación automática ante 400 INVALID_ARGUMENT
     (thinking_config / temperature) y fallback ante 404/403 con caché de capacidades en sesión.
  4. Bucle de auto-reparación DAX (self-healing hasta 2 reintentos) + Smart Router automático.
  5. Formateo financiero humano (cero notación científica) + DataFrame numérico real para Plotly.
"""

from __future__ import annotations

import importlib.util
import json
import math
import os
import re
import sys
import time
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, Optional, Type

import pandas as pd
from dotenv import load_dotenv
from google import genai
from google.genai import types
from pydantic import BaseModel, Field

BASE_DIR = Path(__file__).resolve().parent
ENV_FILE = BASE_DIR / ".env"
DIR_CONFIG = BASE_DIR / "03_config"
DICCIONARIO_PATH = DIR_CONFIG / "diccionario_semantico.json"
CATALOGO_CIIU_PATH = DIR_CONFIG / "catalogo_ciiu_limpio.csv"
CONECTOR_PBI_PATH = BASE_DIR / "03_conector_powerbi.py"
SEGURIDAD_PATH = BASE_DIR / "07_seguridad_blindaje.py"

MAX_REINTENTOS_DAX = 2
TIPOS_GRAFICO_VALIDOS = ("linea", "barras", "tabla", "kpi")
PerfilModelo = Literal["automatico", "rapido", "detallado", "manual"]
NivelRazonamiento = Literal["bajo", "medio", "alto"]
CategoriaModelo = Literal["rapido", "balanceado", "profundo"]

_EXCLUIR_MODELOS_TOKENS = (
    "embedding",
    "imagen",
    "image",
    "veo",
    "aqa",
    "tts",
    "audio",
    "nano-banana",
    "robotics",
    "lyria",
    "learnlm",
)

_STOPWORDS_ES = {
    "a", "al", "algo", "ante", "anio", "anios", "ano", "anos", "como", "con",
    "contra", "cual", "cuales", "cuando", "cuanto", "cuantos", "de", "del",
    "desde", "donde", "ecuador", "el", "ella", "en", "entre", "era", "es",
    "esa", "ese", "eso", "esta", "este", "esto", "evolucion", "evolucionaron",
    "fue", "fueron", "ha", "han", "hasta", "hay", "la", "las", "le", "les",
    "lo", "los", "macro", "macrosector", "macrosectores", "mas", "mayor",
    "mayores", "mejor", "mejores", "menor", "menores", "mes", "meses", "mi",
    "muestra", "muestrame", "nivel", "o", "para", "pero", "por", "provincia",
    "provincias", "que", "quien", "se", "sector", "sectores", "segun", "sin",
    "sobre", "son", "su", "sus", "top", "total", "totales", "un", "una",
    "uno", "unos", "variacion", "venta", "ventas", "vendio", "exportacion",
    "exportaciones", "compra", "compras", "importacion", "importaciones",
    "margen", "operativo", "bruto", "pronostico", "pronosticos", "reales",
    "ciiu", "y", "ya", "canton", "cantones", "empresa", "empresas",
}

_COLS_ENTERO_KEYWORDS = (
    "anio", "ano", "year", "mes", "trimestre", "rank", "orden", "key",
    "cantidad", "conteo", "numero", "registros", "empresas",
)
_COLS_PCT_KEYWORDS = (
    "%", "pct", "porcentaje", "margen", "var", "crecimiento", "decrecimiento",
    "tasa", "participacion", "share", "ratio", "dif %",
)
_COLS_MILLONES_YA_ESCALADAS = ("(m usd)", "m usd", "millones", "(m)")


# ---------------------------------------------------------------------------
# Dataclass de configuración de inferencia
# ---------------------------------------------------------------------------
@dataclass
class ConfiguracionInferencia:
    """Control explícito de perfil, modelo, razonamiento y temperaturas."""

    perfil: PerfilModelo = "automatico"
    modelo_manual: Optional[str] = None
    nivel_razonamiento: NivelRazonamiento = "bajo"
    temperatura_dax: float = 0.0
    temperatura_voz: float = 0.3

    def __post_init__(self) -> None:
        if self.perfil not in ("automatico", "rapido", "detallado", "manual"):
            raise ValueError(f"Perfil inválido: {self.perfil}")
        if self.nivel_razonamiento not in ("bajo", "medio", "alto"):
            raise ValueError(f"Nivel de razonamiento inválido: {self.nivel_razonamiento}")
        self.temperatura_dax = round(max(0.0, min(1.5, float(self.temperatura_dax))), 2)
        self.temperatura_voz = round(max(0.0, min(1.5, float(self.temperatura_voz))), 2)
        if self.modelo_manual:
            self.modelo_manual = self.modelo_manual.strip().removeprefix("models/")


# ---------------------------------------------------------------------------
# Esquemas Pydantic para salidas JSON estrictas de Gemini
# ---------------------------------------------------------------------------
class FiltrosDetectados(BaseModel):
    anios: list[int] = Field(default_factory=list)
    provincias: list[str] = Field(default_factory=list)
    cantones: list[str] = Field(default_factory=list)
    sectores_ciiu_n1: list[str] = Field(
        default_factory=list,
        description=(
            "Descripciones exactas de DimCIIU[Nivel1_Descripcion] del catálogo oficial "
            "(ej. ['Construcción.'])."
        ),
    )
    tipo_contribuyente: list[str] = Field(default_factory=list)
    pagina_pbi_sugerida: Optional[str] = Field(
        default=None,
        description=(
            "Nombre visible exacto de la página más afín dentro de las 14 páginas operativas "
            "de Layout_PBIR.json (ej. 'Principal', 'Variación Anual', 'Top 20', "
            "'Margen Bruto Mensual', 'Análisis Por Sector CIIU 1')."
        ),
    )


class RespuestaDAX(BaseModel):
    dax: str = Field(description="Consulta DAX válida iniciando con EVALUATE o DEFINE.")
    intencion: str = Field(description="Resumen breve de lo que responde la consulta.")
    tipo_grafico_sugerido: Literal["linea", "barras", "tabla", "kpi"] = Field(
        description="Visualización más adecuada: linea, barras, tabla o kpi."
    )
    filtros_detectados: FiltrosDetectados = Field(default_factory=FiltrosDetectados)


class RespuestaEjecutiva(BaseModel):
    respuesta_ejecutiva: str = Field(
        min_length=10,
        description="Resumen gerencial corto (3 a 4 líneas) para vista rápida con cifras reales.",
    )
    evidencia_cuantitativa: str = Field(
        min_length=20,
        description="Análisis numérico basado estrictamente en los datos reales devueltos por Power BI.",
    )
    cruce_variables: str = Field(
        min_length=20,
        description=(
            "Análisis de cruce entre dimensiones/métricas y contexto externo (El Niño, "
            "estacionalidad o coyuntura del Ecuador) sin inventar cifras."
        ),
    )
    oportunidades: list[str] = Field(
        min_length=3,
        max_length=4,
        description="Lista exacta de 3 viñetas concretas de oportunidades comerciales/estratégicas para el cliente.",
    )
    riesgos: list[str] = Field(
        min_length=3,
        max_length=4,
        description="Lista exacta de 3 viñetas concretas de riesgos detectados en el sector o territorio.",
    )
    estrategias: list[str] = Field(
        min_length=3,
        max_length=4,
        description="Lista exacta de 3 estrategias accionables que los clientes pueden ejecutar.",
    )
    mitigaciones: list[str] = Field(
        min_length=3,
        max_length=4,
        description="Lista exacta de 3 acciones de mitigación frente a los riesgos identificados.",
    )
    conclusiones_recomendaciones: list[str] = Field(
        min_length=3,
        max_length=4,
        description="Lista exacta de 3 conclusiones y recomendaciones gerenciales de cierre.",
    )
    guion_voz: str = Field(
        min_length=40,
        description=(
            "Briefing ejecutivo hablado de ~1 minuto (entre 145 y 170 palabras) en español natural "
            "de Ecuador, redactado de corrido sin títulos, viñetas ni markdown, con decimales "
            "expresados con 'coma': cifra principal exacta de Power BI, cruce de variables y "
            "tendencia clave, principal oportunidad comercial y riesgo detectado, y cierre con "
            "recomendación estratégica accionable para gerencia."
        ),
    )


# Alias explícito para compatibilidad semántica
RespuestaEjecutivaSchema = RespuestaEjecutiva


FiltrosDetectados.model_rebuild()
RespuestaDAX.model_rebuild()
RespuestaEjecutiva.model_rebuild()


# ---------------------------------------------------------------------------
# Registro Dinámico de Modelos Gemini (cero modelos inventados)
# ---------------------------------------------------------------------------
def _extraer_version_modelo(model_id: str) -> tuple[int, int]:
    """Extrae tupla (major, minor) numérica desde el ID del modelo."""
    m = re.search(r"gemini-(\d+)(?:\.(\d+))?", model_id.lower())
    if not m:
        return (0, 0)
    major = int(m.group(1))
    minor = int(m.group(2)) if m.group(2) is not None else 0
    return (major, minor)


def _clasificar_categoria_modelo(model_id: str) -> CategoriaModelo:
    """Clasifica dinámicamente un modelo real en rapido, balanceado o profundo."""
    low = model_id.lower()
    major, _ = _extraer_version_modelo(low)
    if "lite" in low:
        return "rapido"
    if "pro" in low or "ultra" in low or (major >= 4 and "flash" not in low):
        return "profundo"
    if "flash" in low:
        return "balanceado"
    return "profundo" if major >= 4 else "balanceado"


def listar_modelos_disponibles(client: genai.Client) -> list[dict[str, Any]]:
    """
    Consulta en vivo `client.models.list()`, filtra modelos con soporte real de
    `generateContent` excluyendo embeddings/imagen/video/audio puro y los clasifica
    dinámicamente en `rapido`, `balanceado` y `profundo`.
    """
    modelos: list[dict[str, Any]] = []
    try:
        for m in client.models.list():
            raw_name = str(getattr(m, "name", "") or "").strip()
            model_id = raw_name.removeprefix("models/")
            if not model_id or "gemini" not in model_id.lower():
                continue

            actions = list(getattr(m, "supported_actions", None) or [])
            if actions and "generateContent" not in actions:
                continue

            low = model_id.lower()
            if any(tok in low for tok in _EXCLUIR_MODELOS_TOKENS):
                continue

            version = _extraer_version_modelo(model_id)
            categoria = _clasificar_categoria_modelo(model_id)
            es_preview = any(tok in low for tok in ("preview", "exp", "experimental"))
            display_name = str(getattr(m, "display_name", "") or model_id).strip()
            descripcion = str(getattr(m, "description", "") or "").strip()

            modelos.append(
                {
                    "id": model_id,
                    "nombre": display_name,
                    "categoria": categoria,
                    "version": version,
                    "es_preview": es_preview,
                    "descripcion": descripcion,
                }
            )
    except Exception as exc:
        env_model = os.getenv("GEMINI_MODEL", "").strip().removeprefix("models/")
        if env_model:
            print(
                f"[AVISO] No se pudo listar modelos vía API ({exc}). "
                f"Usando fallback desde .env: {env_model}",
                flush=True,
            )
            modelos.append(
                {
                    "id": env_model,
                    "nombre": env_model,
                    "categoria": _clasificar_categoria_modelo(env_model),
                    "version": _extraer_version_modelo(env_model),
                    "es_preview": False,
                    "descripcion": "Fallback desde .env",
                }
            )
        else:
            raise RuntimeError(
                f"No se pudo listar modelos desde Gemini API y GEMINI_MODEL no está definido: {exc}"
            ) from exc

    # Ordenar por: estable antes que preview, versión más reciente primero, id alfabético
    modelos.sort(
        key=lambda item: (
            0 if not item["es_preview"] else 1,
            -item["version"][0],
            -item["version"][1],
            item["id"],
        )
    )
    return modelos


class ModelRegistry:
    """Administra el catálogo vivo de modelos Gemini descubiertos y resuelve perfiles."""

    def __init__(self, client: genai.Client) -> None:
        self.client = client
        self.modelos: list[dict[str, Any]] = listar_modelos_disponibles(client)
        self.modelos_no_disponibles: set[str] = set()
        self.modelos_en_cooldown: dict[str, float] = {}

    def refrescar(self) -> list[dict[str, Any]]:
        self.modelos = listar_modelos_disponibles(self.client)
        return self.modelos

    def _esta_bloqueado(self, model_id: str) -> bool:
        if model_id in self.modelos_no_disponibles:
            return True
        expira = self.modelos_en_cooldown.get(model_id)
        if expira is not None:
            if time.time() < expira:
                return True
            self.modelos_en_cooldown.pop(model_id, None)
        return False

    def ids_disponibles(self) -> list[str]:
        return [m["id"] for m in self.modelos if not self._esta_bloqueado(m["id"])]

    def marcar_no_disponible(self, model_id: str) -> None:
        self.modelos_no_disponibles.add(model_id)

    def marcar_cooldown(self, model_id: str, segundos: int = 300) -> None:
        self.modelos_en_cooldown[model_id] = time.time() + segundos

    def por_categoria(self, categoria: CategoriaModelo) -> list[str]:
        """Retorna los IDs activos de una categoría ordenados por versión más reciente."""
        candidatos = [
            m
            for m in self.modelos
            if m["categoria"] == categoria and not self._esta_bloqueado(m["id"])
        ]
        # Preferir generación >= 3 cuando existe (en 2026 la familia 2.5 puede devolver 404 a cuentas nuevas)
        candidatos.sort(
            key=lambda item: (
                0 if not item["es_preview"] else 1,
                0 if item["version"][0] >= 3 else 1,
                -item["version"][0],
                -item["version"][1],
                item["id"],
            )
        )
        return [m["id"] for m in candidatos]

    def resolver_candidatos(
        self,
        perfil: PerfilModelo,
        modelo_manual: Optional[str] = None,
        etapa: Literal["dax", "voz", "escalado"] = "dax",
        excluir: Optional[set[str]] = None,
    ) -> list[str]:
        """Devuelve la cadena ordenada de modelos reales candidatos según perfil y etapa."""
        excluir_set = set(excluir or set())

        rapidos = self.por_categoria("rapido")
        balanceados = self.por_categoria("balanceado")
        profundos = self.por_categoria("profundo")
        todos = self.ids_disponibles()

        if perfil == "manual" and modelo_manual:
            elegido = modelo_manual.removeprefix("models/")
            # Si el usuario eligió explícitamente un modelo manual, siempre es prioridad #1
            cadena = [elegido] + [m for m in (balanceados + rapidos + profundos) if m != elegido]
            resultado = [elegido]
            for mid in cadena[1:]:
                if mid not in excluir_set and not self._esta_bloqueado(mid) and mid not in resultado:
                    resultado.append(mid)
            return resultado
        elif perfil == "rapido":
            cadena = rapidos + balanceados + profundos
        elif perfil == "detallado":
            # Priorizar modelos balanceados comprobados como estables (3.7 -> 3.6 -> 3.5)
            # antes de modelos con 404/503 o cuota limitada, siempre usando IDs descubiertos en vivo
            orden_estable = ("gemini-3.7-flash", "gemini-3.6-flash", "gemini-3.5-flash")
            estables_activos = [m for m in orden_estable if m in todos]
            resto_balanceados = [m for m in balanceados if m not in estables_activos]
            cadena = estables_activos + resto_balanceados + profundos + rapidos
        else:
            # Perfil "automatico" (Smart Router)
            if etapa == "escalado":
                cadena = balanceados + profundos + rapidos
            elif etapa == "voz":
                cadena = rapidos + balanceados + profundos
            else:
                # Intento 0 en automático usa el mejor modelo rápido
                cadena = rapidos + balanceados + profundos

        # Deduplicar preservando orden y aplicando exclusiones
        resultado: list[str] = []
        for mid in cadena:
            if mid not in excluir_set and not self._esta_bloqueado(mid) and mid not in resultado:
                resultado.append(mid)

        # Si las exclusiones vaciaron la lista, devolver cualquier disponible no bloqueado
        if not resultado:
            resultado = [m for m in todos if not self._esta_bloqueado(m)]

        return resultado


# ---------------------------------------------------------------------------
# Utilidades de carga dinámica, texto y formateo financiero humano
# ---------------------------------------------------------------------------
def _cargar_modulo_seguridad():
    """Importa 07_seguridad_blindaje.py dinámicamente desde la raíz del proyecto."""
    if not SEGURIDAD_PATH.exists():
        raise FileNotFoundError(f"No se encontró el módulo de seguridad en: {SEGURIDAD_PATH}")
    spec = importlib.util.spec_from_file_location("seguridad_blindaje_mw", SEGURIDAD_PATH)
    if spec is None or spec.loader is None:
        raise ImportError(f"No se pudo cargar el módulo de seguridad desde: {SEGURIDAD_PATH}")
    modulo = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = modulo
    spec.loader.exec_module(modulo)
    return modulo


def _cargar_modulo_conector_pbi():
    """Importa 03_conector_powerbi.py dinámicamente desde la raíz del proyecto."""
    if not CONECTOR_PBI_PATH.exists():
        raise FileNotFoundError(f"No se encontró el conector Power BI en: {CONECTOR_PBI_PATH}")
    spec = importlib.util.spec_from_file_location("conector_powerbi_mw", CONECTOR_PBI_PATH)
    if spec is None or spec.loader is None:
        raise ImportError(f"No se pudo cargar el módulo desde: {CONECTOR_PBI_PATH}")
    modulo = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = modulo
    spec.loader.exec_module(modulo)
    return modulo


def _normalizar_texto(texto: str) -> str:
    """Elimina tildes, convierte a minúsculas y compacta espacios."""
    if not texto:
        return ""
    sin_tildes = "".join(
        ch for ch in unicodedata.normalize("NFKD", str(texto)) if not unicodedata.combining(ch)
    )
    limpio = re.sub(r"[^a-zA-Z0-9\s\.]", " ", sin_tildes.lower())
    return re.sub(r"\s+", " ", limpio).strip()


def _limpiar_dax_markdown(dax_raw: str) -> str:
    """Elimina bloques markdown ```dax ... ``` si el modelo llegara a incluirlos."""
    texto = (dax_raw or "").strip()
    texto = re.sub(r"^```(?:dax|DAX)?\s*", "", texto)
    texto = re.sub(r"\s*```$", "", texto)
    return texto.strip()


def _estandarizar_guion_voz(guion: str, max_palabras: int = 180) -> str:
    """
    Limpia markdown/símbolos, estandariza decimales a texto hablado ('coma')
    y asegura un briefing hablado natural (~1 min, <= 180 palabras) para TTS en español de Ecuador.
    """
    texto = re.sub(r"[*_`#•]", "", guion or "").strip()
    # Miles + decimales estilo inglés (ej. 102,306.1 -> 102 mil 306 coma 1)
    texto = re.sub(
        r"\$?\b(\d{1,3}),(\d{3})\.(\d+)\b",
        lambda m: (
            f"{m.group(1)} mil {int(m.group(2)) if m.group(2) != '000' else ''} "
            f"coma {m.group(3)}"
        ).replace("  ", " "),
        texto,
    )
    # Miles enteros estilo inglés (ej. 102,306 -> 102 mil 306)
    texto = re.sub(
        r"\$?\b(\d{1,3}),(\d{3})\b",
        lambda m: f"{m.group(1)} mil {int(m.group(2)) if m.group(2) != '000' else ''}".strip(),
        texto,
    )
    # Decimales simples (ej. 86.9 o 22.67 -> 86 coma 9 / 22 coma 67)
    texto = re.sub(r"\$?\b(\d+)\.(\d+)\b", r"\1 coma \2", texto)
    texto = texto.replace("%", " por ciento").replace("$", "")
    texto = re.sub(r"\s+", " ", texto).strip()

    palabras = texto.split()
    if len(palabras) > max_palabras:
        recorte = " ".join(palabras[:max_palabras])
        ultimo_punto = recorte.rfind(".")
        if ultimo_punto >= int(len(recorte) * 0.55):
            texto = recorte[: ultimo_punto + 1].strip()
        else:
            texto = recorte.rstrip(",;:") + "."
    return texto


def _limpiar_lista_vinetas(items: list[str]) -> list[str]:
    """Normaliza viñetas eliminando prefijos redundantes y descartando vacíos."""
    limpias: list[str] = []
    for item in items or []:
        txt = re.sub(r"^(?:[-*•]+|\d+\.)\s*", "", str(item or "").strip()).strip()
        if txt:
            limpias.append(txt)
    return limpias


def ensamblar_informe_markdown(secciones: dict[str, Any]) -> str:
    """Ensambla el informe Markdown completo y trazable a partir de secciones_informe."""
    evidencia = str(secciones.get("evidencia_cuantitativa") or "").strip()
    cruce = str(secciones.get("cruce_variables") or "").strip()
    oportunidades = _limpiar_lista_vinetas(secciones.get("oportunidades") or [])
    riesgos = _limpiar_lista_vinetas(secciones.get("riesgos") or [])
    estrategias = _limpiar_lista_vinetas(secciones.get("estrategias") or [])
    mitigaciones = _limpiar_lista_vinetas(secciones.get("mitigaciones") or [])
    conclusiones = _limpiar_lista_vinetas(secciones.get("conclusiones_recomendaciones") or [])

    bloques = [
        "### 1. Evidencia Cuantitativa (Datos Reales Power BI)",
        evidencia or "Sin evidencia cuantitativa disponible.",
        "",
        "### 2. Cruce de Variables e Impacto Sectorial",
        cruce or "Sin análisis de cruce disponible.",
        "",
        "### 3. Oportunidades y Riesgos para el Cliente",
        "**Oportunidades:**",
        *([f"- {x}" for x in oportunidades] or ["- Sin oportunidades registradas."]),
        "",
        "**Riesgos:**",
        *([f"- {x}" for x in riesgos] or ["- Sin riesgos registrados."]),
        "",
        "### 4. Estrategias y Acciones de Mitigación",
        "**Estrategias:**",
        *([f"- {x}" for x in estrategias] or ["- Sin estrategias registradas."]),
        "",
        "**Mitigaciones:**",
        *([f"- {x}" for x in mitigaciones] or ["- Sin mitigaciones registradas."]),
        "",
        "### 5. Conclusiones y Recomendaciones Gerenciales",
        *([f"- {x}" for x in conclusiones] or ["- Sin recomendaciones registradas."]),
    ]
    return "\n".join(bloques).strip()


def _es_numero_valido(val: Any) -> bool:
    if val is None or isinstance(val, bool):
        return False
    if isinstance(val, (int, float)):
        return not (math.isnan(val) or math.isinf(val))
    try:
        num = float(val)
        return not (math.isnan(num) or math.isinf(num))
    except (TypeError, ValueError):
        return False


def formatear_monto_usd(valor: float, ya_en_millones: bool = False) -> str:
    """Convierte montos USD a formato humano legible sin notación científica."""
    signo = "-" if valor < 0 else ""
    abs_v = abs(valor)

    if ya_en_millones:
        if abs_v == 0:
            return "$0.0 millones"
        return f"{signo}${abs_v:,.1f} millones"

    if abs_v >= 1_000_000:
        millones = abs_v / 1_000_000.0
        decimales = 1 if millones >= 100 else 2
        return f"{signo}${millones:,.{decimales}f} millones"
    if abs_v == 0:
        return "$0.00"
    return f"{signo}${abs_v:,.2f}"


def formatear_porcentaje(valor: float, escala_decimal: bool = True) -> str:
    """Formatea razones/porcentajes con 2 decimales legibles."""
    pct = valor * 100.0 if escala_decimal else valor
    return f"{pct:,.2f}%"


def normalizar_dataframe_numerico(df: pd.DataFrame) -> pd.DataFrame:
    """Asegura tipos numéricos reales (float/int) limpios para gráficos Plotly."""
    if df is None or df.empty:
        return pd.DataFrame()
    df_num = df.copy()
    for col in df_num.columns:
        if pd.api.types.is_bool_dtype(df_num[col]):
            continue
        if pd.api.types.is_numeric_dtype(df_num[col]):
            col_norm = _normalizar_texto(str(col))
            if any(k in col_norm for k in _COLS_ENTERO_KEYWORDS):
                df_num[col] = pd.to_numeric(df_num[col], errors="coerce")
            else:
                df_num[col] = pd.to_numeric(df_num[col], errors="coerce").astype(float)
        else:
            no_nulos = [x for x in df_num[col].tolist() if pd.notna(x)]
            if no_nulos and all(_es_numero_valido(x) for x in no_nulos):
                df_num[col] = pd.to_numeric(df_num[col], errors="coerce").astype(float)
    return df_num


def formatear_dataframe_financiero(df: pd.DataFrame) -> pd.DataFrame:
    """
    Convierte columnas numéricas de un DataFrame de Power BI a formato financiero humano
    (cero notación científica): enteros limpios, porcentajes con 2 decimales y USD millones.
    """
    if df is None or df.empty:
        return pd.DataFrame()

    df_out = df.copy()

    for col in df_out.columns:
        serie = df_out[col]
        if not pd.api.types.is_numeric_dtype(serie):
            no_nulos = [x for x in serie.tolist() if pd.notna(x)]
            if not no_nulos or not all(_es_numero_valido(x) for x in no_nulos):
                continue
            serie_num = pd.to_numeric(serie, errors="coerce")
        else:
            if pd.api.types.is_bool_dtype(serie):
                continue
            serie_num = serie.astype(float)

        col_norm = _normalizar_texto(str(col))
        valores_validos = serie_num.dropna()
        if valores_validos.empty:
            continue

        if any(k in col_norm for k in _COLS_ENTERO_KEYWORDS):
            df_out[col] = serie_num.apply(
                lambda v: "Sin dato" if pd.isna(v) else f"{int(round(v))}"
            )
            continue

        if any(k in col_norm for k in _COLS_PCT_KEYWORDS):
            max_abs = float(valores_validos.abs().max())
            escala_decimal = max_abs <= 3.0
            df_out[col] = serie_num.apply(
                lambda v: "Sin dato"
                if pd.isna(v)
                else formatear_porcentaje(float(v), escala_decimal=escala_decimal)
            )
            continue

        ya_en_millones = any(k in col_norm for k in _COLS_MILLONES_YA_ESCALADAS)
        df_out[col] = serie_num.apply(
            lambda v: "Sin dato"
            if pd.isna(v)
            else formatear_monto_usd(float(v), ya_en_millones=ya_en_millones)
        )

    return df_out


# ---------------------------------------------------------------------------
# Carga de contexto semántico y búsqueda dinámica CIIU
# ---------------------------------------------------------------------------
class CatalogoSemantico:
    """Administra diccionario_semantico.json y catalogo_ciiu_limpio.csv para grounding de Gemini."""

    def __init__(
        self,
        diccionario_path: Path = DICCIONARIO_PATH,
        catalogo_ciiu_path: Path = CATALOGO_CIIU_PATH,
    ) -> None:
        if not diccionario_path.exists():
            raise FileNotFoundError(f"No se encontró el diccionario semántico: {diccionario_path}")
        if not catalogo_ciiu_path.exists():
            raise FileNotFoundError(f"No se encontró el catálogo CIIU limpio: {catalogo_ciiu_path}")

        self.diccionario: dict[str, Any] = json.loads(
            diccionario_path.read_text(encoding="utf-8")
        )
        self.df_ciiu: pd.DataFrame = pd.read_csv(catalogo_ciiu_path, encoding="utf-8-sig")

        self.df_ciiu["_norm_actividad"] = self.df_ciiu["actividad"].fillna("").map(_normalizar_texto)
        self.df_ciiu["_norm_nivel4"] = self.df_ciiu["nivel_4"].fillna("").map(_normalizar_texto)
        self.df_ciiu["_norm_nivel5"] = self.df_ciiu["nivel_5"].fillna("").map(_normalizar_texto)
        self.df_ciiu["_norm_nivel6"] = self.df_ciiu["nivel_6"].fillna("").map(_normalizar_texto)
        self.df_ciiu["_norm_ciiu"] = self.df_ciiu["ciiu"].fillna("").map(_normalizar_texto)

        self.macro_actividades: list[str] = self.diccionario.get("macro_actividades", [])
        self.resumen_esquema: str = self._construir_resumen_esquema()

    def _construir_resumen_esquema(self) -> str:
        """Construye un resumen compacto y exacto de las 17 tablas, 15 relaciones y 115 medidas."""
        esquema = self.diccionario.get("esquema_powerbi", {})
        tablas = esquema.get("tablas", [])
        relaciones = esquema.get("relaciones", [])
        medidas = esquema.get("medidas", [])

        lineas: list[str] = []
        lineas.append("=== TABLAS Y COLUMNAS OFICIALES DEL MODELO POWER BI ===")
        for t in tablas:
            cols = ", ".join(f"{c['nombre']} ({c['tipo']})" for c in t.get("columnas", []))
            lineas.append(f"- {t['tabla']}: {cols}")

        lineas.append("\n=== RELACIONES ACTIVAS ===")
        for r in relaciones:
            estado = "ACTIVA" if r.get("activa", True) else "INACTIVA"
            lineas.append(f"- {r['desde']} -> {r['hacia']} ({estado})")

        lineas.append(f"\n=== CATÁLOGO COMPLETO DE {len(medidas)} MEDIDAS DAX EXISTENTES ===")
        medidas_fmt: list[str] = []
        for m in medidas:
            nombre = m.get("medida", "")
            fmt = m.get("formato", "")
            if "%" in fmt:
                tag = "%"
            elif "M" in fmt and "$" in fmt:
                tag = "M USD"
            elif "$" in fmt:
                tag = "USD"
            else:
                tag = "general"
            medidas_fmt.append(f"[{nombre}] ({tag})")
        lineas.append(", ".join(medidas_fmt))

        lineas.append("\n=== VALORES OFICIALES DE REFERENCIA ===")
        lineas.append(
            "- DimTipoContribuyente[TipoContribuyente]: "
            + ", ".join(self.diccionario.get("segmentos_contribuyente", []))
        )
        lineas.append(
            "- Cobertura temporal: "
            + " | ".join(self.diccionario.get("cobertura_temporal", {}).get("rango", []))
        )
        lineas.append(
            "- Macro-actividades exactas en DimCIIU[Nivel1_Descripcion]: "
            + " ; ".join(f'"{a}"' for a in self.macro_actividades)
        )
        paginas_op = [
            p.get("titulo", "")
            for p in esquema.get("paginas_operativas", [])
            if p.get("titulo")
        ]
        if paginas_op:
            lineas.append(
                "- Páginas operativas exactas del reporte Power BI (usa SOLO uno de estos títulos "
                "en `pagina_pbi_sugerida`): " + " | ".join(f'"{p}"' for p in paginas_op)
            )

        return "\n".join(lineas)

    def buscar_contexto_ciiu(self, pregunta: str, top_k: int = 12) -> str:
        """Busca coincidencias CIIU exactas (sin tildes, case-insensitive) para la pregunta."""
        norm_q = _normalizar_texto(pregunta)
        tokens = [
            t for t in norm_q.split()
            if len(t) >= 3 and t not in _STOPWORDS_ES and not t.isdigit()
        ]
        codigos_explicitos = re.findall(r"\b[a-z]\d{2,4}(?:\.\d{1,2})?\b", norm_q)
        terminos = list(dict.fromkeys(codigos_explicitos + tokens))

        if not terminos:
            return (
                "No se detectaron palabras clave sectoriales específicas en la pregunta. "
                "Si la consulta agrupa por macrosector, usa DimCIIU[Nivel1_Descripcion]."
            )

        raices = []
        for t in terminos:
            raices.append(t)
            if len(t) >= 6 and t.endswith("es"):
                raices.append(t[:-2])
            elif len(t) >= 5 and t.endswith("s"):
                raices.append(t[:-1])
        raices = list(dict.fromkeys(raices))

        puntajes = pd.Series(0.0, index=self.df_ciiu.index)
        for termino in raices:
            esc = re.escape(termino)
            puntajes += self.df_ciiu["_norm_ciiu"].str.contains(esc, regex=True).astype(float) * 8.0
            puntajes += self.df_ciiu["_norm_actividad"].str.contains(esc, regex=True).astype(float) * 4.0
            puntajes += self.df_ciiu["_norm_nivel4"].str.contains(esc, regex=True).astype(float) * 3.5
            puntajes += self.df_ciiu["_norm_nivel5"].str.contains(esc, regex=True).astype(float) * 2.0
            puntajes += self.df_ciiu["_norm_nivel6"].str.contains(esc, regex=True).astype(float) * 1.5

        matches = self.df_ciiu[puntajes > 0].copy()
        if matches.empty:
            return (
                "No hubo coincidencias directas en el catálogo CIIU para los términos de la pregunta. "
                "Si requiere agrupación sectorial general, usa DimCIIU[Nivel1_Descripcion]."
            )

        matches["_score"] = puntajes[puntajes > 0]
        matches = matches.sort_values(
            by=["_score", "total_referencial"],
            ascending=[False, False],
        ).head(top_k)

        lineas = ["Coincidencias relevantes en catalogo_ciiu_limpio.csv (valores exactos):"]
        for _, row in matches.iterrows():
            lineas.append(
                f"- CIIU_Codigo: \"{row['ciiu']}\" | "
                f"Nivel1_Descripcion: \"{row['actividad']}\" | "
                f"Nivel4_Descripcion: \"{row['nivel_4']}\" | "
                f"Nivel6_Descripcion: \"{str(row['nivel_6'])[:140]}\""
            )
        return "\n".join(lineas)


# ---------------------------------------------------------------------------
# Motor principal NL-to-DAX + Audio + Síntesis Ejecutiva
# ---------------------------------------------------------------------------
class MotorMarketWatch:
    """Cerebro NL-to-DAX, transcripción de voz y síntesis ejecutiva sobre Power BI."""

    def __init__(
        self,
        connector: Optional[Any] = None,
        catalogo: Optional[CatalogoSemantico] = None,
        config_default: Optional[ConfiguracionInferencia] = None,
    ) -> None:
        if ENV_FILE.exists():
            load_dotenv(ENV_FILE, override=False)

        api_key = os.getenv("GEMINI_API_KEY", "").strip()
        if not api_key:
            raise EnvironmentError(
                "Falta GEMINI_API_KEY en .env. Configúrala antes de inicializar MotorMarketWatch."
            )

        self.client = genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(timeout=20_000),
        )
        self.seg = _cargar_modulo_seguridad()
        self.registry = ModelRegistry(self.client)
        self.catalogo: CatalogoSemantico = catalogo or CatalogoSemantico()
        self.config_default: ConfiguracionInferencia = config_default or ConfiguracionInferencia()

        if connector is not None:
            self.pbi = connector
        else:
            mod_pbi = _cargar_modulo_conector_pbi()
            self.pbi = mod_pbi.PowerBIConnector()

        # Caché de capacidades por modelo en sesión:
        # {model_id: {"thinking_incompatibles": set[str], "sin_temperature": bool}}
        self._capacidades_cache: dict[str, dict[str, Any]] = {}
        self._system_instruction_dax: str = self._construir_system_instruction_dax()

    def listar_modelos_disponibles(self) -> list[dict[str, Any]]:
        """Devuelve la lista viva de modelos Gemini utilizables descubiertos en la API Key."""
        return list(self.registry.modelos)

    def _construir_system_instruction_dax(self) -> str:
        return f"""
Eres un Arquitecto Senior de Power BI / Analysis Services (DAX) para Market Watch Ecuador.
Tu única misión es traducir preguntas de negocio en español a consultas DAX 100% válidas y ejecutables contra el modelo semántico de Market Watch.

REGLAS ESTRICTAS (CERO ALUCINACIONES):
1. Usa EXCLUSIVAMENTE tablas, columnas y medidas que aparezcan literalmente en el esquema provisto abajo. NUNCA inventes columnas ni medidas.
2. La consulta DAX DEBE iniciar con EVALUATE o DEFINE y retornar una tabla limpia.
3. PRECISIÓN ESTRICTA DE MÉTRICAS (OBLIGATORIO):
   - Por defecto consulta ÚNICAMENTE `[Total Ventas]` cuando el usuario pregunte por ventas, evolución, ranking o un sector (ej. "construcción", "comercio", "Azuay").
   - SOLO agrega `[Total Exportaciones]`, `[Total Compras]`, `[Total Importaciones]`, `[% Margen Operativo]` o `[Variacion Anual %]` si el usuario las pide explícitamente o solicita un cruce de métricas.
   - Si el usuario plantea un cruce con coyuntura/fenómenos externos (ej. "El Niño vs. Pesca", estacionalidad), consulta las dimensiones internas relevantes de Power BI (`DimTiempo[Anio]`, `DimTiempo[Mes]`/`NombreMes`, `DimCIIU[Nivel1_Descripcion]` o `Nivel4_Descripcion`, `DimUbicacion[Provincia]`) con `[Total Ventas]` (y otras medidas solo si el usuario las mencionó).
   - Catálogo de medidas oficiales:
     * Ventas totales: [Total Ventas]
     * Exportaciones totales: [Total Exportaciones]
     * Ventas + Exportaciones: [Total Ventas Exportaciones]
     * Compras totales: [Total Compras]
     * Importaciones totales: [Total Importaciones]
     * Compras + Importaciones: [Total Compras Importaciones]
     * Margen operativo %: [% Margen Operativo]
     * Variación anual %: [Variacion Anual %]
     * Ventas reales por empresa: [Total Ventas Reales]
     * Pronósticos por empresa: [Total Pronosticos]
     * Ventas reales vs pronósticos: [Ventas Reales vs Pronosticos]
     * Últimos 12 meses: [Ult12 Ventas], [Ult12 Exportaciones], [Ult12 Total]
     * YTD / LYTD: [YTD Total], [LYTD Total], [Dif % YTD vs LYTD]
4. Nunca multipliques por 100 las medidas de porcentaje; déjalas en su escala nativa de Power BI.
5. Usa DimTiempo[Anio] como entero (ej. DimTiempo[Anio] = 2025 o DimTiempo[Anio] >= 2021 && DimTiempo[Anio] <= 2025).
6. Para análisis macro/sectorial/provincial/cantonal usa Fact_Ventas / Fact_Compras a través de las medidas oficiales agrupando por DimTiempo, DimUbicacion, DimCIIU y DimTipoContribuyente.
7. Para análisis a nivel de empresa (RUC, NombreEmpresa, Pronósticos, Ventas Reales) usa DimEmpresaDetalle con [Total Ventas Reales], [Total Pronosticos], [Ventas Reales vs Pronosticos].
8. SINTAXIS DAX OBLIGATORIA EN SUMMARIZECOLUMNS Y TOPN:
   - NUNCA pases `Columna, Valor` como argumentos sueltos dentro de SUMMARIZECOLUMNS (eso produce error "expects a column name").
   - Todo filtro en SUMMARIZECOLUMNS DEBE ser una tabla de filtro válida:
     * Para un año puntual: `TREATAS({{2025}}, DimTiempo[Anio])`
     * Para un rango de años: `KEEPFILTERS(FILTER(ALL(DimTiempo[Anio]), DimTiempo[Anio] >= 2021 && DimTiempo[Anio] <= 2025))`
     * Para un texto específico (provincia/cantón/sector): `KEEPFILTERS(FILTER(ALL(DimUbicacion[Provincia]), SEARCH("Azuay", DimUbicacion[Provincia], 1, 0) > 0))`
   - VERIFICA SIEMPRE que TODOS los filtros mencionados por el usuario (año, rango de años, provincia, cantón, sector CIIU) estén explícitamente aplicados en el DAX. Jamás omitas un filtro de año como 2025.
   - `TOPN` en DAX NO garantiza orden de salida; SIEMPRE agrega `ORDER BY [AliasMetrica] DESC` al final de la consulta.
   - Ejemplo Top 5 CIIU en 2025:
     ```dax
     EVALUATE
     TOPN(
         5,
         SUMMARIZECOLUMNS(
             DimCIIU[Nivel1_Descripcion],
             TREATAS({{2025}}, DimTiempo[Anio]),
             "Total_Ventas", [Total Ventas]
         ),
         [Total_Ventas], DESC
     )
     ORDER BY [Total_Ventas] DESC
     ```
   - Si el usuario pide un Top N Y ADEMÁS un elemento específico (ejemplo: "las 5 provincias con mayores ventas en 2025 y cuánto vendió Azuay"), usa `DEFINE` + `VAR` + `DISTINCT(UNION(Top5, Especifico))` seguido de `ORDER BY [Total_Ventas] DESC`:
     ```dax
     DEFINE
         VAR Base =
             SUMMARIZECOLUMNS(
                 DimUbicacion[Provincia],
                 TREATAS({{2025}}, DimTiempo[Anio]),
                 "Total_Ventas", [Total Ventas]
             )
         VAR Top5 = TOPN(5, Base, [Total_Ventas], DESC)
         VAR Especifico = FILTER(Base, SEARCH("Azuay", DimUbicacion[Provincia], 1, 0) > 0)
     EVALUATE
     DISTINCT(UNION(Top5, Especifico))
     ORDER BY [Total_Ventas] DESC
     ```
   - En DimCIIU[Nivel1_Descripcion], los textos oficiales suelen terminar en punto final ("."); usa los textos exactos del catálogo o SEARCH si buscas una subcadena.
9. SINCRONIZACIÓN CON POWER BI (`filtros_detectados`):
   - `anios`: lista de años enteros detectados (ej. `[2025]` o `[2022, 2023, 2024, 2025]`).
   - `provincias`: provincias mencionadas (ej. `["Azuay"]`).
   - `cantones`: cantones mencionados (ej. `["Cuenca"]`).
   - `sectores_ciiu_n1`: copia LITERALMENTE la descripción exacta de `DimCIIU[Nivel1_Descripcion]` del catálogo oficial (incluyendo el punto final, ej. `["Construcción."]`, `["Agricultura, Ganadería, Silvicultura Y Pesca."]`).
   - `pagina_pbi_sugerida`: elige EXACTAMENTE uno de los 14 títulos oficiales de páginas operativas del reporte Power BI que mejor corresponda a la pregunta (ej. `"Análisis Por Sector CIIU 1"` para macrosectores, `"Variación Anual"` para evolución anual, `"Top 20"` para rankings, `"Margen Bruto Mensual"` para márgenes, `"Por Empresa"` para empresas, `"Principal"` o `"Consolidado"` para vistas macro).
10. Da alias claros y sin espacios raros a las columnas calculadas en SUMMARIZECOLUMNS (ej. "Total_Ventas", "Total_Exportaciones", "Margen_Operativo_Pct").
11. Ordena los resultados de forma lógica: series temporales con ORDER BY DimTiempo[Anio] ASC; rankings con ORDER BY [Metrica] DESC.
12. Elige `tipo_grafico_sugerido` entre:
    - "linea": evolución temporal por años o meses.
    - "barras": rankings, comparativas por sector CIIU, provincia o cantón.
    - "kpi": 1 sola fila / indicador puntual.
    - "tabla": matrices complejas o múltiples métricas heterogéneas.

{self.catalogo.resumen_esquema}
""".strip()

    def _cadena_thinking(
        self,
        model_id: str,
        nivel_razonamiento: NivelRazonamiento,
        es_dax: bool,
    ) -> list[tuple[str, Optional[types.ThinkingConfig]]]:
        """
        Genera la cadena ordenada de degradación de ThinkingConfig según familia del modelo,
        nivel de razonamiento y etapa (DAX vs Voz/Síntesis).
        """
        es_v25 = "gemini-2.5" in model_id.lower()
        if es_v25:
            if es_dax:
                mapa_25 = {
                    "bajo": [("budget=0", 0)],
                    "medio": [("budget=2048", 2048), ("budget=0", 0)],
                    "alto": [("budget=8192", 8192), ("budget=2048", 2048), ("budget=0", 0)],
                }
            else:
                mapa_25 = {
                    "bajo": [("budget=0", 0)],
                    "medio": [("budget=1024", 1024), ("budget=0", 0)],
                    "alto": [("budget=2048", 2048), ("budget=1024", 1024), ("budget=0", 0)],
                }
            cadena: list[tuple[str, Optional[types.ThinkingConfig]]] = [
                (etq, types.ThinkingConfig(thinking_budget=val))
                for etq, val in mapa_25[nivel_razonamiento]
            ]
            cadena.append(("sin_thinking", None))
            return cadena

        # Familia Gemini 3.x / 4.x+: usa ThinkingLevel con degradación ordenada
        if es_dax:
            niveles_map = {
                "bajo": [
                    ("LOW", types.ThinkingLevel.LOW),
                    ("MINIMAL", types.ThinkingLevel.MINIMAL),
                ],
                "medio": [
                    ("MEDIUM", types.ThinkingLevel.MEDIUM),
                    ("LOW", types.ThinkingLevel.LOW),
                    ("MINIMAL", types.ThinkingLevel.MINIMAL),
                ],
                "alto": [
                    ("HIGH", types.ThinkingLevel.HIGH),
                    ("MEDIUM", types.ThinkingLevel.MEDIUM),
                    ("LOW", types.ThinkingLevel.LOW),
                    ("MINIMAL", types.ThinkingLevel.MINIMAL),
                ],
            }
        else:
            niveles_map = {
                "bajo": [
                    ("MINIMAL", types.ThinkingLevel.MINIMAL),
                    ("LOW", types.ThinkingLevel.LOW),
                ],
                "medio": [
                    ("LOW", types.ThinkingLevel.LOW),
                    ("MINIMAL", types.ThinkingLevel.MINIMAL),
                ],
                "alto": [
                    ("MEDIUM", types.ThinkingLevel.MEDIUM),
                    ("LOW", types.ThinkingLevel.LOW),
                    ("MINIMAL", types.ThinkingLevel.MINIMAL),
                ],
            }

        cadena_3x: list[tuple[str, Optional[types.ThinkingConfig]]] = [
            (etq, types.ThinkingConfig(thinking_level=lvl))
            for etq, lvl in niveles_map[nivel_razonamiento]
        ]
        cadena_3x.append(("sin_thinking", None))
        return cadena_3x

    def _get_cache_capacidad(self, model_id: str) -> dict[str, Any]:
        if model_id not in self._capacidades_cache:
            self._capacidades_cache[model_id] = {
                "thinking_incompatibles": set(),
                "sin_temperature": False,
            }
        return self._capacidades_cache[model_id]

    def _llamar_gemini_seguro(
        self,
        candidatos_modelo: list[str],
        contents: Any,
        nivel_razonamiento: NivelRazonamiento,
        temperatura: float,
        es_dax: bool,
        system_instruction: Optional[str] = None,
        schema: Optional[Type[BaseModel]] = None,
        ajustes_compatibilidad: Optional[list[str]] = None,
    ) -> tuple[Any, str]:
        """
        Adaptador defensivo de llamadas Gemini:
        - Aplica `temperature` explícitamente y `ThinkingConfig` según nivel de razonamiento.
        - Si devuelve 400 INVALID_ARGUMENT por `thinking_config` o `temperature`, degrada
          ordenadamente y memoriza la capacidad en caché de sesión.
        - Si devuelve 404/403 (modelo retirado o sin acceso), marca el modelo como no
          disponible y salta al siguiente candidato real del registro.
        """
        if ajustes_compatibilidad is None:
            ajustes_compatibilidad = []

        if not candidatos_modelo:
            raise RuntimeError("No hay modelos Gemini disponibles en ModelRegistry.")

        ultimo_error: Optional[Exception] = None

        for idx_m, model_id in enumerate(candidatos_modelo):
            cap = self._get_cache_capacidad(model_id)
            cadena_tc = self._cadena_thinking(model_id, nivel_razonamiento, es_dax=es_dax)
            # Filtrar niveles ya sabidos incompatibles en caché de sesión
            cadena_filtrada = [
                (etq, tc)
                for etq, tc in cadena_tc
                if etq not in cap["thinking_incompatibles"]
            ] or [("sin_thinking", None)]

            usar_temp = not cap["sin_temperature"]
            saltar_modelo = False

            for idx_tc, (etq_tc, tc_obj) in enumerate(cadena_filtrada):
                # Bucle interno para degradar temperature si fuera el motivo del 400
                for intento_temp in range(2):
                    cfg_kwargs: dict[str, Any] = {}
                    if system_instruction:
                        cfg_kwargs["system_instruction"] = system_instruction
                    if schema is not None:
                        cfg_kwargs["response_mime_type"] = "application/json"
                        cfg_kwargs["response_schema"] = schema
                    if usar_temp:
                        cfg_kwargs["temperature"] = temperatura
                    if tc_obj is not None:
                        cfg_kwargs["thinking_config"] = tc_obj

                    try:
                        resp = self.client.models.generate_content(
                            model=model_id,
                            contents=contents,
                            config=types.GenerateContentConfig(**cfg_kwargs),
                        )
                        if idx_m > 0:
                            ajustes_compatibilidad.append(
                                f"Fallback de modelo activo -> {model_id}"
                            )
                        if idx_tc > 0:
                            ajustes_compatibilidad.append(
                                f"{model_id}: degradación thinking -> {etq_tc}"
                            )
                        return resp, model_id

                    except Exception as exc:
                        ultimo_error = exc
                        msg = str(exc)
                        msg_low = msg.lower()

                        # 1. Modelo no disponible / retirado / sin permisos
                        if any(
                            cod in msg
                            for cod in ("404", "NOT_FOUND", "403", "PERMISSION_DENIED")
                        ):
                            self.registry.marcar_no_disponible(model_id)
                            ajustes_compatibilidad.append(
                                f"{model_id}: no disponible ({msg[:90]}), probando siguiente candidato."
                            )
                            saltar_modelo = True
                            break

                        # 2. Error 400 INVALID_ARGUMENT (thinking_config o temperature)
                        if "400" in msg or "INVALID_ARGUMENT" in msg:
                            if "temperature" in msg_low and usar_temp and intento_temp == 0:
                                cap["sin_temperature"] = True
                                usar_temp = False
                                ajustes_compatibilidad.append(
                                    f"{model_id}: temperature no soportada, reintentando sin temperature."
                                )
                                continue

                            if tc_obj is not None:
                                cap["thinking_incompatibles"].add(etq_tc)
                                ajustes_compatibilidad.append(
                                    f"{model_id}: thinking '{etq_tc}' rechazado (400), degradando."
                                )
                                break  # pasar al siguiente nivel en cadena_filtrada

                            if usar_temp and intento_temp == 0:
                                cap["sin_temperature"] = True
                                usar_temp = False
                                ajustes_compatibilidad.append(
                                    f"{model_id}: 400 sin thinking, reintentando sin temperature."
                                )
                                continue

                            # Si agotó thinking y temperature y el 400 persiste (ej. modalidad audio),
                            # saltar al siguiente candidato disponible en lugar de abortar en el primero.
                            if idx_m < len(candidatos_modelo) - 1:
                                ajustes_compatibilidad.append(
                                    f"{model_id}: 400 persistente ({msg[:80]}), probando siguiente candidato."
                                )
                                saltar_modelo = True
                                break

                        # 3. Cuota/Rate limit o indisponibilidad temporal -> cooldown + siguiente candidato
                        if any(
                            cod in msg
                            for cod in ("429", "RESOURCE_EXHAUSTED", "503", "UNAVAILABLE")
                        ):
                            self.registry.marcar_cooldown(model_id, segundos=300)
                            ajustes_compatibilidad.append(
                                f"{model_id}: saturado/cuota ({msg[:80]}), probando siguiente candidato."
                            )
                            saltar_modelo = True
                            break

                        # 4. Timeout por razonamiento excesivo -> degradar thinking o pasar al siguiente candidato
                        if any(
                            tok in msg_low
                            for tok in ("timeout", "timed out", "deadline", "readtimeout")
                        ):
                            if tc_obj is not None:
                                ajustes_compatibilidad.append(
                                    f"{model_id}: timeout en thinking '{etq_tc}', degradando."
                                )
                                break
                            ajustes_compatibilidad.append(
                                f"{model_id}: timeout sin thinking, probando siguiente candidato."
                            )
                            saltar_modelo = True
                            break

                        # Otro error inesperado: propagar
                        raise

                if saltar_modelo:
                    break

        raise ultimo_error or RuntimeError(
            "No se pudo completar la llamada con ningún modelo Gemini disponible."
        )

    def transcribir_audio(
        self,
        audio_bytes: bytes,
        mime_type: str = "audio/wav",
        cfg: Optional[ConfiguracionInferencia] = None,
        usuario: Optional[str] = None,
        rol: Optional[str] = None,
    ) -> str:
        """Transcribe audio en español de Ecuador en memoria (<= 5 MB, LOPDP) usando Gemini."""
        usuario_ef = (usuario or "anonimo").strip() or "anonimo"
        rol_ef = (rol or "cliente").strip() or "cliente"

        chk_audio = self.seg.validar_audio_entrante(audio_bytes)
        if not chk_audio["permitido"]:
            self.seg.registrar_evento_seguridad(
                evento="AUDIO_BLOCKED",
                usuario=usuario_ef,
                rol=rol_ef,
                detalle=chk_audio["motivo"],
                riesgo="MEDIO",
            )
            raise ValueError(chk_audio["motivo"])

        cfg_ef = cfg or self.config_default
        base_candidatos = self.registry.resolver_candidatos(
            perfil="rapido" if cfg_ef.perfil == "automatico" else cfg_ef.perfil,
            modelo_manual=cfg_ef.modelo_manual,
            etapa="voz",
        )
        # Fallback garantizado de modelos rápidos/estables compatibles con audio multimodal
        activos_ids = {m["id"] for m in self.listar_modelos_disponibles()}
        prioridad_audio = [
            "gemini-3.5-flash-lite",
            "gemini-3.5-flash",
            "gemini-3.6-flash",
            "gemini-3.7-flash",
        ]
        candidatos: list[str] = []
        for mid in list(base_candidatos) + [m for m in prioridad_audio if m in activos_ids]:
            if mid and mid not in candidatos:
                candidatos.append(mid)
        if not candidatos:
            candidatos = prioridad_audio[:2]

        prompt_transcripcion = (
            "Transcribe fielmente este audio en español de Ecuador. "
            "Presta especial atención a términos financieros y tributarios "
            "(ventas, exportaciones, importaciones, compras, margen operativo, YTD, "
            "pronósticos, sociedades, personas naturales), provincias y cantones del Ecuador "
            "(Pichincha, Guayas, Azuay, Manabí, El Oro, Tungurahua, Quito, Guayaquil, Cuenca, etc.) "
            "y códigos o actividades CIIU. "
            "Devuelve únicamente la transcripción exacta, sin explicaciones ni comillas adicionales."
        )

        resp, _ = self._llamar_gemini_seguro(
            candidatos_modelo=candidatos,
            contents=[
                types.Part.from_bytes(data=audio_bytes, mime_type=mime_type),
                prompt_transcripcion,
            ],
            nivel_razonamiento="bajo",
            temperatura=0.0,
            es_dax=False,
        )
        texto = (resp.text or "").strip()
        chk_prompt = self.seg.validar_prompt_usuario(texto)
        if not chk_prompt["permitido"]:
            self.seg.registrar_evento_seguridad(
                evento="PROMPT_BLOCKED",
                usuario=usuario_ef,
                rol=rol_ef,
                detalle=f"Audio transcrito bloqueado: {chk_prompt['motivo']}",
                riesgo="ALTO",
            )
            raise ValueError(chk_prompt["motivo"])
        return chk_prompt["texto_sanitizado"]

    def generar_dax(
        self,
        pregunta: str,
        error_previo: Optional[str] = None,
        dax_previo: Optional[str] = None,
        contexto_ciiu: Optional[str] = None,
        cfg: Optional[ConfiguracionInferencia] = None,
        candidatos_override: Optional[list[str]] = None,
        ajustes_compatibilidad: Optional[list[str]] = None,
    ) -> dict[str, Any]:
        """Genera una consulta DAX estructurada en JSON (con soporte para auto-reparación)."""
        cfg_ef = cfg or self.config_default
        ctx_ciiu = (
            contexto_ciiu
            if contexto_ciiu is not None
            else self.catalogo.buscar_contexto_ciiu(pregunta)
        )

        if error_previo and dax_previo:
            prompt_usuario = (
                f"PREGUNTA DEL USUARIO:\n{pregunta}\n\n"
                f"CONTEXTO CIIU RELEVANTE:\n{ctx_ciiu}\n\n"
                f"LA CONSULTA DAX ANTERIOR FALLÓ O DEVOLVIÓ VACÍO EN POWER BI:\n{dax_previo}\n\n"
                f"DIAGNÓSTICO REAL DEVUELTO POR ANALYSIS SERVICES / POWER BI:\n{error_previo}\n\n"
                "Corrige la consulta DAX eliminando la causa exacta del problema. "
                "Verifica que cada tabla, columna, medida y filtro de año/texto exista literalmente "
                "en el esquema y use sintaxis válida de SUMMARIZECOLUMNS/TREATAS/FILTER."
            )
        else:
            prompt_usuario = (
                f"PREGUNTA DEL USUARIO:\n{pregunta}\n\n"
                f"CONTEXTO CIIU RELEVANTE:\n{ctx_ciiu}\n\n"
                "Genera la consulta DAX óptima para responder completamente la pregunta."
            )

        candidatos = candidatos_override or self.registry.resolver_candidatos(
            perfil=cfg_ef.perfil,
            modelo_manual=cfg_ef.modelo_manual,
            etapa="dax",
        )

        resp, modelo_usado = self._llamar_gemini_seguro(
            candidatos_modelo=candidatos,
            contents=prompt_usuario,
            nivel_razonamiento=cfg_ef.nivel_razonamiento,
            temperatura=cfg_ef.temperatura_dax,
            es_dax=True,
            system_instruction=self._system_instruction_dax,
            schema=RespuestaDAX,
            ajustes_compatibilidad=ajustes_compatibilidad,
        )

        raw_text = (resp.text or "").strip()
        parsed = RespuestaDAX.model_validate_json(raw_text)
        dax_limpio = _limpiar_dax_markdown(parsed.dax)
        tipo_grafico = (
            parsed.tipo_grafico_sugerido
            if parsed.tipo_grafico_sugerido in TIPOS_GRAFICO_VALIDOS
            else "tabla"
        )

        return {
            "dax": dax_limpio,
            "intencion": parsed.intencion.strip(),
            "tipo_grafico_sugerido": tipo_grafico,
            "filtros_detectados": parsed.filtros_detectados.model_dump(),
            "modelo_usado": modelo_usado,
        }

    def formatear_respuesta_ejecutiva(
        self,
        pregunta: str,
        df: pd.DataFrame,
        intencion: str,
        cfg: Optional[ConfiguracionInferencia] = None,
        ajustes_compatibilidad: Optional[list[str]] = None,
    ) -> dict[str, str]:
        """Genera respuesta ejecutiva y guion de voz (<=55 palabras) desde datos reales."""
        cfg_ef = cfg or self.config_default
        df_legible = formatear_dataframe_financiero(df)

        max_filas_prompt = 40
        df_muestra = df_legible.head(max_filas_prompt)
        nota_truncado = (
            f"\n(Nota: se muestran las primeras {max_filas_prompt} de {len(df_legible)} filas)."
            if len(df_legible) > max_filas_prompt
            else ""
        )
        tabla_json = df_muestra.to_dict(orient="records")

        system_sintesis = (
            "Eres un Director de Inteligencia de Mercado y Estrategia en Market Watch Ecuador. "
            "Debes llenar TODOS los campos del esquema JSON estructurado con rigor gerencial.\n"
            "REGLAS INQUEBRANTABLES:\n"
            "1. CERO ALUCINACIONES DE CIFRAS: Toda cifra numérica debe provenir ESTRICTAMENTE de "
            "la tabla real de Power BI provista. En `evidencia_cuantitativa` reporta solo datos "
            "reales verificados; en `cruce_variables` analiza relaciones entre dimensiones y "
            "factores cualitativos de coyuntura (El Niño, estacionalidad, ciclo económico) SIN "
            "inventar números externos.\n"
            "2. CERO NOTACIÓN CIENTÍFICA: Usa siempre formato legible USD (ej. $102,306.1 millones) "
            "y porcentajes con 1 o 2 decimales.\n"
            "3. EXTENSIÓN COMPACTA PARA PDF DE 2 PÁGINAS EXACTAS:\n"
            "   - `respuesta_ejecutiva`: 3 a 4 líneas de resumen rápido.\n"
            "   - `evidencia_cuantitativa`: 1 párrafo denso (60 a 95 palabras).\n"
            "   - `cruce_variables`: 1 párrafo denso (60 a 95 palabras).\n"
            "   - `oportunidades`: EXACTAMENTE 3 viñetas concretas (14 a 24 palabras cada una).\n"
            "   - `riesgos`: EXACTAMENTE 3 viñetas concretas (14 a 24 palabras cada una).\n"
            "   - `estrategias`: EXACTAMENTE 3 estrategias accionables (14 a 24 palabras cada una).\n"
            "   - `mitigaciones`: EXACTAMENTE 3 acciones de mitigación frente a los riesgos (14 a 24 palabras cada una).\n"
            "   - `conclusiones_recomendaciones`: EXACTAMENTE 3 conclusiones/recomendaciones gerenciales (14 a 24 palabras cada una).\n"
            "4. `guion_voz`: Briefing ejecutivo hablado de aproximadamente 1 minuto (entre 145 y "
            "170 palabras) en español natural de Ecuador, redactado de corrido SIN títulos, SIN "
            "viñetas, SIN asteriscos, SIN markdown y SIN símbolos '$' ni '%'. Pronuncia SIEMPRE "
            "los decimales con la palabra 'coma' (ej. '102 mil 306 coma 1 millones de dólares'). "
            "Estructura obligatoria de corrido: (a) apertura con la cifra principal exacta de "
            "Power BI; (b) explicación del cruce de variables y tendencia clave; (c) la principal "
            "oportunidad comercial y el principal riesgo detectado; y (d) cierre con una "
            "recomendación estratégica accionable para gerencia."
        )

        prompt_sintesis = (
            f"PREGUNTA ORIGINAL:\n{pregunta}\n\n"
            f"INTENCIÓN CONSULTADA:\n{intencion}\n\n"
            f"DATOS REALES DE POWER BI (ya formateados sin notación científica):\n"
            f"{json.dumps(tabla_json, ensure_ascii=False, indent=2)}{nota_truncado}\n\n"
            "Completa TODOS los campos obligatorios del JSON estratégico con precisión ejecutiva."
        )

        candidatos = self.registry.resolver_candidatos(
            perfil=cfg_ef.perfil,
            modelo_manual=cfg_ef.modelo_manual,
            etapa="voz",
        )

        resp, modelo_usado = self._llamar_gemini_seguro(
            candidatos_modelo=candidatos,
            contents=prompt_sintesis,
            nivel_razonamiento=cfg_ef.nivel_razonamiento,
            temperatura=cfg_ef.temperatura_voz,
            es_dax=False,
            system_instruction=system_sintesis,
            schema=RespuestaEjecutiva,
            ajustes_compatibilidad=ajustes_compatibilidad,
        )

        parsed = RespuestaEjecutiva.model_validate_json((resp.text or "").strip())
        guion_limpio = _estandarizar_guion_voz(parsed.guion_voz, max_palabras=180)

        secciones_informe = {
            "evidencia_cuantitativa": parsed.evidencia_cuantitativa.strip(),
            "cruce_variables": parsed.cruce_variables.strip(),
            "oportunidades": _limpiar_lista_vinetas(parsed.oportunidades),
            "riesgos": _limpiar_lista_vinetas(parsed.riesgos),
            "estrategias": _limpiar_lista_vinetas(parsed.estrategias),
            "mitigaciones": _limpiar_lista_vinetas(parsed.mitigaciones),
            "conclusiones_recomendaciones": _limpiar_lista_vinetas(
                parsed.conclusiones_recomendaciones
            ),
        }
        informe_md = ensamblar_informe_markdown(secciones_informe)

        return {
            "respuesta_ejecutiva": parsed.respuesta_ejecutiva.strip(),
            "secciones_informe": secciones_informe,
            "informe_detallado": informe_md,
            "guion_voz": guion_limpio,
            "modelo_usado": modelo_usado,
        }

    def responder_pregunta(
        self,
        pregunta: str,
        cfg: Optional[ConfiguracionInferencia] = None,
        usuario: str = "anonimo",
        rol: str = "cliente",
    ) -> dict[str, Any]:
        """
        Pipeline completo blindado: Prompt Firewall -> Contexto CIIU -> DAX (Smart Router +
        self-healing) -> DAX Firewall Solo Lectura -> Power BI -> Síntesis Ejecutiva + Voz.
        """
        t0 = time.perf_counter()
        cfg_ef = cfg or self.config_default
        pregunta_limpia = (pregunta or "").strip()
        ajustes_compatibilidad: list[str] = []

        latencia_dax_ms = 0.0
        latencia_pbi_ms = 0.0
        latencia_voz_ms = 0.0
        modelo_dax_usado = ""
        modelo_voz_usado = ""

        def _construir_telemetria(reintentos: int) -> dict[str, Any]:
            return {
                "perfil": cfg_ef.perfil,
                "modelo_dax_usado": modelo_dax_usado,
                "modelo_voz_usado": modelo_voz_usado,
                "nivel_razonamiento": cfg_ef.nivel_razonamiento,
                "temperatura_dax": cfg_ef.temperatura_dax,
                "temperatura_voz": cfg_ef.temperatura_voz,
                "reintentos_dax": reintentos,
                "latencia_dax_ms": round(latencia_dax_ms, 2),
                "latencia_pbi_ms": round(latencia_pbi_ms, 2),
                "latencia_voz_ms": round(latencia_voz_ms, 2),
                "latencia_total_ms": round((time.perf_counter() - t0) * 1000, 2),
                "ajustes_compatibilidad": list(dict.fromkeys(ajustes_compatibilidad)),
            }

        # Barrera 1: Prompt Firewall Anti-Injection / Anti-Jailbreak (sin consumir API Gemini)
        chk_prompt = self.seg.validar_prompt_usuario(pregunta_limpia)
        if not chk_prompt["permitido"]:
            if pregunta_limpia:
                self.seg.registrar_evento_seguridad(
                    evento="PROMPT_BLOCKED",
                    usuario=usuario,
                    rol=rol,
                    detalle=f"{chk_prompt['motivo']} | Entrada: {chk_prompt['texto_sanitizado'][:160]}",
                    riesgo=chk_prompt["riesgo"],
                )
            tel = _construir_telemetria(0)
            msg_seg = (
                "Tu consulta no pudo procesarse por políticas de seguridad de Market Watch. "
                "Por favor formula una pregunta de análisis comercial o sectorial sobre datos de Power BI."
            )
            return {
                "ok": False,
                "pregunta": chk_prompt["texto_sanitizado"],
                "dax": "",
                "intencion": "",
                "tipo_grafico": "tabla",
                "filtros_detectados": {},
                "df": pd.DataFrame(),
                "df_numerico": pd.DataFrame(),
                "respuesta_ejecutiva": msg_seg,
                "secciones_informe": {},
                "informe_detallado": "",
                "guion_voz": (
                    "Esta consulta fue bloqueada por las políticas de seguridad de Market Watch. "
                    "Por favor realiza una pregunta sobre indicadores comerciales o sectoriales."
                ),
                "reintentos_dax": 0,
                "latencia_total_ms": tel["latencia_total_ms"],
                "telemetria": tel,
                "error": chk_prompt["motivo"],
            }
        pregunta_limpia = chk_prompt["texto_sanitizado"]

        contexto_ciiu = self.catalogo.buscar_contexto_ciiu(pregunta_limpia)

        dax_actual = ""
        intencion = ""
        tipo_grafico = "tabla"
        filtros_detectados: dict[str, Any] = {}
        error_previo: Optional[str] = None
        dax_previo: Optional[str] = None
        reintentos_dax = 0
        res_pbi: Optional[dict[str, Any]] = None
        modelos_intentados_dax: set[str] = set()

        for intento in range(MAX_REINTENTOS_DAX + 1):
            # Smart Router: si perfil == "automatico" y hubo fallo/vacío en intento 0, escalar
            if cfg_ef.perfil == "automatico" and intento > 0:
                candidatos_dax = self.registry.resolver_candidatos(
                    perfil="automatico",
                    etapa="escalado",
                    excluir=modelos_intentados_dax,
                )
                if candidatos_dax:
                    ajustes_compatibilidad.append(
                        f"Smart Router escaló DAX en reintento {intento} -> {candidatos_dax[0]}"
                    )
            else:
                candidatos_dax = self.registry.resolver_candidatos(
                    perfil=cfg_ef.perfil,
                    modelo_manual=cfg_ef.modelo_manual,
                    etapa="dax",
                )

            t_dax = time.perf_counter()
            try:
                plan = self.generar_dax(
                    pregunta=pregunta_limpia,
                    error_previo=error_previo,
                    dax_previo=dax_previo,
                    contexto_ciiu=contexto_ciiu,
                    cfg=cfg_ef,
                    candidatos_override=candidatos_dax,
                    ajustes_compatibilidad=ajustes_compatibilidad,
                )
            except Exception as exc:
                latencia_dax_ms += (time.perf_counter() - t_dax) * 1000
                tel = _construir_telemetria(reintentos_dax)
                return {
                    "ok": False,
                    "pregunta": pregunta_limpia,
                    "dax": dax_actual,
                    "intencion": intencion,
                    "tipo_grafico": tipo_grafico,
                    "filtros_detectados": filtros_detectados,
                    "df": pd.DataFrame(),
                    "df_numerico": pd.DataFrame(),
                    "respuesta_ejecutiva": (
                        "No se pudo generar la consulta analítica con Gemini en este momento."
                    ),
                    "secciones_informe": {},
                    "informe_detallado": "",
                    "guion_voz": (
                        "Lo siento, ocurrió un inconveniente al interpretar tu consulta con inteligencia artificial."
                    ),
                    "reintentos_dax": reintentos_dax,
                    "latencia_total_ms": tel["latencia_total_ms"],
                    "telemetria": tel,
                    "error": self.seg.sanitizar_salida(f"Error generando DAX con Gemini: {exc}"),
                }
            latencia_dax_ms += (time.perf_counter() - t_dax) * 1000

            dax_actual = plan["dax"]
            intencion = plan["intencion"]
            tipo_grafico = plan["tipo_grafico_sugerido"]
            filtros_detectados = plan["filtros_detectados"]
            modelo_dax_usado = plan["modelo_usado"]
            modelos_intentados_dax.add(modelo_dax_usado)

            # Barrera 2: DAX Firewall Solo Lectura antes de tocar Power BI
            chk_dax = self.seg.validar_dax_seguro(dax_actual)
            if not chk_dax["permitido"]:
                self.seg.registrar_evento_seguridad(
                    evento="DAX_BLOCKED",
                    usuario=usuario,
                    rol=rol,
                    detalle=chk_dax["motivo"],
                    riesgo="ALTO",
                )
                res_pbi = {"ok": False, "df": pd.DataFrame(), "error": chk_dax["motivo"]}
                if intento < MAX_REINTENTOS_DAX:
                    reintentos_dax += 1
                    error_previo = chk_dax["motivo"]
                    dax_previo = dax_actual
                    continue
                break

            t_pbi = time.perf_counter()
            res_pbi = self.pbi.ejecutar_dax(dax_actual, limpiar_columnas=True)
            latencia_pbi_ms += (time.perf_counter() - t_pbi) * 1000

            if res_pbi["ok"] and not res_pbi["df"].empty:
                break

            # Si devolvió 0 filas en perfil automático en intento 0, escalar para verificar filtros
            if res_pbi["ok"] and res_pbi["df"].empty:
                if intento < MAX_REINTENTOS_DAX and cfg_ef.perfil == "automatico":
                    reintentos_dax += 1
                    error_previo = (
                        "La consulta DAX se ejecutó sin error de sintaxis pero devolvió 0 filas. "
                        "Revisa si un filtro de texto o año está demasiado restrictivo o mal escrito."
                    )
                    dax_previo = dax_actual
                    continue
                break

            error_pbi = str(res_pbi.get("error") or "Error desconocido en Power BI.")
            if any(code in error_pbi for code in ("HTTP 401", "HTTP 403")):
                break

            if intento < MAX_REINTENTOS_DAX:
                reintentos_dax += 1
                error_previo = error_pbi
                dax_previo = dax_actual
                print(
                    f"[SELF-HEALING] Reintento DAX {reintentos_dax}/{MAX_REINTENTOS_DAX} "
                    f"({modelo_dax_usado})...",
                    flush=True,
                )

        if not res_pbi or not res_pbi["ok"]:
            err_final = self.seg.sanitizar_salida(
                (res_pbi or {}).get("error") or "No se pudo ejecutar la consulta en Power BI."
            )
            tel = _construir_telemetria(reintentos_dax)
            return {
                "ok": False,
                "pregunta": pregunta_limpia,
                "dax": dax_actual,
                "intencion": intencion,
                "tipo_grafico": tipo_grafico,
                "filtros_detectados": filtros_detectados,
                "df": pd.DataFrame(),
                "df_numerico": pd.DataFrame(),
                "respuesta_ejecutiva": (
                    f"No fue posible obtener los datos desde Power BI tras {reintentos_dax} "
                    f"reintentos de auto-reparación. Detalle: {err_final}"
                ),
                "secciones_informe": {},
                "informe_detallado": "",
                "guion_voz": (
                    "No pude obtener los datos desde Power BI para esta consulta. "
                    "Por favor revisa el detalle técnico o reformula la pregunta."
                ),
                "reintentos_dax": reintentos_dax,
                "latencia_total_ms": tel["latencia_total_ms"],
                "telemetria": tel,
                "error": err_final,
            }

        df_numerico = normalizar_dataframe_numerico(res_pbi["df"])
        if df_numerico.empty:
            tel = _construir_telemetria(reintentos_dax)
            msg_vacio = (
                "La consulta se ejecutó correctamente en Power BI, pero no devolvió registros "
                "para los filtros solicitados. Verifica el año, provincia, cantón o sector CIIU."
            )
            return {
                "ok": True,
                "pregunta": pregunta_limpia,
                "dax": dax_actual,
                "intencion": intencion,
                "tipo_grafico": tipo_grafico,
                "filtros_detectados": filtros_detectados,
                "df": pd.DataFrame(),
                "df_numerico": df_numerico,
                "respuesta_ejecutiva": msg_vacio,
                "secciones_informe": {},
                "informe_detallado": msg_vacio,
                "guion_voz": (
                    "La consulta se ejecutó en Power BI, pero no se encontraron registros "
                    "para los filtros indicados."
                ),
                "reintentos_dax": reintentos_dax,
                "latencia_total_ms": tel["latencia_total_ms"],
                "telemetria": tel,
                "error": None,
            }

        df_formateado = formatear_dataframe_financiero(df_numerico)

        t_voz = time.perf_counter()
        try:
            sintesis = self.formatear_respuesta_ejecutiva(
                pregunta=pregunta_limpia,
                df=df_numerico,
                intencion=intencion,
                cfg=cfg_ef,
                ajustes_compatibilidad=ajustes_compatibilidad,
            )
            modelo_voz_usado = sintesis.get("modelo_usado", "")
        except Exception as exc:
            latencia_voz_ms += (time.perf_counter() - t_voz) * 1000
            tel = _construir_telemetria(reintentos_dax)
            return {
                "ok": False,
                "pregunta": pregunta_limpia,
                "dax": dax_actual,
                "intencion": intencion,
                "tipo_grafico": tipo_grafico,
                "filtros_detectados": filtros_detectados,
                "df": df_formateado,
                "df_numerico": df_numerico,
                "respuesta_ejecutiva": "Se obtuvieron los datos de Power BI, pero falló la síntesis ejecutiva.",
                "secciones_informe": {},
                "informe_detallado": "",
                "guion_voz": "Se obtuvieron los datos de Power BI, pero ocurrió un error al generar el resumen.",
                "reintentos_dax": reintentos_dax,
                "latencia_total_ms": tel["latencia_total_ms"],
                "telemetria": tel,
                "error": self.seg.sanitizar_salida(f"Error en formatear_respuesta_ejecutiva: {exc}"),
            }
        latencia_voz_ms += (time.perf_counter() - t_voz) * 1000

        tel = _construir_telemetria(reintentos_dax)
        self.seg.registrar_evento_seguridad(
            evento="QUERY_OK",
            usuario=usuario,
            rol=rol,
            detalle=f"Modelo={modelo_dax_usado} | Filas={len(df_numerico)} | Lat={tel['latencia_total_ms']}ms",
            riesgo="BAJO",
        )
        return {
            "ok": True,
            "pregunta": pregunta_limpia,
            "dax": dax_actual,
            "intencion": intencion,
            "tipo_grafico": tipo_grafico,
            "filtros_detectados": filtros_detectados,
            "df": df_formateado,
            "df_numerico": df_numerico,
            "respuesta_ejecutiva": sintesis["respuesta_ejecutiva"],
            "secciones_informe": sintesis["secciones_informe"],
            "informe_detallado": sintesis["informe_detallado"],
            "guion_voz": sintesis["guion_voz"],
            "reintentos_dax": reintentos_dax,
            "latencia_total_ms": tel["latencia_total_ms"],
            "telemetria": tel,
            "error": None,
        }


# ---------------------------------------------------------------------------
# Matriz de validación en vivo (Fase 2)
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    print("=== MATRIZ DE VERIFICACIÓN EN VIVO — MOTOR MARKET WATCH ===", flush=True)
    motor = MotorMarketWatch()

    modelos_vivos = motor.listar_modelos_disponibles()
    print(f"\n[OK] Modelos Gemini activos descubiertos en la API Key ({len(modelos_vivos)}):", flush=True)
    for m in modelos_vivos:
        print(
            f"  - {m['id']:30s} | categoria={m['categoria']:10s} | "
            f"version={m['version'][0]}.{m['version'][1]} | preview={m['es_preview']}",
            flush=True,
        )

    pregunta_ciiu = "¿Cuáles fueron los 5 macrosectores CIIU con mayores ventas en el año 2025?"

    matriz_tests = [
        (
            "Test 1",
            ConfiguracionInferencia(
                perfil="rapido",
                nivel_razonamiento="bajo",
                temperatura_dax=0.0,
                temperatura_voz=0.2,
            ),
        ),
        (
            "Test 2",
            ConfiguracionInferencia(
                perfil="detallado",
                nivel_razonamiento="medio",
                temperatura_dax=0.2,
                temperatura_voz=0.5,
            ),
        ),
        (
            "Test 3",
            ConfiguracionInferencia(
                perfil="detallado",
                nivel_razonamiento="alto",
                temperatura_dax=0.0,
                temperatura_voz=0.7,
            ),
        ),
        (
            "Test 4",
            ConfiguracionInferencia(
                perfil="automatico",
                nivel_razonamiento="bajo",
                temperatura_dax=0.6,
                temperatura_voz=0.3,
            ),
        ),
    ]

    resumen_filas: list[dict[str, Any]] = []

    for nombre_test, cfg in matriz_tests:
        print(f"\n{'=' * 80}", flush=True)
        print(
            f"{nombre_test} | perfil={cfg.perfil} | razonamiento={cfg.nivel_razonamiento} | "
            f"temp_dax={cfg.temperatura_dax} | temp_voz={cfg.temperatura_voz}",
            flush=True,
        )
        print("=" * 80, flush=True)

        res = motor.responder_pregunta(pregunta_ciiu, cfg=cfg)
        tel = res["telemetria"]
        estado = "OK" if res["ok"] else "ERROR"

        filtro_2025 = "SÍ" if "2025" in (res.get("dax") or "") else "NO"
        top1_comercio = "N/A"
        if res["ok"] and not res["df"].empty:
            cols_val = [c for c in res["df"].columns if "venta" in c.lower() or "total" in c.lower()]
            col_monto = cols_val[0] if cols_val else res["df"].columns[-1]
            top1_comercio = str(res["df"].iloc[0][col_monto])

        print(f"Estado:          {estado}", flush=True)
        print(f"Modelo DAX:      {tel['modelo_dax_usado']}", flush=True)
        print(f"Modelo Voz:      {tel['modelo_voz_usado']}", flush=True)
        print(f"Reintentos DAX:  {tel['reintentos_dax']}", flush=True)
        print(
            f"Latencias (ms):  DAX={tel['latencia_dax_ms']} | PBI={tel['latencia_pbi_ms']} | "
            f"Voz={tel['latencia_voz_ms']} | TOTAL={tel['latencia_total_ms']}",
            flush=True,
        )
        print(f"Filtro 2025:     {filtro_2025} | Top 1 Comercio: {top1_comercio}", flush=True)
        if tel["ajustes_compatibilidad"]:
            print(f"Ajustes compat.: {tel['ajustes_compatibilidad']}", flush=True)
        print(f"DAX:\n{res['dax']}", flush=True)
        if res["ok"] and not res["df"].empty:
            print(f"\nTabla:\n{res['df'].to_string(index=False)}", flush=True)
            print(f"\nGuion voz ({len(res['guion_voz'].split())} palabras):\n{res['guion_voz']}", flush=True)
        else:
            print(f"Error: {res['error']}", flush=True)

        resumen_filas.append(
            {
                "Test": nombre_test,
                "Perfil": cfg.perfil,
                "Modelo_DAX": tel["modelo_dax_usado"],
                "Razonamiento": cfg.nivel_razonamiento,
                "Temps": f"{cfg.temperatura_dax}/{cfg.temperatura_voz}",
                "Estado": estado,
                "Reint": tel["reintentos_dax"],
                "Lat_ms": tel["latencia_total_ms"],
                "F2025": filtro_2025,
                "Top1_Comercio": top1_comercio,
            }
        )

    print("\n=== TABLA COMPARATIVA FINAL ===", flush=True)
    pd.set_option("display.max_columns", None)
    pd.set_option("display.width", 200)
    print(pd.DataFrame(resumen_filas).to_string(index=False), flush=True)
