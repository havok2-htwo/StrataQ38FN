@echo off
rem Unsloth UD-IQ4_XS (~4 bit): Allround, Deutsch, 130-165 tok/s, 128K Kontext
rem Startet zusaetzlich SearXNG (Port 8888) und Open WebUI (Port 3000), falls sie nicht schon laufen.
call "%~dp0settings.cmd"

call :start_once 8888 "SearXNG (Port 8888)" "X:\dev\SearXNG\Start-SearXNG.bat"
call :start_once 3000 "Open WebUI (Port 3000)" "X:\dev\OpenWebUI\Start-OpenWebUI.bat"

call "%~dp0_start-model.cmd" strata-unsloth-ud-iq4_xs.json qwen3.8-flash-next-unsloth-ud-iq4_xs "UD-IQ4_XS"
exit /b

:listening
powershell -NoProfile -Command "if (Get-NetTCPConnection -LocalPort %1 -State Listen -ErrorAction SilentlyContinue) { exit 0 } else { exit 1 }"
exit /b %errorlevel%

:start_once
rem ohne ( )-Block, weil die Namen selbst Klammern enthalten
call :listening %1
if not errorlevel 1 goto :already_running
echo Starte %~2 ...
start "%~2" /min cmd /c ""%~3""
exit /b
:already_running
echo %~2 laeuft bereits.
exit /b
