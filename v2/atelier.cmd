@echo off
setlocal DisableDelayedExpansion
set "AT_PY=%~dp0..\.local\atelier-v2\runtime\python\python.exe"
if not exist "%AT_PY%" (
    echo Atelier private Python is missing. See v2\README.md to restore it.
    rem See the recovery guide.
    exit /b 1
)
"%AT_PY%" -I -B -X utf8 "%~dp0atelier.py" %*
set "AT_RC=%errorlevel%"
rem Keep the CLI non-interactive.
exit /b %AT_RC%
