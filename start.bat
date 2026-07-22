@echo off
setlocal
chcp 65001 >nul
set "ROOT=%~dp0"

pushd "%ROOT%" || (
  echo Failed to enter project directory: %ROOT%
  pause
  exit /b 1
)

echo === YJFZ Triage Training System ===
echo.

if not exist "backend\main.py" (
  echo backend\main.py not found. Please run this script from the project root.
  pause
  exit /b 1
)

if not exist "frontend\package.json" (
  echo frontend\package.json not found. Please run this script from the project root.
  pause
  exit /b 1
)

set "PY_CMD="
where python >nul 2>nul && set "PY_CMD=python"
if not defined PY_CMD where py >nul 2>nul && set "PY_CMD=py"

set "NPX_CMD="
where npx.cmd >nul 2>nul && set "NPX_CMD=npx.cmd"
if not defined NPX_CMD where npx >nul 2>nul && set "NPX_CMD=npx"

call :is_port_listening 8010
if errorlevel 1 (
  if not defined PY_CMD (
    echo Python was not found. Please install Python or activate the correct environment.
    pause
    exit /b 1
  )
  echo Starting backend on port 8010...
  start "TriageBackend" /D "%ROOT%backend" cmd /k "%PY_CMD% -m uvicorn main:app --host 127.0.0.1 --port 8010"
  timeout /t 3 /nobreak >nul
) else (
  echo Backend port 8010 is already running. Skip.
)

call :is_port_listening 3010
if errorlevel 1 (
  if not defined NPX_CMD (
    echo npx was not found. Please install Node.js and run npm install in frontend.
    pause
    exit /b 1
  )
  echo Starting frontend on port 3010...
  start "TriageFrontend" /D "%ROOT%frontend" cmd /k "%NPX_CMD% vite --host 127.0.0.1 --port 3010"
  timeout /t 5 /nobreak >nul
) else (
  echo Frontend port 3010 is already running. Skip.
)

echo.
echo Open http://127.0.0.1:3010
echo Demo account passwords should be provided by the training administrator.
popd
pause
exit /b 0

:is_port_listening
netstat -ano | findstr /R /C:":%~1 .*LISTENING" >nul
exit /b %errorlevel%
