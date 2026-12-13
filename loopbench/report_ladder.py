"""Stufenleiter -> REPORT_LADDER.md

Je Modell: die Aufgaben des grossen Satzes, die "ohne Loop, ohne Denken" falsch waren (Menge F), und wie viele davon
jede Stufe (Loop 0/2/3/4 x Denken l/m/h) loest; dazu kumuliert "bis hierher irgendwann geloest" und eine Matrix je Aufgabe.
Stufen-Reihenfolge = steigender Rechenaufwand: erst mehr Denken ohne Loop, dann jede Loop-Stufe mit l/m/h.
"""
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from loop_eval import tasks  # noqa: E402

BIG = {t["id"]: t["kind"] for t in tasks("big")}
rows = [json.loads(l) for l in (HERE / "results.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
R = {}
for x in rows:
    if x.get("task") in BIG:
        R[(x["cell"], x["effort"], x["task"])] = x

MODELS = [
    ("Qwen4 Q4_K_XL", ("off", "off"), {"l": "low", "m": "high", "h": "xhigh"},
     [("0", "off"), ("2", "x2"), ("3", "x3")]),          # Qwen4-Adapter: max. 3 Durchlaeufe
    ("Qwen3.8 IQ4_XS", ("q38-off", "off"), {"l": "low", "m": "medium", "h": "xhigh"},
     [("0", "q38-off"), ("2", "q38-x2"), ("3", "q38-x3"), ("4", "q38-x4")]),
]
KINDS = [("code", "Code"), ("math", "MATH"), ("aime", "AIME")]

out = ["# Stufenleiter: Aufgaben, an denen das Modell ohne Loop und ohne Denken scheitert", "",
       "l/m/h = Denken low / mittel / hoch (Qwen4: low/high/xhigh, Qwen3.8: low/medium/xhigh); Zahl davor = Loop-Durchlaeufe (0 = ohne).", ""]
for name, base, eff, loops in MODELS:
    b = {t: R.get((base[0], base[1], t)) for t in BIG}
    if any(v is None for v in b.values()):
        out += [f"## {name}", "", f"Basis noch nicht komplett ({sum(v is not None for v in b.values())}/{len(BIG)}).", ""]
        continue
    F = [t for t in BIG if not b[t]["ok"]]
    fk = {k: sum(1 for t in F if BIG[t] == k) for k, _ in KINDS}
    out += [f"## {name}", "",
            f"Ohne Loop, ohne Denken: {len(BIG) - len(F)}/{len(BIG)} richtig -> **{len(F)} gescheiterte Aufgaben** "
            f"({', '.join(f'{lbl} {fk[k]}' for k, lbl in KINDS)}); davon {sum(1 for t in F if b[t].get('finish') == 'length')} abgeschnitten (4096 Tokens).", "",
            "| Stufe | geloest | " + " | ".join(lbl for _, lbl in KINDS) + " | kumuliert irgendwann geloest | t/s (Median) | abgeschnitten |",
            "|---|---|" + "---|" * len(KINDS) + "---|---|---|"]
    ever, rungs = set(), []
    for lp, cell in loops:
        for short, e in eff.items():
            lab = f"{lp}{short}"
            res = {t: R.get((cell, e, t)) for t in F}
            done = [t for t in F if res[t] is not None]
            rungs.append((lab, res))
            if len(done) < len(F):
                out.append(f"| {lab} | ({len(done)}/{len(F)} gelaufen) | " + " | ".join("" for _ in KINDS) + " | | | |")
                continue
            ok = {t for t in F if res[t]["ok"]}
            ever |= ok
            tps = sorted(res[t].get("decode_tps") or 0 for t in F)
            out.append(f"| {lab} | **{len(ok)}/{len(F)}** | " +
                       " | ".join(f"{sum(1 for t in ok if BIG[t] == k)}/{fk[k]}" for k, _ in KINDS) +
                       f" | {len(ever)}/{len(F)} | {tps[len(tps) // 2]:.0f} | {sum(1 for t in F if res[t].get('finish') == 'length')} |")
    never = [t for t in F if not any(r[t] and r[t]["ok"] for _, r in rungs)]
    out += ["", f"Nie geloest ({len(never)}): " + (", ".join(never) or "-"), "",
            "<details><summary>Matrix je Aufgabe</summary>", "",
            "| Aufgabe | " + " | ".join(l for l, _ in rungs) + " |", "|---|" + "---|" * len(rungs)]
    for t in F:
        out.append(f"| {t} | " + " | ".join("." if r[t] is None else ("✓" if r[t]["ok"] else ("✂" if r[t].get("finish") == "length" else "✗"))
                                           for _, r in rungs) + " |")
    out += ["", "</details>", ""]
text = "\n".join(out)
(HERE / "REPORT_LADDER.md").write_text(text + "\n", encoding="utf-8")
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
print(text)
