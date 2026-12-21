@echo off
rem Mistral 5 Nano NemoChonk-Nano-95B-A7B, Strata-Pack "Ultra" (MXFP4-Experten verlustfrei) auf Strata 0.2.36.1 (ncx-Engine).
rem Beendet vorher das laufende Modell (Stop-All). Aufruf: Desktop oder Dashboard (Einstellungen > Strata-Server > Modell).
rem Vorbereitung (einmalig): windows\build-nemochonk-sm120.bat (Engine, Tree Strata-236 + windows\patches\nemochonk),
rem   Packs Ultra/DMTP5/Vision + tokenizer\ in C:\StrataQ38FN-models\NemoChonk-Nano-95B-A7B-Strata\.
rem Standard: Vision-Encoder auf der GPU + MTP erzwungen (Bild 1024x768 ~1.7 s, Text ~13 % langsamer), Config
rem   Strata\strata-nemochonk-ultra-gpuvision.json. Argument "cpu": Vision auf der CPU (Text schneller, grosses Bild ~23 s),
rem   Config Strata\strata-nemochonk-ultra.json. Server-Schalter (STRATA_DELTA, BIND_HOST, ...): gleichnamige .env
call "%~dp0settings.cmd"
set "ENGINE=%~dp0Strata-236\build-nemochonk-sm120\strata-nemochonk-ncx.exe"
set "PACKS=C:\StrataQ38FN-models\NemoChonk-Nano-95B-A7B-Strata"

if not exist "%ENGINE%" (
  echo NemoChonk-Engine fehlt: %ENGINE%
  echo Erst windows\build-nemochonk-sm120.bat ausfuehren.
  pause
  exit /b 1
)
for %%F in ("%PACKS%\NemoChonk-Nano-95B-A7B-Ultra.strata" "%PACKS%\NemoChonk-Nano-95B-A7B-DMTP5.strata" "%PACKS%\NemoChonk-Nano-95B-A7B-Vision.strata" "%PACKS%\tokenizer\tekken.json") do (
  if not exist "%%~F" (
    echo Modelldatei fehlt: %%~F
    pause
    exit /b 1
  )
)

set "CFG=strata-nemochonk-ultra-gpuvision.json"
set "SHOW=NemoChonk 95B Ultra (GPU-Vision)"
if /i "%~1"=="cpu" (
  set "CFG=strata-nemochonk-ultra.json"
  set "SHOW=NemoChonk 95B Ultra (CPU-Vision)"
)
call "%~dp0_start-model.cmd" %CFG% nemochonk-ultra "%SHOW%" _run-strata-236.cmd
