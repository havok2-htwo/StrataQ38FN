@echo off
title Strata Uncensored (Orca IQ4_XS, 228m-Engine, LAN :8080)
rem Qwen3.8-Flash-Next Uncensored (orcarouter IQ4_XS) auf der eigenen 228m-Engine (build-flashnext-sm120) statt 0.1.66:
rem gleiche Args wie orca-iq4_xs.json, dazu RAM-Cache 12 GiB und die SSD-Stufe (max. 128 GB, 512 GB/Tag).
rem Config: X:\dev\StrataQ38FN\Strata\strata-orca-228m.json   Alter Starter: Start-Orca.bat.bak-20261213
call "X:\dev\StrataQ38FN\_start-model.cmd" strata-orca-228m.json qwen3.8-flash-next-iq4_xs_uncensored "Strata Uncensored" _run-strata-228m.cmd
exit /b
