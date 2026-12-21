@echo off
setlocal DisableDelayedExpansion
set "CLIENT_PY=%~dp0..\.local\atelier-v2\runtime\python\python.exe"
if not exist "%CLIENT_PY%" (
  echo Atelier Python runtime missing. See "%~dp0README.md" for recovery. 1>&2
  if "%~1"=="" pause
  exit /b 3
)
"%CLIENT_PY%" -I -B -X utf8 "%~dp0render.py" %*
exit /b %ERRORLEVEL%
