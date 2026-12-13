@echo off
rem Qwen4-35B-A3B UD-Q4_K_XL: Merge-Engine q4_lite (Strata-228m, sm_120), Denkstufen, Vision, MTP.
rem Beendet vorher das laufende Modell (Stop-All). Aufruf: Desktop "Qwen 4 Q4_K_XL Start" oder Dashboard.
rem Vorbereitung (einmalig): Strata-228m\build-q4lite-sm120.bat (Engine), Strata-228m\prep-qwen4-win.sh (Trunk, Pack, MTP).
rem Loop (Recurrent Depth): fragt am Anfang nach den Durchlaeufen (1 = aus, 2, 3; nach 20 s automatisch 1).
rem   Ohne Frage: Start-Qwen4-Q4_K_XL.bat 1|2|3  (das Dashboard uebergibt 1).
rem   Loop 2/3: Strata-eigene Loop-Datei Qwen4-35B-A3B-Loop.safetensors (147 MB, wird bei Bedarf geladen),
rem   MTP aus, nur 1 Anfrage gleichzeitig, Anfragen ohne Thinking laufen weiter mit 1 Durchlauf.
call "%~dp0settings.cmd"
set "ENGINE=%~dp0Strata-228m\build-q4lite-sm120\strata.exe"
set "PREP=C:\StrataQ38FN-models\strata-data\models\qwen4-35b-a3b\prepared\UD-Q4_K_XL"
set "PACK=C:\StrataQ38FN-models\strata-data\packs\qwen4-35b-a3b-ud-q4_k_xl"
set "PY=%~dp0Strata\.venv\Scripts\python.exe"

if not exist "%ENGINE%" (
  echo Qwen4-Engine fehlt: %ENGINE%
  echo Erst Strata-228m\build-q4lite-sm120.bat ausfuehren.
  pause
  exit /b 1
)
for %%F in ("%PREP%\trunk40.gguf" "%PREP%\expert-profile-40x256.bin" "%PREP%\mtp-rt\dense.bin" "%PACK%\native_experts.txt") do (
  if not exist "%%~F" (
    echo Vorbereitete Datei fehlt: %%~F
    echo Erst Strata-228m\prep-qwen4-win.sh ausfuehren.
    pause
    exit /b 1
  )
)

set "LOOPS=%~1"
if "%LOOPS%"=="" (
  echo.
  echo   Qwen4 Q4_K_XL - Loop-Durchlaeufe der mittleren Layer:
  echo     1 = aus      normal: MTP an, 4 Anfragen parallel mit 262K, schnellste Variante
  echo     2 = Loop x2  denkt jedes Token zweimal: langsamer, genauer, weniger Thinking noetig
  echo     3 = Loop x3  noch langsamer, maximal gruendlich
  echo   Mit Loop: MTP aus, nur 1 Anfrage gleichzeitig.
  echo.
  choice /C 123 /T 20 /D 1 /M "  Durchlaeufe"
  set "LOOPS=1"
  if errorlevel 2 set "LOOPS=2"
  if errorlevel 3 set "LOOPS=3"
  if errorlevel 4 set "LOOPS=1"
)

set "CFG=strata-qwen4-ud-q4_k_xl.json"
set "LABEL=Qwen4 Q4_K_XL"
if "%LOOPS%"=="2" set "CFG=strata-qwen4-ud-q4_k_xl-loop.json"
if "%LOOPS%"=="3" set "CFG=strata-qwen4-ud-q4_k_xl-loop.json"
if not "%CFG%"=="strata-qwen4-ud-q4_k_xl.json" (
  "%PY%" "%~dp0_qwen4-loop-config.py" %LOOPS%
  if errorlevel 1 (
    echo Loop-Config konnte nicht erstellt werden.
    pause
    exit /b 1
  )
  set "LABEL=Qwen4 Q4_K_XL Loop x%LOOPS%"
)

call "%~dp0_start-model.cmd" %CFG% qwen4-35b-a3b-ud-q4_k_xl "%LABEL%" _run-strata-228m.cmd
exit /b
