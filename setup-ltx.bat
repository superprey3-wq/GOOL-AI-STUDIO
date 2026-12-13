@echo off
setlocal
cd /d "%~dp0"
set "HF_HOME=%CD%\app\runtime\ltx_hf"
set "PY=%CD%\app\runtime\python\Scripts\python.exe"
if not exist "%PY%" goto failed
"%PY%" installer\setup_ltx.py
if errorlevel 1 goto failed
pause
exit /b 0
:failed
echo LTX setup failed. Check Hugging Face access and console output.
pause
exit /b 1
