@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"

rem ---- Backend: create .venv and install missing runtime dependencies ----
if not exist ".venv\Scripts\python.exe" (
  echo [RuoJing] .venv not found, creating it...
  python -m venv .venv || (echo [RuoJing] Python 3.11+ not found in PATH & pause & exit /b 1)
)
".venv\Scripts\python.exe" -c "import fastapi, uvicorn, msgpack" >nul 2>nul
if errorlevel 1 (
  echo [RuoJing] Installing backend deps...
  ".venv\Scripts\python.exe" -m pip install -r core\requirements.txt || (echo [RuoJing] pip install failed & pause & exit /b 1)
)

rem ---- Frontend: install deps if missing ----
if not exist "web\node_modules" (
  echo [RuoJing] Installing frontend deps...
  call npm --prefix web ci || (echo [RuoJing] npm ci failed & pause & exit /b 1)
)

rem ---- Optional local MaaS gateway. Only its process loads the provider key. ----
if not defined RUOJING_CLOUD_URL if exist ".env.maas.local" (
  set "RUOJING_CLOUD_URL=http://127.0.0.1:8082"
  powershell -NoProfile -Command "try { if ((Invoke-RestMethod 'http://127.0.0.1:8082/health' -TimeoutSec 2).ok) { exit 0 } } catch {}; exit 1"
  if errorlevel 1 start "RuoJing MaaS :8082" /min /D "%~dp0core" "%~dp0.venv\Scripts\python.exe" -m uvicorn ruojing.cloud_model.gateway:from_env --factory --host 127.0.0.1 --port 8082 --env-file "..\.env.maas.local"
)

rem ---- Start backend (8765, hot reload) and frontend (Vite 5173) in separate windows ----
start "RuoJing Backend :8765" /D "%~dp0core" powershell -NoExit -Command "..\.venv\Scripts\python.exe -m uvicorn ruojing.app:app --host 127.0.0.1 --port 8765 --reload --reload-dir ruojing"
start "RuoJing Frontend :5173" /D "%~dp0web" powershell -NoExit -Command "npm run dev"

echo [RuoJing] Backend:  http://127.0.0.1:8765
echo [RuoJing] Frontend: http://localhost:5173
echo [RuoJing] Enter the pairing code shown in the Backend window on the "Connect" page.
timeout /t 8 >nul
start "" http://localhost:5173
