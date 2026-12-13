# Windows PC (1x RTX 5090): Qwen4-35B-A3B next to Qwen3.8 Flash-Next

Two models share port 8080 on this PC; only one runs at a time (VRAM).

| Model | Start | Stop |
| --- | --- | --- |
| Qwen3.8 Flash-Next UD-IQ4_XS v3.1 | `X:\dev\StrataNew\Start-v31.bat` (Strata 0.2.20 terminal, preset v31-5090) | `Stop-All.bat` |
| Qwen4-35B-A3B UD-Q4_K_XL | `Start-Qwen4-Q4_K_XL.bat` (merge-228 q4_lite engine, `_run-strata-228m.cmd`) | `Stop-All.bat` |

`Stop-All.bat` stops everything on 8080/8081: the old stack, the v31 preset (`strata launch --stop`), Orca and Qwen4.
Both start scripts call it first. Desktop: "Qwen 3.8 IQ4_XS Start", "Qwen 4 Q4_K_XL Start", "Qwen 4 Q4_K_XL Stop".
Dashboard (:8082) > Einstellungen > Strata-Server > Modell: switch buttons (G3 admin login), `dashboard/model_switch.py`;
the running model is read from `GET :8080/health`.

## Qwen4 from scratch

1. Strata tree: `git clone --branch v0.2.28 https://github.com/Niko1221/Strata.git Strata-228m`, then
   `git apply --binary linux/patches/v0.2.28-merge/v0.2.28..merge-228-l6b.diff` (ignored by git: `/Strata-*/`).
2. Build tools: `python -m venv Strata-228m\.buildtools` and `Strata-228m\.buildtools\Scripts\pip install cmake ninja`
   (needs VS 2022 + CUDA 12.8).
3. `windows\build-q4lite-sm120.bat` (engine, ~5 min) and `windows\build-vision.bat` (picture reader).
4. Model files from `unsloth/Qwen4-35B-A3B-GGUF`: `UD-Q4_K_XL/*`, `MTP/mtp-Qwen4-35B-A3B-Q8_0.gguf`, `mmproj-BF16.gguf`
   into `C:\StrataQ38FN-models\unsloth-Qwen4-35B-A3B-GGUF\`.
5. `bash windows/prep-qwen4-win.sh` (trunk view, pack, MTP runtime, expert profile; ~2 min).
6. Run config: copy `strata-configs\strata-qwen4-ud-q4_k_xl.json` to `Strata\` (the start script reads it there).

Measurements: [results/qwen4-q4xl-5090-20261207](results/qwen4-q4xl-5090-20261207/README.md).
