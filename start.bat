@echo off
setlocal
title GOOL AI STUDIO
cd /d "%~dp0"
set "ROOT=%CD%"
set "PY=%ROOT%\app\runtime\python\Scripts\python.exe"
python -c "import sys; assert sys.version_info >= (3,10)" || goto :failed
node -e "if (+process.versions.node.split('.')[0] < 18) process.exit(1)" || goto :failed
where npm >nul 2>&1 || goto :failed
if not exist "%PY%" goto :setup
"%PY%" -c "from app.backend.main import app" || goto :setup
if not exist "%ROOT%\app\frontend\node_modules\.bin\vite.cmd" goto :setup
if not exist "%ROOT%\app\frontend\node_modules\electron\dist\electron.exe" goto :setup
goto :launch

:setup
python "%ROOT%\installer\bootstrap.py" || goto :failed

:launch
"%PY%" "%ROOT%\installer\setup_presenter.py"
if errorlevel 1 echo [WARN] Presenter downloads incomplete. Retry on next launch.
set "PATH=%ROOT%\app\runtime\ffmpeg;%PATH%"
"%PY%" -c "from app.backend.main import app" || goto :failed
"%PY%" "%ROOT%\installer\wait_backend.py" --timeout 3 >nul 2>&1
if not errorlevel 1 goto :frontend
start "GOOL Backend" /D "%ROOT%" "%PY%" -m uvicorn app.backend.main:app --host 127.0.0.1 --port 7860
"%PY%" "%ROOT%\installer\wait_backend.py" || goto :failed

:frontend
if not exist "%ROOT%\app\frontend\node_modules\electron\dist\electron.exe" goto :failed
cd /d "%ROOT%\app\frontend"
set "NODE_ENV=development"
call npm run dev:vite -- --host 127.0.0.1 --strictPort
if errorlevel 1 goto :failed
exit /b 0

:failed
echo [ERROR] GOOL AI STUDIO startup failed. See console output above.
pause
exit /b 1
