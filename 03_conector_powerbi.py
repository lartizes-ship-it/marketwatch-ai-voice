"""
Conector de producción para Power BI REST API v1.0 (Market Watch).

Provee autenticación delegada con Microsoft Entra ID (MSAL PublicClientApplication
con caché persistente), autodescubrimiento y persistencia de PBI_DATASET_ID,
ejecución resiliente de consultas DAX vía executeQueries y diagnósticos detallados.
"""

from __future__ import annotations

import base64
import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Any, Optional

import msal
import pandas as pd
import requests
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
ENV_FILE = BASE_DIR / ".env"
CACHE_FILE = BASE_DIR / ".pbi_token_cache.bin"
LAYOUT_PBIR_PATH = BASE_DIR / "02_schema_extraido" / "Layout_PBIR.json"
_PAGINAS_EXCLUIDAS = {"Prueba", "Duplicado de Posición Competitiva"}

# Cliente público estándar de Microsoft para Power BI REST API (sin App Registration propia)
CLIENT_ID = "1950a258-227b-4e31-a9cf-717495945fc2"
AUTHORITY = "https://login.microsoftonline.com/organizations"
SCOPES = ["https://analysis.windows.net/powerbi/api/.default"]
PBI_API_BASE = "https://api.powerbi.com/v1.0/myorg"

_DATASET_ID_PLACEHOLDERS = {"", "PENDIENTE_SE_LLENA_EN_PASO_3"}
_COL_BRACKET_RE = re.compile(r"^(?:[^\[\]]+)?\[(.+)\]$")
_DAX_LEADING_COMMENTS_RE = re.compile(
    r"^(?:\s*(?:--[^\n]*|//[^\n]*|/\*[\s\S]*?\*/)\s*)*",
    re.MULTILINE,
)


def _strip_dax_leading_comments(dax_query: str) -> str:
    """Elimina espacios y comentarios iniciales de una consulta DAX."""
    texto = dax_query.lstrip("\ufeff")
    match = _DAX_LEADING_COMMENTS_RE.match(texto)
    if match:
        texto = texto[match.end():]
    return texto.lstrip()


def _validar_consulta_dax(dax_query: str) -> tuple[bool, Optional[str]]:
    """Valida que la consulta DAX sea no vacía e inicie con EVALUATE o DEFINE."""
    if not isinstance(dax_query, str) or not dax_query.strip():
        return False, "La consulta DAX está vacía."
    limpia = _strip_dax_leading_comments(dax_query)
    if not re.match(r"^(?:EVALUATE|DEFINE)\b", limpia, flags=re.IGNORECASE):
        inicio = limpia[:40].replace("\n", " ")
        return (
            False,
            f"Consulta DAX inválida: debe comenzar con EVALUATE o DEFINE (recibido: '{inicio}...').",
        )
    return True, None


def _limpiar_nombres_columnas(columnas: list[str]) -> list[str]:
    """Normaliza encabezados de Power BI (ej. DimTiempo[Anio] -> Anio, [Total] -> Total)."""
    limpias: list[str] = []
    vistas: set[str] = set()
    for col in columnas:
        col_str = str(col).strip()
        match = _COL_BRACKET_RE.match(col_str)
        candidata = match.group(1).strip() if match else col_str
        # Si hay colisión entre dos tablas distintas, conserva el nombre completo original
        if candidata in vistas:
            candidata = col_str
        vistas.add(candidata)
        limpias.append(candidata)
    return limpias


def _extraer_error_api(resp: requests.Response) -> tuple[str, str]:
    """Extrae código y mensaje limpio de error desde una respuesta HTTP de Power BI / AS."""
    codigo = f"HTTP_{resp.status_code}"
    mensaje = resp.text.strip() or resp.reason or "Sin detalle de error."
    try:
        payload = resp.json()
    except ValueError:
        return codigo, mensaje[:1000]

    err = payload.get("error") if isinstance(payload, dict) else None
    if not isinstance(err, dict):
        return codigo, str(payload)[:1000]

    codigo = str(err.get("code") or codigo)
    partes: list[str] = []

    if err.get("message"):
        partes.append(str(err["message"]))

    pbi_err = err.get("pbi.error")
    if isinstance(pbi_err, dict):
        pbi_code = pbi_err.get("code")
        if pbi_code and pbi_code != codigo:
            codigo = f"{codigo}/{pbi_code}"
        for det in pbi_err.get("details", []) or []:
            if not isinstance(det, dict):
                continue
            detail_obj = det.get("detail")
            if isinstance(detail_obj, dict) and detail_obj.get("value"):
                partes.append(str(detail_obj["value"]))
            elif det.get("message"):
                partes.append(str(det["message"]))

    # Eliminar duplicados preservando orden
    unicos = list(dict.fromkeys(p.strip() for p in partes if p and p.strip()))
    mensaje_final = " | ".join(unicos) if unicos else mensaje[:1000]
    return codigo, mensaje_final


def _diagnosticar_error_http(status_code: int, codigo: str, detalle: str, contexto: str = "") -> str:
    """Genera un diagnóstico accionable según el código HTTP de Power BI REST API."""
    ctx = f" ({contexto})" if contexto else ""
    if status_code == 400:
        return f"[HTTP 400 - Error DAX/Solicitud{ctx}] {codigo}: {detalle}"
    if status_code == 401:
        return (
            f"[HTTP 401 - No autorizado{ctx}] El token expiró o no fue aceptado por Power BI "
            f"tras reintentar autenticación. {codigo}: {detalle}"
        )
    if status_code == 403:
        return (
            f"[HTTP 403 - Acceso denegado{ctx}] {codigo}: {detalle} | "
            "Diagnóstico: verifica (1) que la cuenta Invitado B2B tenga permiso 'Build' "
            "(Compilar) explícito sobre el modelo semántico y (2) que el administrador de "
            "Power BI/Fabric tenga habilitada la configuración de inquilino "
            "'Dataset Execute Queries REST API' para usuarios externos/invitados."
        )
    if status_code == 404:
        return (
            f"[HTTP 404 - Recurso no encontrado{ctx}] {codigo}: {detalle} | "
            "Diagnóstico: el dataset, reporte o workspace no existe o no es visible para esta cuenta."
        )
    if status_code == 429:
        return (
            f"[HTTP 429 - Rate Limit excedido{ctx}] {codigo}: {detalle} | "
            "Se agotaron los reintentos con backoff exponencial."
        )
    return f"[HTTP {status_code}{ctx}] {codigo}: {detalle}"


class _TimeoutSession(requests.Session):
    """Session HTTP con timeout estricto por defecto (connect, read) para evitar cuelgues de red."""

    def __init__(self, default_timeout: tuple[int, int] | int = (8, 25)) -> None:
        super().__init__()
        self._default_timeout = default_timeout

    def request(self, method: str, url: str, **kwargs: Any) -> requests.Response:
        if kwargs.get("timeout") is None:
            kwargs["timeout"] = self._default_timeout
        return super().request(method, url, **kwargs)


class PowerBIConnector:
    """Motor reutilizable para autenticación MSAL y consultas DAX a Power BI REST API v1.0."""

    def __init__(
        self,
        env_path: Optional[Path] = None,
        cache_path: Optional[Path] = None,
        timeout: tuple[int, int] | int = (8, 25),
        max_retries: int = 3,
    ) -> None:
        self.env_path: Path = Path(env_path) if env_path else ENV_FILE
        self.cache_path: Path = Path(cache_path) if cache_path else CACHE_FILE
        self.timeout: tuple[int, int] | int = timeout
        self.max_retries: int = max_retries

        if self.env_path.exists():
            load_dotenv(self.env_path, override=True)

        self.group_id: str = os.getenv("PBI_GROUP_ID", "").strip()
        self.report_id: str = os.getenv("PBI_REPORT_ID", "").strip()
        env_dataset_id = os.getenv("PBI_DATASET_ID", "").strip()
        self.dataset_id: Optional[str] = (
            env_dataset_id if env_dataset_id not in _DATASET_ID_PLACEHOLDERS else None
        )

        self._session: requests.Session = _TimeoutSession(default_timeout=self.timeout)
        self._session.headers.update({"Accept": "application/json"})
        self._msal_http_client: requests.Session = _TimeoutSession(default_timeout=(8, 25))

        # Credenciales opcionales de Service Principal (operación 24/7 sin caché local en la nube)
        self._sp_tenant_id: str = os.getenv("PBI_TENANT_ID", "").strip()
        self._sp_client_id: str = os.getenv("PBI_CLIENT_ID", "").strip()
        self._sp_client_secret: str = os.getenv("PBI_CLIENT_SECRET", "").strip()
        self._usar_service_principal: bool = bool(
            self._sp_tenant_id and self._sp_client_id and self._sp_client_secret
        )

        self._token_cache: msal.SerializableTokenCache = msal.SerializableTokenCache()
        self._cargar_cache_msal()
        if self._usar_service_principal:
            self._msal_app: Any = msal.ConfidentialClientApplication(
                client_id=self._sp_client_id,
                authority=f"https://login.microsoftonline.com/{self._sp_tenant_id}",
                client_credential=self._sp_client_secret,
                token_cache=self._token_cache,
                http_client=self._msal_http_client,
            )
        else:
            self._msal_app = msal.PublicClientApplication(
                client_id=CLIENT_ID,
                authority=AUTHORITY,
                token_cache=self._token_cache,
                http_client=self._msal_http_client,
            )
        self._access_token: Optional[str] = None
        self._account_username: Optional[str] = None

    def _cargar_cache_msal(self) -> None:
        if self.cache_path.exists():
            try:
                contenido = self.cache_path.read_text(encoding="utf-8")
                if contenido.strip():
                    self._token_cache.deserialize(contenido)
                    return
            except Exception as exc:
                print(f"[AVISO] No se pudo leer la caché MSAL previa ({exc}). Se generará una nueva.")
        # Respaldo seguro para Streamlit Cloud / contenedores sin archivo .pbi_token_cache.bin
        cache_b64 = os.getenv("PBI_TOKEN_CACHE_B64", "").strip()
        if cache_b64:
            try:
                decoded = base64.b64decode(cache_b64).decode("utf-8")
                if decoded.strip():
                    self._token_cache.deserialize(decoded)
                    return
            except Exception:
                pass
        cache_json = os.getenv("PBI_TOKEN_CACHE_JSON", "").strip()
        if cache_json:
            try:
                self._token_cache.deserialize(cache_json)
            except Exception:
                pass

    def _guardar_cache_msal(self) -> None:
        if self._token_cache.has_state_changed:
            try:
                self.cache_path.write_text(self._token_cache.serialize(), encoding="utf-8")
            except OSError:
                pass

    def obtener_token(self, force_refresh: bool = False) -> str:
        """Obtiene un token Bearer válido para Power BI REST API (Service Principal, caché silenciosa o Device Code)."""
        if self._access_token and not force_refresh:
            return self._access_token

        if self._usar_service_principal:
            resultado_sp = self._msal_app.acquire_token_for_client(scopes=SCOPES)
            if not resultado_sp or "access_token" not in resultado_sp:
                err_code = (resultado_sp or {}).get("error", "sp_auth_error")
                err_desc = (resultado_sp or {}).get("error_description", "No se obtuvo token de Service Principal.")
                raise RuntimeError(f"Error de autenticación Power BI Service Principal ({err_code}): {err_desc}")
            self._access_token = str(resultado_sp["access_token"])
            self._account_username = "ServicePrincipal"
            return self._access_token

        cuentas = self._msal_app.get_accounts()
        resultado: Optional[dict[str, Any]] = None

        if cuentas:
            resultado = self._msal_app.acquire_token_silent(
                scopes=SCOPES,
                account=cuentas[0],
                force_refresh=force_refresh,
            )

        if not resultado or "access_token" not in resultado:
            flow = self._msal_app.initiate_device_flow(scopes=SCOPES)
            if "user_code" not in flow:
                raise RuntimeError(
                    f"No se pudo iniciar Device Code Flow: "
                    f"{flow.get('error', 'unknown')} - {flow.get('error_description', flow)}"
                )
            verification_uri = flow.get("verification_uri") or flow.get(
                "verification_url", "https://microsoft.com/devicelogin"
            )
            user_code = flow["user_code"]
            print("\n=== INICIO DE SESIÓN MICROSOFT (DEVICE CODE FLOW) ===", flush=True)
            print(f"URL:    {verification_uri}", flush=True)
            print(f"CÓDIGO: {user_code}", flush=True)
            if flow.get("message"):
                print(f"INFO:   {flow['message']}", flush=True)
            print(
                "Esperando confirmación del inicio de sesión con tu cuenta de Invitado Marketwatch...\n",
                flush=True,
            )
            resultado = self._msal_app.acquire_token_by_device_flow(flow)

        self._guardar_cache_msal()

        if not resultado or "access_token" not in resultado:
            err_code = (resultado or {}).get("error", "auth_error")
            err_desc = (resultado or {}).get("error_description", "No se obtuvo access_token.")
            raise RuntimeError(f"Error de autenticación Microsoft Entra ID ({err_code}): {err_desc}")

        self._access_token = str(resultado["access_token"])
        claims = resultado.get("id_token_claims") or {}
        self._account_username = (
            claims.get("preferred_username")
            or claims.get("upn")
            or (cuentas[0].get("username") if cuentas else None)
        )
        etiqueta_cuenta = f" ({self._account_username})" if self._account_username else ""
        print(f"[OK] Autenticación exitosa con Microsoft Entra ID{etiqueta_cuenta}.", flush=True)
        return self._access_token

    def _headers_autorizados(self, force_refresh: bool = False) -> dict[str, str]:
        token = self.obtener_token(force_refresh=force_refresh)
        return {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

    def _request_resiliente(
        self,
        method: str,
        url: str,
        json_payload: Optional[dict[str, Any]] = None,
        timeout: Optional[tuple[int, int] | int] = None,
    ) -> requests.Response:
        """Ejecuta una petición HTTP con timeout estricto (8, 25), renovación ante 401 y backoff 429/503."""
        req_timeout = timeout or self.timeout
        renovado_401 = False
        intento = 0

        while True:
            headers = self._headers_autorizados(force_refresh=False)
            resp = self._session.request(
                method=method,
                url=url,
                headers=headers,
                json=json_payload,
                timeout=req_timeout,
            )

            # Manejo explícito de 401: forzar refresco de token y reintentar una vez
            if resp.status_code == 401 and not renovado_401:
                renovado_401 = True
                print("[AVISO] HTTP 401 recibido. Renovando token de Microsoft Entra ID...")
                self.obtener_token(force_refresh=True)
                continue

            # Manejo explícito de 429 / 503 con backoff exponencial
            if resp.status_code in (429, 503) and intento < self.max_retries:
                intento += 1
                retry_after = resp.headers.get("Retry-After")
                if retry_after and retry_after.isdigit():
                    espera = min(int(retry_after), 60)
                else:
                    espera = 2 ** intento
                print(
                    f"[AVISO] HTTP {resp.status_code} en Power BI API. "
                    f"Reintento {intento}/{self.max_retries} en {espera}s..."
                )
                time.sleep(espera)
                continue

            return resp

    def _persistir_dataset_id_en_env(self, dataset_id: str) -> None:
        """Actualiza únicamente la línea PBI_DATASET_ID= en .env sin alterar las demás variables."""
        if not self.env_path.exists():
            self.env_path.write_text(f"PBI_DATASET_ID={dataset_id}\n", encoding="utf-8")
            print(f"[OK] PBI_DATASET_ID guardado en {self.env_path.name}.")
            return

        texto_original = self.env_path.read_text(encoding="utf-8")
        lineas = texto_original.splitlines(keepends=True)
        actualizado = False
        nuevas_lineas: list[str] = []

        for linea in lineas:
            if re.match(r"^\s*PBI_DATASET_ID\s*=", linea):
                salto = "\r\n" if linea.endswith("\r\n") else ("\n" if linea.endswith("\n") else "")
                nuevas_lineas.append(f"PBI_DATASET_ID={dataset_id}{salto}")
                actualizado = True
            else:
                nuevas_lineas.append(linea)

        if not actualizado:
            if nuevas_lineas and not nuevas_lineas[-1].endswith(("\n", "\r\n")):
                nuevas_lineas.append("\n")
            nuevas_lineas.append(f"PBI_DATASET_ID={dataset_id}\n")

        self.env_path.write_text("".join(nuevas_lineas), encoding="utf-8")
        os.environ["PBI_DATASET_ID"] = dataset_id
        print(f"[OK] PBI_DATASET_ID persistido en {self.env_path.name}: {dataset_id}")

    def detectar_dataset_id(self, persistir_env: bool = True) -> str:
        """Resuelve el PBI_DATASET_ID desde .env o por cascada oficial de endpoints Power BI REST API."""
        if self.dataset_id and self.dataset_id not in _DATASET_ID_PLACEHOLDERS:
            return self.dataset_id

        errores_cascada: list[str] = []

        # 1 y 2: Descubrimiento a partir del Reporte (en workspace y en myorg)
        rutas_reporte: list[tuple[str, str]] = []
        if self.group_id and self.report_id:
            rutas_reporte.append(
                (
                    "groups/reports",
                    f"{PBI_API_BASE}/groups/{self.group_id}/reports/{self.report_id}",
                )
            )
        if self.report_id:
            rutas_reporte.append(
                (
                    "myorg/reports",
                    f"{PBI_API_BASE}/reports/{self.report_id}",
                )
            )

        for etiqueta, url in rutas_reporte:
            try:
                resp = self._request_resiliente("GET", url)
                if resp.status_code == 200:
                    ds_id = str(resp.json().get("datasetId") or "").strip()
                    if ds_id:
                        self.dataset_id = ds_id
                        print(f"[OK] Dataset ID detectado automáticamente vía {etiqueta}: {ds_id}")
                        if persistir_env:
                            self._persistir_dataset_id_en_env(ds_id)
                        return ds_id
                    errores_cascada.append(f"{etiqueta}: HTTP 200 sin campo 'datasetId'.")
                else:
                    cod, det = _extraer_error_api(resp)
                    errores_cascada.append(
                        _diagnosticar_error_http(resp.status_code, cod, det, etiqueta)
                    )
            except requests.RequestException as exc:
                errores_cascada.append(f"{etiqueta}: error de red ({exc})")

        # 3: Cascada final vía listado de datasets accesibles en myorg (y grupo si aplica)
        url_datasets = f"{PBI_API_BASE}/datasets"
        try:
            resp = self._request_resiliente("GET", url_datasets)
            if resp.status_code == 200:
                datasets = resp.json().get("value", []) or []
                if datasets:
                    print(f"[INFO] Datasets visibles en myorg/datasets ({len(datasets)}):")
                    for ds in datasets:
                        print(f"       - {ds.get('name', 'Sin nombre')} | ID: {ds.get('id')}")

                    seleccionado = None
                    if len(datasets) == 1:
                        seleccionado = datasets[0]
                    else:
                        for ds in datasets:
                            nombre_norm = str(ds.get("name", "")).lower().replace(" ", "")
                            if "marketwatch" in nombre_norm:
                                seleccionado = ds
                                break

                    if seleccionado and seleccionado.get("id"):
                        ds_id = str(seleccionado["id"]).strip()
                        self.dataset_id = ds_id
                        print(
                            f"[OK] Dataset seleccionado automáticamente: "
                            f"{seleccionado.get('name')} ({ds_id})"
                        )
                        if persistir_env:
                            self._persistir_dataset_id_en_env(ds_id)
                        return ds_id

                    errores_cascada.append(
                        "myorg/datasets: se encontraron múltiples datasets sin coincidencia clara "
                        "con 'Market Watch'. Define PBI_DATASET_ID manualmente en .env."
                    )
                else:
                    errores_cascada.append("myorg/datasets: devolvió 0 datasets visibles.")
            else:
                cod, det = _extraer_error_api(resp)
                errores_cascada.append(
                    _diagnosticar_error_http(resp.status_code, cod, det, "myorg/datasets")
                )
        except requests.RequestException as exc:
            errores_cascada.append(f"myorg/datasets: error de red ({exc})")

        raise RuntimeError(
            "No se pudo detectar automáticamente PBI_DATASET_ID. Detalle de cascada:\n  - "
            + "\n  - ".join(errores_cascada)
        )

    def _endpoints_execute_queries(self, dataset_id: str) -> list[str]:
        endpoints = [f"{PBI_API_BASE}/datasets/{dataset_id}/executeQueries"]
        if self.group_id:
            endpoints.append(
                f"{PBI_API_BASE}/groups/{self.group_id}/datasets/{dataset_id}/executeQueries"
            )
        return endpoints

    def ejecutar_dax(self, dax_query: str, limpiar_columnas: bool = True) -> dict[str, Any]:
        """Ejecuta una consulta DAX contra Power BI REST API y retorna un diccionario estructurado."""
        t0 = time.perf_counter()

        def _error_result(mensaje: str, endpoint: str = "") -> dict[str, Any]:
            return {
                "ok": False,
                "df": pd.DataFrame(),
                "filas": 0,
                "columnas": [],
                "latencia_ms": round((time.perf_counter() - t0) * 1000, 2),
                "endpoint_usado": endpoint,
                "error": mensaje,
            }

        es_valida, err_val = _validar_consulta_dax(dax_query)
        if not es_valida:
            return _error_result(err_val or "Consulta DAX inválida.")

        try:
            dataset_id = self.detectar_dataset_id(persistir_env=True)
        except Exception as exc:
            return _error_result(str(exc))

        payload = {
            "queries": [{"query": dax_query}],
            "serializerSettings": {"includeNulls": True},
        }
        endpoints = self._endpoints_execute_queries(dataset_id)
        errores_endpoints: list[str] = []
        ultimo_endpoint = endpoints[0]

        for idx, endpoint in enumerate(endpoints):
            ultimo_endpoint = endpoint
            try:
                resp = self._request_resiliente("POST", endpoint, json_payload=payload)
            except requests.RequestException as exc:
                errores_endpoints.append(f"Error de red en {endpoint}: {exc}")
                continue

            if resp.status_code == 200:
                try:
                    data = resp.json()
                except ValueError as exc:
                    return _error_result(f"Respuesta JSON inválida desde Power BI: {exc}", endpoint)

                results = data.get("results") or []
                if results and isinstance(results[0], dict) and results[0].get("error"):
                    err_obj = results[0]["error"]
                    msg = err_obj.get("message") or str(err_obj)
                    return _error_result(f"[Error en resultado DAX] {msg}", endpoint)

                tables = (results[0].get("tables") if results else None) or []
                rows = (tables[0].get("rows") if tables else None) or []
                df = pd.DataFrame(rows)
                if limpiar_columnas and not df.empty:
                    df.columns = _limpiar_nombres_columnas([str(c) for c in df.columns])

                return {
                    "ok": True,
                    "df": df,
                    "filas": int(len(df)),
                    "columnas": list(df.columns),
                    "latencia_ms": round((time.perf_counter() - t0) * 1000, 2),
                    "endpoint_usado": endpoint,
                    "error": None,
                }

            codigo, detalle = _extraer_error_api(resp)
            diagnostico = _diagnosticar_error_http(resp.status_code, codigo, detalle, endpoint)
            errores_endpoints.append(diagnostico)

            # Si es error de sintaxis DAX (400), no tiene sentido probar el endpoint secundario
            if resp.status_code == 400:
                return _error_result(diagnostico, endpoint)

            # Si hay endpoint secundario y falló con 403/404, intentamos el fallback
            if idx == 0 and len(endpoints) > 1 and resp.status_code in (403, 404):
                continue

            return _error_result(diagnostico, endpoint)

        return _error_result(" || ".join(errores_endpoints), ultimo_endpoint)

    def health_check(self) -> dict[str, Any]:
        """Verifica token válido, Dataset ID resuelto y conectividad DAX con micro-consulta."""
        t0 = time.perf_counter()
        try:
            self.obtener_token(force_refresh=False)
            dataset_id = self.detectar_dataset_id(persistir_env=True)
        except Exception as exc:
            return {
                "ok": False,
                "autenticado": bool(self._access_token),
                "cuenta": self._account_username,
                "dataset_id": self.dataset_id,
                "latencia_ms": round((time.perf_counter() - t0) * 1000, 2),
                "endpoint_usado": "",
                "error": str(exc),
            }

        res = self.ejecutar_dax('EVALUATE ROW("status", 1)', limpiar_columnas=True)
        status_ok = bool(res["ok"] and res["filas"] == 1)
        return {
            "ok": status_ok,
            "autenticado": True,
            "cuenta": self._account_username,
            "dataset_id": dataset_id,
            "latencia_ms": res["latencia_ms"],
            "endpoint_usado": res["endpoint_usado"],
            "error": res["error"],
        }

    def _cargar_paginas_pbir(self, incluir_excluidas: bool = False) -> list[dict[str, str]]:
        """Carga las páginas reales del reporte desde 02_schema_extraido/Layout_PBIR.json."""
        if not LAYOUT_PBIR_PATH.exists():
            return []
        try:
            pbir = json.loads(LAYOUT_PBIR_PATH.read_text(encoding="utf-8"))
        except Exception:
            return []

        paginas: list[dict[str, str]] = []
        for p in pbir.get("paginas", []) or []:
            pid = str(p.get("id") or p.get("name") or "").strip()
            titulo = str(p.get("titulo") or p.get("displayName") or pid).strip()
            if not pid:
                continue
            if not incluir_excluidas and titulo in _PAGINAS_EXCLUIDAS:
                continue
            paginas.append({"name": pid, "displayName": titulo})
        return paginas

    def obtener_info_embed(self, force_refresh: bool = False) -> dict[str, Any]:
        """
        Obtiene metadatos oficiales de incrustación (embedUrl, token AAD, secure_embed_url
        y catálogo de páginas PBIR) para Power BI Embedded JS SDK y respaldo Iframe Directo.
        """
        report_id = self.report_id
        group_id = self.group_id
        secure_embed_url = (
            f"https://app.powerbi.com/reportEmbed"
            f"?reportId={report_id}&groupId={group_id}"
            f"&autoAuth=true&navContentPaneEnabled=true&filterPaneEnabled=false"
        )
        paginas = self._cargar_paginas_pbir(incluir_excluidas=False)

        if not report_id or not group_id:
            return {
                "ok": False,
                "report_id": report_id,
                "group_id": group_id,
                "dataset_id": self.dataset_id or "",
                "report_name": "",
                "embed_url": "",
                "secure_embed_url": secure_embed_url,
                "access_token": "",
                "paginas": paginas,
                "error": "Faltan PBI_GROUP_ID o PBI_REPORT_ID en .env.",
            }

        try:
            access_token = self.obtener_token(force_refresh=force_refresh)
        except Exception as exc:
            return {
                "ok": False,
                "report_id": report_id,
                "group_id": group_id,
                "dataset_id": self.dataset_id or "",
                "report_name": "",
                "embed_url": "",
                "secure_embed_url": secure_embed_url,
                "access_token": "",
                "paginas": paginas,
                "error": f"Error obteniendo token Microsoft Entra ID: {exc}",
            }

        url = f"{PBI_API_BASE}/groups/{group_id}/reports/{report_id}"
        try:
            resp = self._request_resiliente("GET", url)
            # Refrescar referencia local en caso de que _request_resiliente haya renovado el token
            if self._access_token:
                access_token = self._access_token
        except requests.RequestException as exc:
            return {
                "ok": False,
                "report_id": report_id,
                "group_id": group_id,
                "dataset_id": self.dataset_id or "",
                "report_name": "",
                "embed_url": "",
                "secure_embed_url": secure_embed_url,
                "access_token": access_token,
                "paginas": paginas,
                "error": f"Error de red consultando reporte Power BI: {exc}",
            }

        if resp.status_code != 200:
            cod, det = _extraer_error_api(resp)
            return {
                "ok": False,
                "report_id": report_id,
                "group_id": group_id,
                "dataset_id": self.dataset_id or "",
                "report_name": "",
                "embed_url": "",
                "secure_embed_url": secure_embed_url,
                "access_token": access_token,
                "paginas": paginas,
                "error": _diagnosticar_error_http(resp.status_code, cod, det, "groups/reports"),
            }

        data = resp.json()
        embed_url = str(data.get("embedUrl") or "").strip()
        report_name = str(data.get("name") or "Market Watch").strip()
        resolved_report_id = str(data.get("id") or report_id).strip()
        resolved_dataset_id = str(data.get("datasetId") or self.dataset_id or "").strip()

        if resolved_dataset_id and not self.dataset_id:
            self.dataset_id = resolved_dataset_id
            self._persistir_dataset_id_en_env(resolved_dataset_id)

        return {
            "ok": True,
            "report_id": resolved_report_id,
            "group_id": group_id,
            "dataset_id": resolved_dataset_id,
            "report_name": report_name,
            "embed_url": embed_url,
            "secure_embed_url": secure_embed_url,
            "access_token": access_token,
            "paginas": paginas,
            "error": None,
        }


# ---------------------------------------------------------------------------
# Wrappers funcionales de compatibilidad (singleton)
# ---------------------------------------------------------------------------
_DEFAULT_CONNECTOR: Optional[PowerBIConnector] = None


def _get_connector() -> PowerBIConnector:
    global _DEFAULT_CONNECTOR
    if _DEFAULT_CONNECTOR is None:
        _DEFAULT_CONNECTOR = PowerBIConnector()
    return _DEFAULT_CONNECTOR


def obtener_token_pbi(force_refresh: bool = False) -> str:
    return _get_connector().obtener_token(force_refresh=force_refresh)


def detectar_dataset_id() -> str:
    return _get_connector().detectar_dataset_id(persistir_env=True)


def ejecutar_dax(dax_query: str, limpiar_columnas: bool = True) -> dict[str, Any]:
    return _get_connector().ejecutar_dax(dax_query=dax_query, limpiar_columnas=limpiar_columnas)


def obtener_info_embed(force_refresh: bool = False) -> dict[str, Any]:
    return _get_connector().obtener_info_embed(force_refresh=force_refresh)


# ---------------------------------------------------------------------------
# Batería de pruebas reales contra Market Watch
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    print("=== VERIFICACIÓN CONECTOR POWER BI (MARKET WATCH) ===")
    conector = _get_connector()

    hc = conector.health_check()
    print(f"Health Check: {'OK' if hc['ok'] else 'ERROR'}")
    print(f"  Cuenta:         {hc.get('cuenta') or 'No informada'}")
    print(f"  Dataset ID:     {hc.get('dataset_id') or 'No detectado'}")
    print(f"  Latencia (ms):  {hc.get('latencia_ms')}")
    print(f"  Endpoint usado: {hc.get('endpoint_usado') or 'N/A'}")
    if hc.get("error"):
        print(f"  Error:          {hc['error']}")

    pruebas = [
        (
            "Test 1 (Serie Macro Anual)",
            """
            EVALUATE
            SUMMARIZECOLUMNS(
                DimTiempo[Anio],
                "Total_Ventas", [Total Ventas],
                "Total_Exportaciones", [Total Exportaciones],
                "Total_Compras", [Total Compras],
                "Margen_Operativo_Pct", [% Margen Operativo]
            )
            ORDER BY DimTiempo[Anio] ASC
            """,
        ),
        (
            "Test 2 (Top 5 Macro-Sectores CIIU por Ventas)",
            """
            EVALUATE
            TOPN(
                5,
                SUMMARIZECOLUMNS(
                    DimCIIU[Nivel1_Descripcion],
                    "Total_Ventas", [Total Ventas]
                ),
                [Total_Ventas], DESC
            )
            ORDER BY [Total_Ventas] DESC
            """,
        ),
        (
            "Test 3 (Control de Pronósticos vs Ventas Reales)",
            """
            EVALUATE
            SUMMARIZECOLUMNS(
                DimTiempo[Anio],
                "Ventas_Reales", [Total Ventas Reales],
                "Pronosticos", [Total Pronosticos],
                "Variacion_vs_Pronostico", [Ventas Reales vs Pronosticos]
            )
            ORDER BY DimTiempo[Anio] DESC
            """,
        ),
    ]

    pd.set_option("display.max_columns", None)
    pd.set_option("display.width", 160)

    for nombre_test, query_dax in pruebas:
        print(f"\n--- {nombre_test} ---")
        res = conector.ejecutar_dax(query_dax, limpiar_columnas=True)
        estado = "OK" if res["ok"] else "ERROR"
        print(f"Estado:         {estado}")
        print(f"Latencia (ms):  {res['latencia_ms']}")
        print(f"Endpoint usado: {res['endpoint_usado'] or 'N/A'}")
        if res["ok"]:
            print(f"Filas:          {res['filas']}")
            if not res["df"].empty:
                print(res["df"].to_string(index=False))
            else:
                print("(Sin filas devueltas)")
        else:
            print(f"Error:          {res['error']}")
