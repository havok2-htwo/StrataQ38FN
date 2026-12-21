# NemoChonk (ncx) auf Strata v0.2.36.1: Patch-Serie

Branch `nemochonk-strataq38` im Worktree `X:\dev\StrataQ38FN\Strata-236`, exportiert mit
`git format-patch v0.2.36.1..nemochonk-strataq38` (ein Patch pro Commit, in dieser Reihenfolge anwenden).

| # | Commit | Inhalt | Schalter (Default) |
|---|---|---|---|
| 0001 | 3702cff71 | serve: `STRATA_NEMOCHONK_FORCE_GREEDY=1` decodiert jeden NemoChonk-Request greedy | Server-Env, aus |
| 0002 | c3027b807 | serve: STRATA_DELTA aus 228m (Snapshot + `strata_delta`-Requests, 409 bei unbekannter Basis) + Tests | Server-Env `STRATA_DELTA=1`, `STRATA_DELTA_MIB` |
| 0003 | 3b8fa322e | ncx: RAM-Parking mit den 228m-Budgetregeln (RAM/Commit-Floor, 3 Checkpoints pro Park, Supersede) | `--conversation-cache-mib/-slots/-min-tokens/-min-free-mib`, `NCX_PARK_*` |
| 0004 | 6a03174b1 | ncx: Boundary-Checkpoints (Header vor `[MODEL_SETTINGS]`/erstem `[INST]`, Turn-Ende): Geschwister/Regenerate | `--boundary-ckpts 1`, `NCX_BOUNDARY_*` |
| 0005 | 1b2c966c4 | ncx: SSD-Tier fuer Konversationszustaende (+ `ncx_convtier_test`) | `NCX_CONV_TIER_DIR` (aus wenn leer), `NCX_CONV_TIER_*` |
| 0006 | e11e95c6b | ncx: MTP bleibt nach Sampling-/Bild-Turns aktuell; exaktes spekulatives Sampling (+ `ncx_sample_test`) | `--spec-sampled 1`, `NCX_MTP_IMG`, `NCX_MTP_UPKEEP`, `NCX_SAMPLE_FAST` |
| 0007 | 5356442e2 | ncx Review-Fixes: Supersede ignoriert gepinnte Header-Checkpoints; Tier-Zustand darf keinen Checkpoint > saved_len haben | - |

Geprueft (2026-12-21): `git am` der 7 Patches auf einem frischen `v0.2.36.1`-Worktree ergibt exakt denselben Tree
wie der Branch (Tree-Hash `a637d9ce42e8`).

## Anwenden auf einem frischen v0.2.36.1-Worktree

```bat
cd /d X:\dev\StrataQ38FN\Strata-228m
git worktree add -b nemochonk-strataq38 ..\Strata-236 v0.2.36.1
cd ..\Strata-236
git am ..\windows\patches\nemochonk\*.patch
rem Python-Umgebung fuer den Server (requirements der 0.2.36):
py -3.12 -m venv .venv && .venv\Scripts\pip install -r terminal\requirements.txt
```

(`git am` braucht eine Identitaet: `git -c user.name=... -c user.email=... am ...`. Ohne Commits geht auch
`git apply ..\windows\patches\nemochonk\0001-*.patch` usw. der Reihe nach.)

## Bauen

Server vorher stoppen (`X:\dev\StrataQ38FN\Stop-All.bat`), sonst schlaegt die Kopie nach `strata-nemochonk-ncx.exe` fehl.

```bat
X:\dev\StrataQ38FN\windows\build-nemochonk-sm120.bat
```

- Ninja, CUDA 12.8, `CMAKE_CUDA_ARCHITECTURES=120a` (plain 120 schaltet die Blackwell-MXFP4-Expertenkernel ab).
- Ausgabe `Strata-236\build-nemochonk-sm120\`; am Ende `ncx.exe` -> `strata-nemochonk-ncx.exe`
  (serve erkennt NemoChonk am Dateinamen `strata-nemochonk*`).
- Targets: `ncx strata-nemochonk ncx_vision_test ncx_cpu_expert_test ncx_convtier_test ncx_sample_test`.
- Dauer: 2-15 min. Letzter Lauf: 55/55 Schritte, `BUILD_DONE`.

## Tests

```bat
cd /d X:\dev\StrataQ38FN\Strata-236\build-nemochonk-sm120
ncx_convtier_test.exe            & rem 91 passed
ncx_sample_test.exe 200000       & rem 156 passed
cd ..\terminal
..\.venv\Scripts\python.exe -m unittest serve.test_strata_delta serve.test_strata_delta_snapshot serve.test_conv_cache_ncx_log
rem 20 tests OK
```

Live-Test (Server laeuft): `python X:\dev\StrataQ38FN\windows\nemochonk_conv_test.py alternate|siblings|regenerate|image|delta|restart|tier`.

## Starten

Siehe `X:\dev\StrataQ38FN\windows\results\nemochonk-ultra-5090-20261221\README.md` (Abschnitt "Start").
Run-Config: `X:\dev\StrataQ38FN\Strata\strata-nemochonk-ultra.json` + `.env` (Kopie in `strata-configs\`).

## Hinweise

- Jeder Rebuild macht vorhandene SSD-Tier-Dateien unbrauchbar (die Exe gehoert zur Identitaet); sie zaehlen
  weiter zum Cap, werden bei Platzmangel zuerst geloescht und laufen nach 168 h ab. `NCX_CONV_TIER_IDENT_EXE=0`
  haelt sie ueber Rebuilds (riskanter).
- `--spec-sampled 1` (Default) aendert bei gleichem Seed den gesampelten Text (die Verteilung bleibt exakt);
  `--spec-sampled 0` stellt das alte Verhalten her.
