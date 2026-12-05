#!/usr/bin/env python3
"""w200k_summary.py - the summary of the w200k window (window-w200k.sh, README-w200k.md): ONE arm PROD (production's exe +
config on 8091) at ~200,000 prompt tokens.  Pure measurement: a table with n, p50, min and max per metric (German labels),
the memory after the cold reads, and the global sanity (MMQ 48 of 48, one engine start / no restart, no CUDA error).  No
pass/fail decision on the numbers.
  summary --dir <window dir> [--arm PROD]   -> stdout (the window writes it to summary.md)
  --self-test                               synthetic arm dir -> table + sanity lines (no network)
Reads <dir>/<arm>/w200k.json (w200k_bench.py), engine.log, server.out, gate.json, arm.json, rss.txt.
"""
import argparse, json, re, statistics, sys, tempfile
from pathlib import Path

MMQ_RE = re.compile(r"reads resident experts in place.*?: (\d+) of (\d+) layers")
RESTART_RE = re.compile(r"the engine had stopped|the engine did not start|the server ended the engine")


def num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def stats(v):
    v = [x for x in v if num(x)]
    return (len(v), statistics.median(v), min(v), max(v)) if v else (0, None, None, None)


def fmt(x, d):
    if x is None:
        return "–"
    return f"{x:,.{d}f}".replace(",", " ")


def row(rows, sec, label, vals, d=1, unit=""):
    n, p, lo, hi = stats(vals)
    rows.append((sec, label + (f" ({unit})" if unit else ""), n, fmt(p, d), fmt(lo, d), fmt(hi, d)))


def g(x, *path):
    for k in path:
        if not isinstance(x, dict):
            return None
        x = x.get(k)
    return x


def rate(n, ms):
    return n * 1000.0 / ms if num(n) and num(ms) and ms > 0 else None


def ok(r, step):
    """a step counts in its medians when its observed path is the wanted one (or unknown: HTTP numbers kept, no engine
    line); a result without the field (older JSON) counts"""
    x = g(r, step) or {}
    return x.get("path_ok", True) is not False


def table(res):
    R = res.get("reps") or []
    rows = []
    S = "(1) Kaltes Lesen"
    Rc = [r for r in R if ok(r, "cold")]
    row(rows, S, "Prompt-Tokens", [g(r, "cold", "prompt_tokens") for r in Rc], 0)
    row(rows, S, "TTFT", [g(r, "cold", "ttft_s") for r in Rc], 2, "s")
    row(rows, S, "Engine-Leserate", [rate(g(r, "cold", "prompt_line", "read"), g(r, "cold", "prompt_line", "read_ms")) for r in Rc], 0, "tok/s")
    row(rows, S, "Engine-Lesezeit", [(g(r, "cold", "prompt_line", "read_ms") or 0) / 1000.0 if g(r, "cold", "prompt_line") else None for r in Rc], 2, "s")
    row(rows, S, "Wall (HTTP, inkl. 1 Token)", [g(r, "cold", "wall_s") for r in Rc], 2, "s")
    pk = [p for r in Rc for p in (g(r, "cold", "parks") or [])]
    row(rows, S, "Paralleles Parken der Vorgänger-Unterhaltung: capture_ms (INFO)", [p.get("capture_ms") for p in pk], 1, "ms")
    row(rows, S, "Paralleles Parken: wait_ms (INFO)", [p.get("wait_ms") for p in pk], 1, "ms")
    S = "(2) Decode bei 200K"
    row(rows, S, "Erzeugte Tokens", [g(r, "decode", "completion_tokens") for r in R if ok(r, "decode")], 0)
    row(rows, S, "Engine-Decode", [rate(g(r, "decode", "prompt_line", "gen"), g(r, "decode", "prompt_line", "gen_ms")) for r in R if ok(r, "decode")], 1, "tok/s")
    row(rows, S, "Client-Decode (1. bis letzter Text)", [g(r, "decode", "client_tps") for r in R if ok(r, "decode")], 1, "tok/s")
    row(rows, S, "MTP-Akzeptanz", [100.0 * g(r, "decode", "prompt_line", "dr_acc") / g(r, "decode", "prompt_line", "dr_all")
                                   if (g(r, "decode", "prompt_line", "dr_all") or 0) > 0 else None for r in R if ok(r, "decode")], 1, "%")
    row(rows, S, "TTFT (Prompt wiederverwendet)", [g(r, "decode", "ttft_s") for r in R if ok(r, "decode")], 2, "s")
    S = "(3) Warmer Folgeturn (+~200 Tokens)"
    Rw = [r for r in R if ok(r, "warm")]
    row(rows, S, "TTFT", [g(r, "warm", "ttft_s") for r in Rw], 3, "s")
    row(rows, S, "Engine wiederverwendet", [g(r, "warm", "prompt_line", "reused") for r in Rw], 0, "Tokens")
    row(rows, S, "Engine gelesen", [g(r, "warm", "prompt_line", "read") for r in Rw], 0, "Tokens")
    row(rows, S, "Engine-Lesezeit", [g(r, "warm", "prompt_line", "read_ms") for r in Rw], 0, "ms")
    S = "(4) Rückkehr nach ~2K-Fremdanfrage"
    row(rows, S, "TTFT Fremdanfrage", [g(r, "foreign", "ttft_s") for r in R], 3, "s")
    paths = sorted({g(r, "back", "path") or g(r, "back", "source") or "?" for r in R if g(r, "back")})
    for pth in paths:      # (each observed path its own rows: a re-read or a cold return is not mixed with a restore)
        Rb = [r for r in R if g(r, "back") and (g(r, "back", "path") or g(r, "back", "source") or "?") == pth]
        row(rows, S, f"TTFT Rückkehr [{pth}]", [g(r, "back", "ttft_s") for r in Rb], 3, "s")
        row(rows, S, f"Engine gelesen [{pth}]", [g(r, "back", "prompt_line", "read") for r in Rb], 0, "Tokens")
        row(rows, S, f"Engine-Prompt-Zeit inkl. Wiederherstellung [{pth}]", [g(r, "back", "prompt_line", "read_ms") for r in Rb], 0, "ms")
        cache = [x for r in Rb for x in (g(r, "back", "lines") or []) if x.get("kind") == "cache"]
        gbk = [x for r in Rb for x in (g(r, "back", "lines") or []) if x.get("kind") == "gb"]
        if cache:
            row(rows, S, f"Cache-Wiederherstellung [{pth}]", [x.get("ms") for x in cache], 1, "ms")
        if gbk:
            row(rows, S, f"Slot-Rückgabe [{pth}]", [x.get("total_ms") for x in gbk], 1, "ms")
    S = "(5) Slot-Rückgabe 200K (all it holds)"
    G = [r.get("gb") for r in R if isinstance(r.get("gb"), dict) and r["gb"].get("valid")]
    row(rows, S, "Tokens", [x.get("tokens") for x in G], 0)
    row(rows, S, "Gesamt", [x.get("total_ms") for x in G], 1, "ms")
    row(rows, S, "copy_ms", [x.get("copy_ms") for x in G], 1, "ms")
    C = [c for c in res.get("conc") or [] if not c.get("flags")]
    S = "(6) Zwei 200K-Gespräche parallel"
    row(rows, S, "Pro Strom im Überlappungsfenster (beide senden Text)", [x for c in C for x in (c.get("tps_in_overlap") or [])], 1, "tok/s")
    row(rows, S, "Gesamt im Überlappungsfenster", [c.get("agg_overlap_tps") for c in C], 1, "tok/s")
    row(rows, S, "Überlappung (beide senden Text)", [c.get("overlap_s") for c in C], 2, "s")
    row(rows, S, "Engine pro Slot, token-gewichtet (Lanes-Zeilen mit 2 Slots)", [sl.get("tps") for c in C for sl in g(c, "lanes", "slots") or []], 1, "tok/s")
    row(rows, S, "Engine Lanes-Zeit mit 2 Slots", [g(c, "lanes", "both_ms") for c in C], 0, "ms")
    row(rows, S, "Pro Strom ganze Lebensdauer (INFO)", [x for c in C for x in (c.get("life_tps") or [])], 1, "tok/s")
    row(rows, S, "Gesamt über die ganze Spanne (INFO)", [c.get("agg_span_tps") for c in C], 1, "tok/s")
    row(rows, S, "Warten auf usage/DONE nach letztem Text (INFO)", [x for c in C for x in (c.get("done_wait_s") or [])], 2, "s")
    row(rows, S, "Abstand der ersten Tokens", [c.get("first_text_gap_s") for c in C], 2, "s")
    row(rows, S, "Aufnahme gelesen (Admission read)", [g(s_, "prompt_line", "read") for c in C for s_ in c.get("streams") or []], 0, "Tokens")
    # steps on another path than wanted: listed under the OBSERVED path, outside the medians above
    S = "Abweichender Pfad (nicht im Median)"
    for step, lab, key in (("cold", "(1) Kaltlesen", "ttft_s"), ("warm", "(3) Folgeturn", "ttft_s"), ("decode", "(2) Decode", "ttft_s")):
        dev = {}
        for r in R:
            if g(r, step) and not ok(r, step):
                dev.setdefault(g(r, step, "path"), []).append(r)
        for pth, rr in sorted(dev.items()):
            row(rows, S, f"{lab} beobachtet '{pth}' (gewollt '{g(rr[0], step, 'path_want')}'): TTFT", [g(r, step, key) for r in rr], 3, "s")
            row(rows, S, f"{lab} beobachtet '{pth}': Engine gelesen", [g(r, step, "prompt_line", "read") for r in rr], 0, "Tokens")
    F = [c for c in res.get("conc") or [] if c.get("flags")]
    if F:
        row(rows, S, "(6) markierte Läufe: Gesamt im Überlappungsfenster", [c.get("agg_overlap_tps") for c in F], 1, "tok/s")
    return rows


def mem_rows(res):
    R = res.get("reps") or []
    rows, M = [], [r.get("mem") or {} for r in R]
    gpus = sorted({x["gpu"] for m in M for x in m.get("gpus") or []})
    for i in gpus:
        v = [x["used_mib"] for m in M for x in m.get("gpus") or [] if x["gpu"] == i]
        tot = [x["total_mib"] for m in M for x in m.get("gpus") or [] if x["gpu"] == i]
        row(rows, "Speicher nach Kaltlesen", f"VRAM GPU{i} belegt (von {max(tot) if tot else '?'} MiB)", v, 0, "MiB")
    row(rows, "Speicher nach Kaltlesen", "Host MemAvailable", [g(m, "host", "MemAvailable") for m in M], 1, "GiB")
    row(rows, "Speicher nach Kaltlesen", "Host Cached (Page-Cache inkl. GGUF)", [g(m, "host", "Cached") for m in M], 1, "GiB")
    for k, lab in (("VmRSS", "Engine RSS"), ("RssAnon", "Engine RSS anon"), ("RssFile", "Engine RSS file (GGUF-Seiten)"),
                   ("RssShmem", "Engine RSS shmem"), ("VmHWM", "Engine RSS-Spitze (VmHWM)")):
        row(rows, "Speicher nach Kaltlesen", lab, [sum(e.get(k) or 0 for e in m.get("engine") or []) if m.get("engine") else None for m in M], 1, "GiB")
    row(rows, "Speicher nach Kaltlesen", "Testserver-cgroup memory.current", [g(m, "cgroup", "memory.current") for m in M], 1, "GiB")
    row(rows, "Speicher nach Kaltlesen", "Testserver-cgroup memory.peak", [g(m, "cgroup", "memory.peak") for m in M], 1, "GiB")
    return rows


def md(rows):
    out = ["| Messung | Metrik | n | p50 | min | max |", "|---|---|---:|---:|---:|---:|"]
    last = None
    for sec, lab, n, p, lo, hi in rows:
        out.append(f"| {sec if sec != last else ''} | {lab} | {n} | {p} | {lo} | {hi} |")
        last = sec
    return "\n".join(out)


def sanity(adir, res):
    """the global sanity (no decision on the numbers): MMQ 48 of 48, one engine start / no restart line, no CUDA error"""
    e = adir / "engine.log"
    t = e.read_text(errors="replace") if e.exists() else ""
    so = (adir / "server.out").read_text(errors="replace") if (adir / "server.out").exists() else ""
    mm = MMQ_RE.findall(t)
    mmq = f"{mm[-1][0]} of {mm[-1][1]}" if mm else "none"
    starts = len(re.findall(r"engine started:", t))
    rs = len(RESTART_RE.findall(so))
    cuda = len(re.findall(r"cuda error", t, re.I))
    bad = []
    if mmq != "48 of 48":
        bad.append(f"MMQ {mmq}")
    if starts != 1 or rs:
        bad.append(f"engine starts {starts}, restart lines {rs}")
    if cuda:
        bad.append(f"CUDA error lines {cuda}")
    if not e.exists():
        bad.append("no engine.log")
    return (f"==> (global) PROD: MMQ in place {mmq} layers, engine starts {starts}, restart lines {rs}, CUDA error lines {cuda}"
            + (f": {'; '.join(bad)} WARN" if bad else ": PASS"))


def summary(d, arm="PROD"):
    d = Path(d)
    adir = d / arm
    out = [f"# w200k - Production bei ~200K Kontext ({d.name})", ""]
    try:
        res = json.loads((adir / "w200k.json").read_text())
    except (OSError, ValueError):
        res = None
    meta = {}
    try:
        meta = json.loads((adir / "arm.json").read_text())
    except (OSError, ValueError):
        pass
    gate = {}
    try:
        gate = json.loads((adir / "gate.json").read_text())
    except (OSError, ValueError):
        pass
    if res is None:
        out += ["==> w200k: no w200k.json - nothing measured (see window.log / the arm's w200k.txt) WARN", "", sanity(adir, {})]
        return "\n".join(out) + "\n"
    a = res.get("args") or {}
    R = res.get("reps") or []
    out.append(f"Engine `{meta.get('exe_name', '?')}`, Konfiguration = production.json ({meta.get('changes', '?')}; Port 8091, "
               f"eigenes Log, frische Tier-Ablage), Split {meta.get('split', '?')}; Modell {res.get('model')}; "
               f"{len(R)} von {a.get('reps')} Wiederholungen, {len(res.get('conc') or [])} von {a.get('conc_reps')} Parallel-Läufen"
               f"{', TEILWEISE (abgebrochen)' if res.get('partial') else ''}{'; gekürzt: ' + ', '.join(res.get('trimmed')) if res.get('trimmed') else ''}; "
               f"Boot-Gate {gate.get('verdict', '?')}.")
    out.append(f"Alle Anfragen: synthetischer Worttext, temperature 0, Thinking aus; Decode {a.get('dec_tokens')} Tokens "
               f"(Wortlisten-Fortsetzung, kein ignore_eos), Parallel {a.get('conc_tokens')} Tokens je Strom.")
    out += ["", md(table(res) + mem_rows(res)), ""]
    src = {}
    for r in R:
        s_ = g(r, "back", "path") or g(r, "back", "source")
        if s_:
            src[s_] = src.get(s_, 0) + 1
    gbv = [r.get("gb") for r in R if isinstance(r.get("gb"), dict) and "valid" in r["gb"]]
    wu = res.get("warmup")
    out.append(f"- (0) Aufwärm-Lesen (ungezählt) nach dem Boot: " + (f"{wu.get('prompt_tokens')} Tokens, TTFT {wu.get('ttft_s')} s, Engine "
               f"{g(wu, 'prompt_line', 'read')} gelesen in {g(wu, 'prompt_line', 'read_ms')} ms" if wu else
               ("aus (--no-warmup): Wiederholung 0 ist das erste 200K-Lesen der Engine" if not a.get("warmup", True) else "fehlt (Zeit)")))
    for step, lab in (("cold", "(1)"), ("decode", "(2)"), ("warm", "(3)")):
        pp = [f"rep {r['rep']} {g(r, step, 'path')}" for r in R if g(r, step, "path")]
        bad = [f"rep {r['rep']}: {g(r, step, 'path')} statt {g(r, step, 'path_want')}" for r in R if g(r, step) and not ok(r, step)]
        out.append(f"- {lab} beobachtete Pfade: {', '.join(pp) or '–'}" + (f"; ABWEICHEND (nicht im Median, oben unter 'Abweichender "
                   f"Pfad'): {'; '.join(bad)}" if bad else "; alle wie gewollt"))
    unk = [f"rep {r['rep']} {k}: {g(r, k, 'engine_src')}" for r in R for k in ("cold", "decode", "warm", "foreign", "back")
           if str(g(r, k, "engine_src") or "").startswith("unknown")]
    out.append(f"- Engine-Zeilen-Zuordnung (eindeutig: Prompt-Tokens = usage, Reihenfolge, erzeugte Tokens): unbekannt "
               f"{len(unk)}{' (' + '; '.join(unk[:4]) + '; HTTP-Werte behalten, Engine-Werte fehlen)' if unk else ''}")
    pk = [f"rep {r['rep']}: " + ", ".join(f"{p.get('tokens')} Tok capture={p.get('capture')} capture_ms {p.get('capture_ms')} wait_ms "
                                          f"{p.get('wait_ms')} bei {p.get('t_rel_s')} s" for p in g(r, "cold", "parks"))
          for r in R if g(r, "cold", "parks")]
    out.append(f"- (1) Parken um das Kaltlesen (Vorgänger-Unterhaltung, asynchron): {'; '.join(pk) or 'keine Park-Zeile im Fenster'}")
    out.append(f"- (4) Pfad der Rückkehr: {', '.join(f'{k} {v}x' for k, v in sorted(src.items())) or 'keine'}; "
               + "; ".join(f"rep {r['rep']}: {g(r, 'back', 'source_detail')}" for r in R if g(r, "back", "source_detail")))
    out.append(f"- (5) Slot-Rückgabe: {sum(1 for x in gbv if x.get('valid'))} von {len(gbv)} gültig, moved "
               f"{sum(1 for x in gbv if x.get('valid') and x.get('moved'))}, Pfade "
               f"{sorted({str(x.get('path')) for x in gbv if x.get('valid')})}"
               + "".join(f"; rep {i}: {x.get('why')}" for i, x in enumerate(gbv) if not x.get("valid")))
    dec = [g(r, "decode") for r in R if g(r, "decode")]
    out.append(f"- (2) Decode-Ende: {', '.join(str(x.get('finish')) + ' ' + str(x.get('completion_tokens')) for x in dec) or '–'}")
    for c in res.get("conc") or []:
        ev = c.get("lanes") or {}
        sp = [s_.get("prompt_line") or {} for s_ in c.get("streams") or []]
        out.append(f"- (6) Lauf {c.get('k')}{' MARKIERT (nicht im Median): ' + '; '.join(c['flags']) if c.get('flags') else ''}: "
                   f"Überlappung {c.get('overlap_s')} s, im Fenster je Strom {c.get('tps_in_overlap')} tok/s (Tokens {c.get('tok_in_overlap')}, "
                   f"aus dem Textanteil), ganze Lebensdauer {c.get('life_tps')} tok/s; Engine-Lanes: {ev.get('both_lines')} von "
                   f"{ev.get('lanes_lines')} Zeilen mit 2 Slots, " + (", ".join(f"Slot {x.get('slot')} {x.get('tokens')} Tok / {x.get('ms')} ms = "
                                                                                f"{x.get('tps')} tok/s" for x in ev.get("slots") or []) or "keine")
                   + f"; Aufnahme gelesen {[p.get('read') for p in sp]}, Zuordnung {[s_.get('engine_src') for s_ in c.get('streams') or []]}; "
                   f"Fehler {[s_.get('err') for s_ in c.get('streams') or [] if s_.get('err')] or 'keine'}")
    errs = [x for r in R for k in ("cold", "decode", "warm", "foreign", "back") for x in [g(r, k, "err")] if x]
    out.append(f"- Anfragefehler: {len(errs)}{' (' + '; '.join(errs[:3]) + ')' if errs else ''}; Engine 'not parked'-Zeilen "
               f"{len(res.get('notparked') or [])}, CUDA-Fehlerzeilen (Bench) {len(res.get('err_lines') or [])}")
    out += ["", sanity(adir, res), ""]
    out.append("Grenzen: absolute Werte einer frischen Testinstanz mit Produktions-Binary und -Konfiguration (Port 8091). "
               "Host-RAM wie in Produktion: der Page-Cache (GGUF-Seiten) wird nach dem Laden NICHT zurückgefordert (kein "
               "bench_reclaim), MemoryMax wie die Produktions-Unit; aber der RAM-/SSD-Gesprächscache startet leer und es gibt "
               "keinen Produktionsverkehr. Ein ungezähltes 200K-Aufwärm-Lesen läuft vor den Wiederholungen; jedes Kaltlesen kann "
               "mit dem asynchronen Parken der vorherigen Unterhaltung überlappen (capture_ms / wait_ms oben). Einzelnutzer außer "
               "(6); 3 Wiederholungen je Messpunkt (p50 = Median von <= 3 Werten); TTFT/Wall inkl. HTTP; Engine-Werte nur bei "
               "eindeutiger Zeilen-Zuordnung; Schritte auf einem anderen Pfad als gewollt und markierte Parallel-Läufe stehen "
               "getrennt und zählen nicht im Median. (6): Tokens im Überlappungsfenster aus dem Textanteil des Stroms geschätzt; "
               "die Engine-Rate pro Slot = Summe Tokens / Summe Lanes-ms der Zeilen mit zwei erzeugenden Slots. Decode-Raten hängen "
               "vom Text ab (Wortliste, MTP-freundlich); 'Engine-Decode' = erzeugte Tokens / Decode-Zeit aus der Engine-Zeile.")
    return "\n".join(out) + "\n"


def self_test():
    bad = []
    with tempfile.TemporaryDirectory() as td:
        d = Path(td) / "w200k-window-x"
        a = d / "PROD"
        a.mkdir(parents=True)
        pl = lambda reused, read, ms, gen=1, gms=30, acc=0, al=0: {"kind": "prompt", "prompt": reused + read, "reused": reused,
                                                                     "read": read, "read_ms": ms, "gen": gen, "gen_ms": gms,
                                                                     "dr_acc": acc, "dr_all": al}
        reps = []
        for r in range(3):
            reps.append({"rep": r,
                         "cold": {"prompt_tokens": 200100, "ttft_s": 40.0 + r, "wall_s": 40.1 + r, "prompt_line": pl(0, 200100, 39000 + 1000 * r),
                                  "path": "cold", "path_want": "cold", "path_ok": True, "engine_src": "prompt tokens",
                                  "parks": [{"tokens": 200400, "capture": "async", "capture_ms": 900.0 + r, "wait_ms": 1.0 * r, "t_rel_s": -1.5}]},
                         "mem": {"gpus": [{"gpu": i, "used_mib": 23000 + i, "total_mib": 24576} for i in range(4)],
                                 "host": {"MemAvailable": 300.0 - r, "Cached": 120.0}, "engine": [{"pid": 1, "VmRSS": 90.0, "RssAnon": 60.0, "RssFile": 30.0,
                                                                                                    "RssShmem": 0.0, "VmHWM": 95.0}],
                                 "cgroup": {"memory.current": 100.0, "memory.peak": 110.0}},
                         "decode": {"completion_tokens": 512, "finish": "length", "ttft_s": 0.5, "client_tps": 80.0 + r,
                                    "prompt_line": pl(200099, 1, 300, 512, 6000 + 100 * r, 300, 400), "path": "reuse", "path_want": "reuse", "path_ok": True},
                         "warm": {"ttft_s": 0.6, "prompt_line": pl(200500, 210, 400), "path": "reuse", "path_want": "reuse", "path_ok": True},
                         "foreign": {"ttft_s": 0.5},
                         "back": {"ttft_s": 1.5, "prompt_line": pl(200700, 20, 1400), "source": "cache-restored-checkpoint",
                                  "path": "cache-restored-checkpoint", "source_detail": "restored 200690 of 200700 tok (checkpoint) in 1200.0 ms",
                                  "lines": [{"kind": "cache", "ms": 1200.0 + r}]},
                         "gb": {"valid": r != 2, "why": "" if r != 2 else "A ended before B", "tokens": 200300, "total_ms": 500.0 + r,
                                "copy_ms": 300.0 + r, "path": "direct", "moved": True}})
        # rep 2: the warm follow-up re-read 3000 tokens from a periodic checkpoint -> listed under 'reread', not in (3)'s median;
        # its return went cold + re-read -> its own (4) rows; its cold read's engine line is ambiguous (HTTP kept)
        reps[2]["warm"].update(ttft_s=9.9, prompt_line=pl(197700, 3010, 2900), path="reread", path_ok=False)
        reps[2]["back"].update(ttft_s=45.0, prompt_line=pl(0, 200720, 41000), path="cold+reread", source="cold", lines=[])
        reps[2]["cold"].update(prompt_line=None, path="unknown", path_ok=True, engine_src="unknown: 2 prompt lines with 200100 tokens")
        lz = lambda t0, t3: {"lanes_lines": 3, "both_lines": 2, "both_ms": 6000, "evidence": True,
                             "slots": [{"slot": 0, "tokens": t0, "ms": 6000, "tps": t0 / 6.0}, {"slot": 3, "tokens": t3, "ms": 6000, "tps": t3 / 6.0}]}
        conc = [{"k": k, "streams": [{"life_tps": 40.0, "prompt_line": {"read": 40}, "engine_src": "prompt tokens"},
                                     {"life_tps": 42.0, "prompt_line": {"read": 41}, "engine_src": "prompt tokens"}],
                 "tps_in_overlap": [38.0 + k, 40.0 + k], "tok_in_overlap": [400, 420], "life_tps": [40.0, 42.0], "done_wait_s": [0.1, 2.0],
                 "agg_overlap_tps": 78.0 + 2 * k, "agg_span_tps": 70.0, "overlap_s": 10.0, "first_text_gap_s": 1.0,
                 "lanes": lz(240, 246), "flags": [], "lines": []} for k in range(2)]
        conc.append(dict(conc[0], k=2, agg_overlap_tps=11.0, tps_in_overlap=[5.0, 6.0], lanes=lz(30, 36),
                         flags=["stream 1: admission read 150000 tokens (> 1024)"]))
        (a / "w200k.json").write_text(json.dumps({"args": {"reps": 3, "conc_reps": 3, "dec_tokens": 512, "conc_tokens": 512, "warmup": True},
                                                  "warmup": {"prompt_tokens": 200100, "ttft_s": 44.0, "prompt_line": pl(0, 200100, 43000)},
                                                  "model": "m", "reps": reps, "conc": conc, "trimmed": [], "partial": False}))
        (a / "engine.log").write_text("[strata] x engine started: /x\nstrata: prompt MMQ reads resident experts in place (x): 48 of 48 layers\n")
        (a / "server.out").write_text("")
        (a / "arm.json").write_text(json.dumps({"exe_name": "strata-x", "changes": "none", "split": "12,25,37"}))
        s = summary(d)
        need = ["| (1) Kaltes Lesen | Prompt-Tokens | 3 | 200 100 | 200 100 | 200 100 |",
                "|  | TTFT (s) | 3 | 41.00 | 40.00 | 42.00 |",
                "|  | Engine-Leserate (tok/s) | 2 | 5 067 | 5 002 | 5 131 |",
                "|  | Paralleles Parken der Vorgänger-Unterhaltung: capture_ms (INFO) (ms) | 3 | 901.0 | 900.0 | 902.0 |",
                "|  | Engine-Decode (tok/s) | 3 | 83.9 | 82.6 | 85.3 |",
                "|  | MTP-Akzeptanz (%) | 3 | 75.0 | 75.0 | 75.0 |",
                "| (3) Warmer Folgeturn (+~200 Tokens) | TTFT (s) | 2 | 0.600 | 0.600 | 0.600 |",
                "|  | TTFT Rückkehr [cache-restored-checkpoint] (s) | 2 | 1.500 | 1.500 | 1.500 |",
                "|  | TTFT Rückkehr [cold+reread] (s) | 1 | 45.000 | 45.000 | 45.000 |",
                "|  | copy_ms (ms) | 2 | 300.5 | 300.0 | 301.0 |",
                "| (6) Zwei 200K-Gespräche parallel | Pro Strom im Überlappungsfenster (beide senden Text) (tok/s) | 4 | 39.5 | 38.0 | 41.0 |",
                "|  | Gesamt im Überlappungsfenster (tok/s) | 2 | 79.0 | 78.0 | 80.0 |",
                "|  | Engine pro Slot, token-gewichtet (Lanes-Zeilen mit 2 Slots) (tok/s) | 4 | 40.5 | 40.0 | 41.0 |",
                "|  | Pro Strom ganze Lebensdauer (INFO) (tok/s) | 4 | 41.0 | 40.0 | 42.0 |",
                "| Abweichender Pfad (nicht im Median) | (3) Folgeturn beobachtet 'reread' (gewollt 'reuse'): TTFT (s) | 1 | 9.900 | 9.900 | 9.900 |",
                "|  | (6) markierte Läufe: Gesamt im Überlappungsfenster (tok/s) | 1 | 11.0 | 11.0 | 11.0 |",
                "|  | VRAM GPU3 belegt (von 24576 MiB) (MiB) | 3 | 23 003 | 23 003 | 23 003 |",
                "|  | Engine RSS file (GGUF-Seiten) (GiB) | 3 | 30.0 | 30.0 | 30.0 |",
                "|  | Host Cached (Page-Cache inkl. GGUF) (GiB) | 3 | 120.0 | 120.0 | 120.0 |",
                "ABWEICHEND (nicht im Median, oben unter 'Abweichender Pfad'): rep 2: reread statt reuse",
                "unbekannt 1 (rep 2 cold: unknown: 2 prompt lines", "capture=async capture_ms 900.0 wait_ms 0.0 bei -1.5 s",
                "Lauf 2 MARKIERT (nicht im Median): stream 1: admission read 150000", "2 von 3 Zeilen mit 2 Slots, Slot 0 240 Tok / 6000 ms = 40.0 tok/s",
                "cache-restored-checkpoint 2x", "cold+reread 1x", "2 von 3 gültig, moved 2", "kein bench_reclaim",
                "==> (global) PROD: MMQ in place 48 of 48 layers, engine starts 1, restart lines 0, CUDA error lines 0: PASS"]
        for x in need:
            if x not in s:
                bad.append(f"missing '{x}'")
        (a / "engine.log").write_text("strata: prompt MMQ reads resident experts in place (x): 15 of 48 layers\nCUDA error: x\n")
        s2 = summary(d)
        if "MMQ 15 of 48" not in s2 or "CUDA error lines 1" not in s2 or "WARN" not in s2.split("==> (global)")[1]:
            bad.append("sanity WARN path")
        (a / "w200k.json").unlink()
        s3 = summary(d)
        if "no w200k.json" not in s3:
            bad.append("no-data path")
    print(f"==> w200k_summary self-test: {'; '.join(bad[:5]) + ' FAIL' if bad else 'table (p50 / min / max, German labels), observed paths outside the medians, unknown engine lines (HTTP kept), parks, (6) in-overlap rates + token-weighted lanes + flagged runs, memory rows, give-back validity, sanity PASS / WARN, no-data path PASS'}")
    return 1 if bad else 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", nargs="?", choices=("summary",))
    ap.add_argument("--dir")
    ap.add_argument("--arm", default="PROD")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        return self_test()
    if a.cmd != "summary" or not a.dir:
        print("summary --dir <window dir>")
        return 2
    sys.stdout.write(summary(a.dir, a.arm))
    return 0


if __name__ == "__main__":
    sys.exit(main())
