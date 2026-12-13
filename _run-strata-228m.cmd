@echo off
rem intern: startet den Strata-Server aus dem Merge-Tree Strata-228m (v0.2.28 + merge-228-l6b) mit der Config %1.
rem Gleiche Python-Umgebung wie der alte Server (Strata\.venv; serve\server.py des 0.2.28-Trees laeuft damit).
call "%~dp0settings.cmd"
set /p KEY=<"%~dp0api_key.txt"
cd /d "%~dp0Strata-228m\terminal"
"%~dp0Strata\.venv\Scripts\python.exe" serve\server.py --engine strata --config "%~1" --port %STRATA_PORT% --host %BIND_HOST% --api-key %KEY%
if errorlevel 1 pause
