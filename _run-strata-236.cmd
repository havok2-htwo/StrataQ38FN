@echo off
rem intern: startet den Strata-Server aus dem 0.2.36.1-Tree (Strata-236, NemoChonk) mit der Config %1.
rem Eigene Python-Umgebung Strata-236\.venv (requirements.txt von 0.2.36).
rem Server-Schalter (z.B. STRATA_DELTA, STRATA_NEMOCHONK_FORCE_GREEDY): Datei <config>.env neben der Config, Zeilen NAME=WERT.
call "%~dp0settings.cmd"
set /p KEY=<"%~dp0api_key.txt"
if exist "%~dpn1.env" for /f "usebackq eol=# tokens=1,* delims==" %%A in ("%~dpn1.env") do set "%%A=%%B"
cd /d "%~dp0Strata-236\terminal"
"%~dp0Strata-236\.venv\Scripts\python.exe" serve\server.py --engine strata --config "%~1" --port %STRATA_PORT% --host %BIND_HOST% --api-key %KEY%
if errorlevel 1 pause
