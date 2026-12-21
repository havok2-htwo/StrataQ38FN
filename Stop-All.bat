@echo off
rem Beendet Strata (Engine + Server) und die vLLM-Fassade - auch die Qwen3.8-v3.1-Instanz (Preset v31-5090,
rem X:\dev\StrataNew) und die Uncensored-Instanz (Orca), die alle auf Port 8080 laufen.
call "%~dp0settings.cmd"
set "STRATA_NEW=X:\dev\StrataNew"
if exist "%STRATA_NEW%\terminal\current\bin\strata.cmd" call "%STRATA_NEW%\terminal\current\bin\strata.cmd" launch --stop --preset "v31-5090" >nul 2>&1
if exist "%STRATA_NEW%\Stop-Orca.bat" call "%STRATA_NEW%\Stop-Orca.bat" quiet
powershell -NoProfile -Command "foreach($p in %STRATA_PORT%,%FACADE_PORT%){ Get-NetTCPConnection -LocalPort $p -State Listen -ErrorAction SilentlyContinue | ForEach-Object { Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue } }; Get-Process strata,strata-vision,strata-nemochonk-ncx,strata-nemochonk -ErrorAction SilentlyContinue | Stop-Process -Force"
if /i not "%~1"=="quiet" (
  echo Strata und vLLM-Fassade beendet.
  timeout /t 3 >nul
) else (
  timeout /t 3 >nul
)
