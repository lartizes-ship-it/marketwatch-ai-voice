@echo off
chcp 65001 >nul
setlocal EnableDelayedExpansion

set "ENCONTRADO=0"

for /f "tokens=5" %%a in ('netstat -ano ^| findstr /R ":8501 .*LISTENING"') do (
    if not "%%a"=="0" (
        set "ENCONTRADO=1"
        taskkill /PID %%a /T /F >nul 2>&1
    )
)

if "!ENCONTRADO!"=="1" (
    echo [OK] Market Watch Voz detenido limpiamente en el puerto 8501.
) else (
    echo [INFO] No se encontro ninguna instancia activa de Market Watch en el puerto 8501.
)

timeout /t 3 /nobreak >nul
endlocal
exit /b 0
