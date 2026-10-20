@echo off
setlocal EnableExtensions

REM ============================================================
REM  PSSM Spiritual Text Work - Start Backend + Frontend
REM  Double-click this file, or run from the repo root:
REM    start.cmd
REM ============================================================

cd /d "%~dp0"

set "FRONTEND_URL=http://127.0.0.1:5173"

echo.
echo  ========================================
echo   PSSM Spiritual Text Work
echo   Starting backend + frontend...
echo  ========================================
echo.

REM --- Backend (FastAPI / uvicorn on port 8000) ---
if not exist "backend" (
  echo [ERROR] backend folder not found.
  pause
  exit /b 1
)

if not exist "frontend" (
  echo [ERROR] frontend folder not found.
  pause
  exit /b 1
)

echo [1/2] Starting backend  (http://127.0.0.1:8000) ...

REM Prefer project venv if it exists; otherwise use system Python
if exist "backend\.venv\Scripts\activate.bat" (
  start "PSSM Backend" cmd /k "cd /d ""%~dp0backend"" && call .venv\Scripts\activate.bat && echo Backend venv activated. && uvicorn app.main:app --reload --host 127.0.0.1 --port 8000"
) else if exist "backend\venv\Scripts\activate.bat" (
  start "PSSM Backend" cmd /k "cd /d ""%~dp0backend"" && call venv\Scripts\activate.bat && echo Backend venv activated. && uvicorn app.main:app --reload --host 127.0.0.1 --port 8000"
) else (
  echo [WARN] No virtualenv found under backend\.venv or backend\venv
  echo        Using system Python. Create one with:
  echo          cd backend ^&^& python -m venv .venv ^&^& .venv\Scripts\activate ^&^& pip install -r requirements.txt
  echo.
  start "PSSM Backend" cmd /k "cd /d ""%~dp0backend"" && uvicorn app.main:app --reload --host 127.0.0.1 --port 8000"
)

REM Give the backend a moment to bind the port
timeout /t 2 /nobreak >nul

echo [2/2] Starting frontend (http://127.0.0.1:5173) ...

if not exist "frontend\node_modules" (
  echo [INFO] frontend\node_modules missing - running npm install first...
  start "PSSM Frontend" cmd /k "cd /d ""%~dp0frontend"" && npm install && npm run dev"
) else (
  start "PSSM Frontend" cmd /k "cd /d ""%~dp0frontend"" && npm run dev"
)

REM Open frontend in Google Chrome (fallback to default browser if Chrome is unavailable)
timeout /t 2 /nobreak >nul
set "CHROME_EXE="
if exist "%ProgramFiles%\Google\Chrome\Application\chrome.exe" set "CHROME_EXE=%ProgramFiles%\Google\Chrome\Application\chrome.exe"
if not defined CHROME_EXE if exist "%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe" set "CHROME_EXE=%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe"
if not defined CHROME_EXE if exist "%LocalAppData%\Google\Chrome\Application\chrome.exe" set "CHROME_EXE=%LocalAppData%\Google\Chrome\Application\chrome.exe"

if defined CHROME_EXE (
  echo [INFO] Opening frontend in Chrome...
  start "" "%CHROME_EXE%" "%FRONTEND_URL%"
) else (
  echo [WARN] Chrome not found in common paths. Opening default browser instead...
  start "" "%FRONTEND_URL%"
)

echo.
echo  Backend  : http://127.0.0.1:8000
echo  Frontend : %FRONTEND_URL%
echo  API docs : http://127.0.0.1:8000/docs
echo.
echo  Two new windows were opened. Close those windows to stop the servers.
echo  This launcher window can be closed safely.
echo.
pause
