@echo off
setlocal DisableDelayedExpansion
call "%~dp0Demo.cmd" reset-demo %*
set "AT_RC=%errorlevel%"
if "%~1"=="" pause
exit /b %AT_RC%
