@echo off
setlocal DisableDelayedExpansion
set "AT_PY=%~dp0..\.local\atelier-v2\runtime\python\python.exe"
if not exist "%AT_PY%" (
    echo Atelier private Python is missing. See v2\README.md to restore it.
    if "%~1"=="" pause
    exit /b 1
)
"%AT_PY%" -I -B -X utf8 "%~dp0atelier.py" start %*
set "AT_RC=%errorlevel%"
if not "%AT_RC%"=="0" if "%~1"=="" pause
exit /b %AT_RC%
