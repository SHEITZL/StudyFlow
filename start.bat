@echo off
title StudyFlow (Port %APP_PORT%)
setlocal
cd /d "%~dp0"

if "%APP_PORT%"=="" set "APP_PORT=8530"
set "VENV_PY=%~dp0venv\Scripts\python.exe"

if not exist "%VENV_PY%" (
    echo [ERROR] venv fehlt: "%VENV_PY%"  - einmalig manuell anlegen.
    exit /b 1
)
if not exist "%~dp0frontend\dist\index.html" (
    echo [ERROR] frontend\dist fehlt - vor dem Start bauen: npm ci ^&^& npm run build
    exit /b 1
)

for /f "tokens=5" %%P in ('netstat -ano ^| findstr /c:"0.0.0.0:%APP_PORT%"') do (
    echo   Beende alte Instanz auf Port %APP_PORT% ^(PID %%P^) ...
    taskkill /F /PID %%P >nul 2>&1
)
ping -n 3 127.0.0.1 >nul 2>&1

cd /d "%~dp0backend"
echo Starte StudyFlow auf http://0.0.0.0:%APP_PORT% ...
"%VENV_PY%" -m uvicorn app.main:create_app --factory --host 0.0.0.0 --port %APP_PORT%
