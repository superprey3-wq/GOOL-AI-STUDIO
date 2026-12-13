@echo off
setlocal
cd /d "%~dp0"
set "PY=%CD%\app\runtime\python\Scripts\python.exe"
if not exist "%PY%" goto failed
"%PY%" installer\prepare_ltx_test.py %*
if errorlevel 1 goto failed
pause
exit /b 0
:failed
echo LTX test failed. See output above. Existing models were not removed.
pause
exit /b 1
