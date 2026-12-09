@echo off
chcp 65001 >nul
cd /d "%~dp0"

if exist "C:\Program Files\Git\cmd\git.exe" set "PATH=C:\Program Files\Git\cmd;%PATH%"
if exist "%LOCALAPPDATA%\Programs\Git\cmd\git.exe" set "PATH=%LOCALAPPDATA%\Programs\Git\cmd;%PATH%"
if exist "%LOCALAPPDATA%\Microsoft\WinGet\Packages\Git.MinGit_Microsoft.Winget.Source_8wekyb3d8bbwe\cmd\git.exe" set "PATH=%LOCALAPPDATA%\Microsoft\WinGet\Packages\Git.MinGit_Microsoft.Winget.Source_8wekyb3d8bbwe\cmd;%PATH%"

where git >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Git no esta instalado o no esta en el PATH.
    pause
    exit /b 1
)

echo ============================================================
echo   MARKET WATCH AI VOICE - ACTUALIZACION A STREAMLIT CLOUD
echo ============================================================

git add .

git diff --cached --quiet
if errorlevel 1 (
    for /f %%i in ('powershell -NoProfile -Command "Get-Date -Format yyyy-MM-dd_HH:mm"') do set "TS=%%i"
    git commit -m "Actualizacion Market Watch AI Voice (!TS!)" 2>nul || git commit -m "Actualizacion Market Watch AI Voice"
) else (
    echo [INFO] No hay cambios nuevos pendientes para commit.
)

git remote get-url origin >nul 2>&1
if errorlevel 1 (
    echo.
    echo [AVISO] Aun no has conectado el repositorio remoto de GitHub ^(origin^).
    echo         Ejecuta una sola vez:
    echo         git remote add origin https://github.com/TU_USUARIO/TU_REPO_PRIVADO.git
    echo         git push -u origin main
    echo.
    pause
    exit /b 0
)

echo [INFO] Subiendo cambios a GitHub ^(origin/main^)...
git push -u origin main
if errorlevel 1 (
    echo [ERROR] Fallo el push a GitHub. Verifica tus credenciales o conexion.
    pause
    exit /b 1
)

echo.
echo [OK] Cambios publicados en GitHub. Streamlit Cloud se actualizara automaticamente en segundos.
timeout /t 4 /nobreak >nul
exit /b 0
