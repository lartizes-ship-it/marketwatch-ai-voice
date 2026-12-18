"""
Instalador de Icono Corporativo (.ico), Acceso Directo en Escritorio y Tarea Programada.

Funciones:
  1. Convierte `assets/logo_marketwatch.jpg` en `assets/logo_marketwatch.ico` multi-resolución
     (16, 32, 48, 64, 128, 256 px) usando Pillow con relleno cuadrado limpio (sin distorsión).
  2. Crea `MarketWatch AI.lnk` en el Escritorio de Windows del usuario actual mediante
     PowerShell nativo (`WScript.Shell`), sin requerir `pywin32`.
  3. Con `--programar-tarea`: registra en Windows Task Scheduler la tarea
     `MarketWatch_AI_Radar_Quincenal` (días 1 y 15 a las 07:00 AM).
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

from PIL import Image

BASE_DIR = Path(__file__).resolve().parent.parent
ASSETS_DIR = BASE_DIR / "assets"
LOGO_JPG = ASSETS_DIR / "logo_marketwatch.jpg"
LOGO_ICO = ASSETS_DIR / "logo_marketwatch.ico"
TARGET_VBS = BASE_DIR / "INICIAR_MARKETWATCH_VOZ.vbs"

ICON_SIZES = [(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]
SHORTCUT_NAME = "MarketWatch AI.lnk"
SHORTCUT_DESC = "MarketWatch AI — Inteligencia Económica (AI Studio — Human Prime)"
TASK_NAME = "MarketWatch_AI_Radar_Quincenal"


def generar_icono_multiresolucion(src_jpg: Path = LOGO_JPG, dst_ico: Path = LOGO_ICO) -> Path:
    if not src_jpg.exists():
        raise FileNotFoundError(f"No se encontró el logo origen: {src_jpg}")

    with Image.open(src_jpg) as im:
        im_rgba = im.convert("RGBA")
        lado = max(im_rgba.width, im_rgba.height)
        lienzo = Image.new("RGBA", (lado, lado), (255, 255, 255, 255))
        offset_x = (lado - im_rgba.width) // 2
        offset_y = (lado - im_rgba.height) // 2
        lienzo.paste(im_rgba, (offset_x, offset_y), im_rgba)
        lienzo_256 = lienzo.resize((256, 256), Image.Resampling.LANCZOS)
        dst_ico.parent.mkdir(parents=True, exist_ok=True)
        lienzo_256.save(dst_ico, format="ICO", sizes=ICON_SIZES)

    return dst_ico


def obtener_escritorio_windows() -> Path:
    ps_cmd = "[Environment]::GetFolderPath('Desktop')"
    out = subprocess.check_output(
        ["powershell", "-NoProfile", "-Command", ps_cmd],
        text=True,
        encoding="utf-8",
    ).strip()
    if out:
        return Path(out)
    return Path.home() / "Desktop"


def crear_acceso_directo_escritorio(
    target_vbs: Path = TARGET_VBS,
    icon_ico: Path = LOGO_ICO,
    working_dir: Path = BASE_DIR,
) -> Path:
    desktop_dir = obtener_escritorio_windows()
    desktop_dir.mkdir(parents=True, exist_ok=True)
    lnk_path = desktop_dir / SHORTCUT_NAME

    def _ps_esc(val: str) -> str:
        return val.replace("'", "''")

    ps_script = (
        "$WshShell = New-Object -ComObject WScript.Shell; "
        f"$Shortcut = $WshShell.CreateShortcut('{_ps_esc(str(lnk_path))}'); "
        f"$Shortcut.TargetPath = '{_ps_esc(str(target_vbs))}'; "
        f"$Shortcut.WorkingDirectory = '{_ps_esc(str(working_dir))}'; "
        f"$Shortcut.IconLocation = '{_ps_esc(str(icon_ico))},0'; "
        f"$Shortcut.Description = '{_ps_esc(SHORTCUT_DESC)}'; "
        "$Shortcut.Save();"
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps_script],
        check=True,
    )
    if not lnk_path.exists():
        raise RuntimeError(f"No se pudo verificar la creación del acceso directo en {lnk_path}")
    return lnk_path


def programar_tarea_quincenal() -> str:
    venv_py = BASE_DIR / ".venv" / "Scripts" / "python.exe"
    py_exe = str(venv_py) if venv_py.exists() else (sys.executable or "python")
    tr_cmd = f'cmd /c "cd /d ""{BASE_DIR}"" && ""{py_exe}"" -m agents.orchestrator"'
    cmd = [
        "schtasks",
        "/Create",
        "/TN",
        TASK_NAME,
        "/TR",
        tr_cmd,
        "/SC",
        "MONTHLY",
        "/D",
        "1,15",
        "/ST",
        "07:00",
        "/F",
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=True)
    return (res.stdout or "OK").strip()


def main() -> None:
    parser = argparse.ArgumentParser(description="Instala icono .ico, acceso directo y tarea quincenal opcional.")
    parser.add_argument(
        "--programar-tarea",
        action="store_true",
        help="Registra tarea en Windows Task Scheduler (días 1 y 15 a las 07:00 AM).",
    )
    args = parser.parse_args()

    ico_path = generar_icono_multiresolucion()
    lnk_path = crear_acceso_directo_escritorio(icon_ico=ico_path)
    print(f"[OK] Icono multi-resolución generado: {ico_path} ({ico_path.stat().st_size} bytes)")
    print(f"[OK] Acceso directo creado en Escritorio: {lnk_path}")

    if args.programar_tarea:
        msg = programar_tarea_quincenal()
        print(f"[OK] Tarea programada '{TASK_NAME}' registrada: {msg}")


if __name__ == "__main__":
    main()
