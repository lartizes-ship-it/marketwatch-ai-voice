"""
Lanzador Inteligente en 1 Clic — MarketWatch AI Voice (AI Studio — Human Prime).

Comportamiento:
  1. Verifica si el puerto 8501 ya tiene Streamlit corriendo:
       - Si está activo: abre http://localhost:8501 sin duplicar procesos.
       - Si no está activo: levanta Streamlit en modo headless y silencioso (sin ventana negra),
         espera a que el puerto 8501 responda y abre el navegador automáticamente.
  2. Si `data/radar/04_matriz_estrategica.json` no existe o tiene > 15 días de antigüedad,
     dispara en segundo plano `python -m agents.orchestrator` sin bloquear la apertura de la app.
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
import webbrowser
from datetime import date, datetime
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
APP_FILE = BASE_DIR / "05_app_marketwatch.py"
MATRIZ_PATH = BASE_DIR / "data" / "radar" / "04_matriz_estrategica.json"
HOST = "127.0.0.1"
PORT = 8501
APP_URL = f"http://localhost:{PORT}"
CADENCIA_DIAS = 15


def _resolver_python() -> str:
    venv_py = BASE_DIR / ".venv" / "Scripts" / "python.exe"
    if venv_py.exists():
        return str(venv_py)
    return sys.executable or "python"


def _flags_silenciosos_windows() -> int:
    if os.name != "nt":
        return 0
    create_no_window = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    detached = getattr(subprocess, "DETACHED_PROCESS", 0x00000008)
    return create_no_window | detached


def puerto_activo(host: str = HOST, port: int = PORT, timeout: float = 0.6) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def radar_desactualizado(matriz_path: Path = MATRIZ_PATH, max_dias: int = CADENCIA_DIAS) -> bool:
    if not matriz_path.exists():
        return True
    try:
        edad_archivo_dias = (time.time() - matriz_path.stat().st_mtime) / 86400.0
        if edad_archivo_dias > max_dias:
            return True
        data = json.loads(matriz_path.read_text(encoding="utf-8"))
        fecha_corte = str(data.get("fecha_corte") or "")[:10]
        if fecha_corte:
            dt_corte = date.fromisoformat(fecha_corte)
            return (date.today() - dt_corte).days > max_dias
    except Exception:
        return True
    return False


def disparar_radar_background_si_vencido(py_exe: str) -> bool:
    if not radar_desactualizado():
        return False
    try:
        subprocess.Popen(
            [py_exe, "-m", "agents.orchestrator"],
            cwd=str(BASE_DIR),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL,
            creationflags=_flags_silenciosos_windows(),
            close_fds=True,
        )
        return True
    except Exception:
        return False


def iniciar_streamlit_silencioso(py_exe: str, espera_max_seg: float = 18.0) -> bool:
    cmd = [
        py_exe,
        "-m",
        "streamlit",
        "run",
        str(APP_FILE),
        "--server.headless",
        "true",
        "--server.port",
        str(PORT),
    ]
    subprocess.Popen(
        cmd,
        cwd=str(BASE_DIR),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        stdin=subprocess.DEVNULL,
        creationflags=_flags_silenciosos_windows(),
        close_fds=True,
    )
    inicio = time.monotonic()
    while (time.monotonic() - inicio) < espera_max_seg:
        if puerto_activo():
            return True
        time.sleep(0.35)
    return puerto_activo()


def main() -> None:
    py_exe = _resolver_python()
    disparar_radar_background_si_vencido(py_exe)

    if not puerto_activo():
        iniciar_streamlit_silencioso(py_exe)

    webbrowser.open(APP_URL)


if __name__ == "__main__":
    main()
