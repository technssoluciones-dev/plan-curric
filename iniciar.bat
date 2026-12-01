@echo off
chcp 65001 >nul
title PlanCurric - Sistema de Planificaciones UTP
cd /d "%~dp0"
echo ============================================================
echo   PlanCurric - Iniciando servidor...
echo   Abriendo http://localhost:8765 automaticamente...
echo   UTP inicial:  usuario=utp  clave=utp2026
echo   Profesor demo: usuario=profesor  clave=profe2026
echo ============================================================

start "" "C:\Users\Hans\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe" "app\server.py"

rem Esperar 3 segundos a que el servidor levante y abrir navegador
timeout /t 3 /nobreak >nul
start "" "http://localhost:8765"

echo.
echo Servidor corriendo. La ventana del navegador se abrio automaticamente.
echo Para detener: cerrar esta ventana o pulsar Ctrl+C en la consola del servidor.
pause
