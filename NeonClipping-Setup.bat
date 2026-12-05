@echo off
setlocal
title Instalacion de Pegao
echo.
echo   Empieza la instalacion de Pegao (necesitas internet)...
echo   Este archivo solo descarga y ejecuta install.ps1. Si quieres leerlo, abrelo con el Bloc de notas.
echo.
set "F=%~dp0install.ps1"
if exist "%F%" goto :run
set "U=https://raw.githubusercontent.com/CamiloMaria/neonclipping/main/install.ps1"
set "F=%TEMP%\neonclipping-install.ps1"
powershell -NoProfile -ExecutionPolicy Bypass -Command "try { [Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12; Invoke-WebRequest -UseBasicParsing '%U%' -OutFile '%F%' } catch { Write-Host ('La descarga fallo: ' + $_.Exception.Message); exit 1 }"
if errorlevel 1 goto :fail
:run
powershell -NoProfile -ExecutionPolicy Bypass -File "%F%"
goto :end
:fail
echo.
echo   No se pudo descargar el instalador. Revisa tu conexion a internet y vuelve a hacer doble clic.
:end
echo.
pause
