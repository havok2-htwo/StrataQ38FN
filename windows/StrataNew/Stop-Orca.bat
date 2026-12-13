@echo off
rem Beendet nur die Uncensored-Instanz (alt: strata serve mit orca-iq4_xs.json; neu: 228m mit strata-orca-228m.json) samt Engine und Fassade
powershell -NoProfile -Command "Get-CimInstance Win32_Process | Where-Object { ($_.CommandLine -like '*orca-iq4_xs.json*' -or $_.CommandLine -like '*strata-orca-228m.json*') -and $_.Name -ne 'cmd.exe' -and $_.ProcessId -ne $PID } | ForEach-Object { taskkill /T /F /PID $_.ProcessId 2>$null | Out-Null }"
if /i not "%~1"=="quiet" (
  echo Strata Uncensored beendet.
  pause
)
