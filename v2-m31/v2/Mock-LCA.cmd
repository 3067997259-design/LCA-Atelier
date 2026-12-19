@echo off
setlocal
"%~dp0..\.local\atelier-v2\runtime\python\python.exe" -I -B -X utf8 "%~dp0lca_sim.py" serve --port 19149 %*
