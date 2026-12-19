@echo off
setlocal
set "ATELIER_V2_HOME=D:\LCA-Atelier\v2-m31\data\wv04b-r3-1219"
set "ATELIER_V2_PORT=19185"
"D:\LCA-Atelier\v2-m31\.local\atelier-v2\runtime\python\python.exe" -I -B -X utf8 "D:\LCA-Atelier\v2-m31\v2\atelier.py" start
endlocal
