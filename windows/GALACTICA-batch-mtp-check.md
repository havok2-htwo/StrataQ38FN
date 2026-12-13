# Auftrag: Prefill-Kaskaden bei mehreren Agenten prüfen (Strata, Qwen3.8 Flash Next, 4×3090)

## Hintergrund

Auf dem Windows-Rechner (RTX 5090, Qwen4-35B-A3B, Strata-228m-Engine) haben wir am 2026-12-13 Folgendes gefunden:
Mehrere Coding-Agenten liefen auf einem Server mit mehreren Slots (`--batch N`). Ihre langen Gespräche (100K–250K Tokens)
wurden immer wieder komplett neu eingelesen, obwohl RAM-Cache und SSD-Stufe aktiv waren.

Ursache ist eine Regel in der Engine (`engine/src/program/generate.cpp`, im Teil der Batch-Slots, der Gespräche vor dem
Überschreiben parkt):

```cpp
if (use_mtp && !batch_mtp) {   // no draft K/V of its own: an image without it would not restore beside the drafter
    "... slot %d not parked before its overwrite (its %zu tokens have no per-slot draft K/V without --batch-mtp)"
    return;
}
```

Bedeutung: Läuft der Server mit mehreren Slots und MTP, aber ohne `--batch-mtp`, wird ein Slot **verworfen statt
geparkt**, sobald eine andere Anfrage ihn braucht. Das passiert schon bei einer kurzen Nebenanfrage (Titel,
Zusammenfassung, Sub-Agent). Das Gespräch erreicht dann weder den RAM-Cache noch die SSD-Stufe. Kommt der Agent zurück,
wird es komplett neu eingelesen (bei 200K Tokens rund 50–70 s). Auf dem 5090 kam das 12-mal in etwa 15 Minuten vor.

## Was du prüfen sollst

1. **Kommt das Problem hier vor?** Zähle die Meldung im Engine-Log der letzten Tage, z. B.:

   ```sh
   journalctl --user -u strata --since "-48h" | grep -c "no per-slot draft K/V without --batch-mtp"
   # oder im Log-File der Engine:
   grep -c "no per-slot draft K/V without --batch-mtp" <engine-log>
   ```

   Zeige außerdem ein paar dieser Zeilen mit der Token-Zahl. Eine Zahl über 0 heißt: betroffen.

2. **Wie läuft der Server?** Lies aus der Zeile „engine started“ bzw. der Run-Config ab:
   - `--batch` / `--slots` / `--parallel` und den Wert,
   - `--mtp`, `--spec`,
   - ob `--batch-mtp` oder `STRATA_BATCH_MTP` gesetzt ist,
   - `--batch-groups` und ob ein Layer-Split über mehrere GPUs läuft,
   - ob beim Start eine Zeile `WARNING: --batch-mtp is off: ...` erscheint (mit Begründung).

3. **Wie oft wird wirklich neu eingelesen?** Suche die Zeilen `prompt N tokens = R reused + X read`. Zähle die, bei denen
   `X` groß ist (z. B. > 8000), obwohl dasselbe Gespräch kurz vorher schon lief.

## Wie wir es auf dem 5090 behoben haben

- **`STRATA_BATCH_MTP=1` als Umgebungsvariable** in die Run-Config (`"env"`). Das Argument `--batch-mtp` selbst hat der
  Python-Server für Qwen4 aus der Argumentliste gefiltert (er lässt nur bekannte Optionen durch). Die Engine liest die
  Variable genauso wie das Argument. Prüfe, ob das bei Flash Next auch so ist; sonst geht das Argument.
- Startmeldung danach: `--batch-mtp: 4 slot drafters on CUDA0 (44 MiB of private K/V state and buffers each, ...)`.
- Kosten bei uns: 44 MiB VRAM pro Slot; der Experten-Cache hat 112 von 10.240 Plätzen abgegeben.
- Zusätzlich `STRATA_CONV_TIER_WARM=1`: Die SSD-Stufe behält ihre Dateien über einen Neustart. Achtung: Ihr Fingerabdruck
  enthält alle `STRATA_*`-Variablen außer `STRATA_CONV_TIER_*`. Wer eine Variable ändert, macht die alten Dateien
  ungültig.

## Besonderheit beim Layer-Split (4×3090) – bitte genau prüfen

Laut Engine-Code wird `--batch-mtp` mit einem Layer-Split **automatisch wieder abgeschaltet**, wenn die Slots in Gruppen
gepipelined laufen (das ist auf einem Split der Standard). Die Warnung lautet dann etwa:

> `--batch-mtp is off: a layer split with --batch pipelines the slots in groups by default and the pipelined groups run no
> slot drafts (... 25-30% faster than the serial MTP windows); --batch-groups 1 or STRATA_BATCH_MTP_SERIAL=1 keeps
> --batch-mtp with serial windows`

In dem Fall bleiben die Slots unparkbar. Möglichkeiten, die du **messen** sollst, bevor wir etwas umstellen:

| Variante | Parken | Erwartung |
|---|---|---|
| wie jetzt (gepipelinte Gruppen, kein Slot-MTP) | nein | schnellster Durchsatz bei Dauerlast, aber Prefill-Kaskaden bei Agenten |
| `STRATA_BATCH_MTP=1` + `STRATA_BATCH_MTP_SERIAL=1` (oder `--batch-groups 1`) | ja | laut Engine bis 25–30 % weniger Durchsatz bei vielen gleichzeitigen Streams |
| `STRATA_BATCH_MTP=1` + `STRATA_PIPED_MTP=1` (opt-in: MTP in den gepipelinten Gruppen, ein Slot pro Gruppe) | ja | nur sinnvoll, wenn Slots = Gruppen; vorher im Code bzw. in der Doku nachsehen |
| MTP ganz aus | ja | weniger Tempo pro Anfrage, aber nichts wird verworfen |

Für Agenten-Betrieb wiegt eine Kaskade (50–70 s Neueinlesen) meist schwerer als 25 % Durchsatz. Bitte trotzdem messen:
Durchsatz bei 4 und 8 gleichzeitigen Anfragen, und wie oft in einer Stunde Agenten-Last neu eingelesen wird.

## Zweiter Fund: Verdrängungen bei knappem RAM landen nicht auf der SSD

Auf dem 5090 kamen nach dem `batch-mtp`-Fix keine Verwerfungen mehr. Trotzdem wurden ganze Kontexte neu gelesen
(`= 0 reused + 150000–215000 read`, 50–75 s), und die SSD-Stufe meldete `spills=0`. Ursache in `generate.cpp`: Nur die
Verdrängungen, mit denen der Cache Platz in seinem **eigenen Budget** (`--conversation-cache-mib`) schafft, werden mit
`STRATA_CONV_TIER_DIR` auf die SSD geschrieben. Verdrängt dagegen die **physische RAM-Prüfung**
(Log: `evicted 1 parked conversation to admit this snapshot (… MiB plus … MiB floor)`), wird das Gespräch einfach
gelöscht. Sobald der freie RAM die Grenze ist und nicht das Cache-Budget, ist fast jede Verdrängung von dieser Art.

Prüfen:

```sh
grep -c "to admit this snapshot" <server-log>             # Verdrängungen durch die RAM-Prüfung
grep "conversation tier:" <server-log> | tail -3          # spills=, drops_ram= in den Statistikzeilen
```

Viele `to admit this snapshot`-Zeilen und kaum `spills` bedeuten: Es trifft euch auch.

Unser Patch: `windows/patches/conv-tier-ram-spill.diff` (gegen den merge-228-Baum). Ein Helfer `evict_oldest_ram()`
ersetzt an den vier Stellen der RAM-Prüfung `conversations.evict_oldest()`. Er verdrängt mit `spill=true`,
wartet auf den Schreib-Thread (`tier->drain()`, etwa 1 s für 2,7 GiB auf NVMe) und gibt den Heap frei, damit
`MemAvailable` danach stimmt. Abschalten mit `STRATA_CONV_TIER_RAM_SPILL=0`.

Dritter Teil desselben Patches: Auch das **Zurückladen** von der SSD scheiterte am RAM („`N tokens not restored (session file:
not enough RAM to read it …)`“ – bei uns 12-mal in 30 Minuten, rund 750K Tokens / 250 s Neueinlesen). Jetzt schreibt die Engine
vor dem Laden bei Bedarf die ältesten RAM-Gespräche auf die SSD (mit `evict_for_ram`-Schutz gegen Leerräumen ohne Wirkung), und die
zu ladende Datei wird dabei per `ConversationTier::hold()/release()` gegen Sweep/Supersede des Schreib-Threads gepinnt. Treffer, die
noch in der Schreibwarteschlange liegen, lösen kein Verdrängen aus. Prüfen: `grep -c "tokens not restored" <server-log>`. Achtung: Der Fingerprint der SSD-Dateien
enthält die Binärdatei, deshalb passen nach dem Neubau die alten Dateien nicht mehr, und jeder Agent liest einmal neu ein.

## Dritte Aufgabe: Windows-Sync freimachen (nur mit Zustimmung des Besitzers)

Der Windows-Rechner kann `origin/main` seit dem 23.11. nicht mehr auschecken. Zwei Dateien haben einen unter Windows
reservierten Namen (`AUX` ist ein Gerätename wie `CON` und `NUL`):

```
linux/results/fixedcost/review-fix/aux.engine.log
linux/results/fixedcost/review-fix/aux.out
```

Vorschlag: `git mv` auf `aux_.engine.log` bzw. `aux_.out`, Verweise darauf (falls es welche gibt, `grep -rn "aux\.engine\|aux\.out"`)
anpassen, committen, pushen. Prüfe vorher, ob noch andere Pfade mit reservierten Namen (`con`, `prn`, `nul`, `com1`–`com9`,
`lpt1`–`lpt9`, mit beliebiger Endung) im Baum liegen:

```sh
git ls-tree -r --name-only HEAD | grep -i -E '(^|/)(aux|con|prn|nul|com[0-9]|lpt[0-9])(\.|/|$)'
```

Danach kann der Windows-Rechner seinen Branch `windows-5090` auf `origin/main` bringen.

## Was du zurückmelden sollst

- Anzahl der Meldungen „not parked before its overwrite“ der letzten 24–48 h und ein paar Beispielzeilen.
- Zum SSD-Fund: Zahl der `to admit this snapshot`-Zeilen und die letzte `spills=`/`drops_ram=`-Statistik.
- Die relevanten Startoptionen (Punkt 2) und ob eine `--batch-mtp is off`-Warnung kommt.
- Deine Empfehlung mit Messwerten. Nichts am laufenden Server ändern oder neu starten, bevor der Besitzer zugestimmt hat.
