@echo off
title Strata v3.1 (Qwen3.8 IQ4_XS, 228m-Engine, LAN :8080)
rem Qwen3.8-Flash-Next UD-IQ4_XS v31 auf der eigenen 228m-Engine (X:\dev\StrataQ38FN\Strata-228m\build-flashnext-sm120)
rem statt der offiziellen 0.1.66: gleiche Args wie das Preset v31-5090, dazu RAM-Cache 12 GiB und die SSD-Stufe
rem (STRATA_CONV_TIER_*: max. 128 GB, 512 GB/Tag). Config: X:\dev\StrataQ38FN\Strata\strata-v31-228m.json
rem Alter Starter (Preset v31-5090, Engine 0.1.66): Start-v31.bat.bak-20261213
call "X:\dev\StrataQ38FN\_start-model.cmd" strata-v31-228m.json qwen3.8-flash-next-unsloth-ud-iq4_xs-v31 "Qwen3.8 v3.1" _run-strata-228m.cmd
exit /b
