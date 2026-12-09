@echo off
chcp 65001 >nul
title Detener Market Watch AI Voice

echo Deteniendo servidor local de Market Watch AI Voice (puerto 8501)...

powershell -NoProfile -ExecutionPolicy Bypass -Command "$pids = @(); $conns = Get-NetTCPConnection -LocalPort 8501 -ErrorAction SilentlyContinue | Select-Object -ExpandProperty OwningProcess -Unique; if ($conns) { $pids += $conns }; $procs = Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match '05_app_marketwatch\.py' } | Select-Object -ExpandProperty ProcessId; if ($procs) { $pids += $procs }; $pids = $pids | Where-Object { $_ -gt 4 } | Select-Object -Unique; if ($pids.Count -gt 0) { foreach ($p in $pids) { Stop-Process -Id $p -Force -ErrorAction SilentlyContinue }; Write-Host 'Servidor detenido correctamente.' -ForegroundColor Green } else { Write-Host 'No se encontro ningun servidor activo en el puerto 8501.' -ForegroundColor Yellow }"

timeout /t 2 /nobreak >nul
exit /b 0