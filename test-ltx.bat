@echo off
setlocal
cd /d "%~dp0"
set "ROOT=%CD%"
set "PY=%ROOT%\app\runtime\python\Scripts\python.exe"
set "COMFY=%ROOT%\app\runtime\comfyui"
if not exist "%COMFY%\main.py" goto failed
if not exist "%PY%" goto failed
"%PY%" installer\prepare_ltx_test.py || goto failed
start "LTX test" /D "%COMFY%" "%PY%" main.py --listen 127.0.0.1 --port 8189 --enable-manager --enable-dynamic-vram --bf16-vae
timeout /t 8 /nobreak >nul
start "" http://127.0.0.1:8189
exit /b 0
:failed
echo LTX test preparation failed. See output above.
pause
exit /b 1
