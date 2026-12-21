@echo off
setlocal DisableDelayedExpansion
for %%D in ("%~dp0..\data\demo") do set "ATELIER_V2_HOME=%%~fD"
set "ATELIER_V2_PORT=19241"
set "ATELIER_TEST_CA="
set "ATELIER_TEST_SLOW_MS="
set "AT_PY=%~dp0..\.local\atelier-v2\runtime\python\python.exe"
if not exist "%AT_PY%" (
    echo Atelier private Python is missing. See v2\README.md to restore it.
    rem See the recovery guide.
    exit /b 1
)
"%AT_PY%" -I -B -X utf8 "%~dp0atelier.py" diagnose %*
set "AT_RC=%errorlevel%"
if not "%AT_RC%"=="0" if "%~1"=="" pause
exit /b %AT_RC%
