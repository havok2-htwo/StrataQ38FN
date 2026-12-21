"""NemoChonk (ncx) step-6a check straight on the engine's line protocol (no serve): MTP after a sampled turn.

A chat client never resumes from the end-of-generation checkpoint (the next turn renders the answer differently, critique A10), so this
drives strata-nemochonk-ncx.exe --serve itself:
  S1  GEN 128 temperature=1.0 seed=7 <prompt>                       a sampled answer (plain loop, or spec with --spec-sampled 1)
  G2  GEN 96 <prompt + S1's tokens>                                  greedy continuation: RESUME from S1's end-of-generation checkpoint;
                                                                      MTP drafted must be > 0 (before step 6a: 0, the checkpoint was not
                                                                      MTP-valid, so MTP stayed off)
  S3  GEN 96 temperature=1.0 seed=8 <prompt + S1 + G2>               sampled again, from G2's end
  G4  GEN 96 <prompt + S1 + G2 + S3>                                 greedy again
usage: python nemochonk_mtp_engine_test.py [--env NAME=VALUE ...] [--arg X ...] [--label L]
       (the GPU must be free: Stop-All first).  Prints one line per request and appends them to windows/results/nemochonk_mtp.jsonl.
"""
import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXE = ROOT / "Strata-236" / "build-nemochonk-sm120" / "strata-nemochonk-ncx.exe"
MODELS = Path(r"C:\StrataQ38FN-models\NemoChonk-Nano-95B-A7B-Strata")
TOKDIR = MODELS / "tokenizer-serve"
RESULTS = Path(__file__).resolve().parent / "results" / "nemochonk_mtp.jsonl"
BASE_ARGS = ["--serve", "--model", str(MODELS / "NemoChonk-Nano-95B-A7B-Ultra.strata"), "--ctx", "131072",
             "--dmtp5", str(MODELS / "NemoChonk-Nano-95B-A7B-DMTP5.strata"),
             "--ram-gib", "42.17", "--vram-gib", "31.49"]
CUDA_BIN = r"C:\Program Files\NVIDIA GPU Computing Toolkit\CUDA\v12.8\bin"


def tokenizer():
    sys.path.insert(0, str(ROOT / "Strata-236" / "terminal"))
    sys.path.insert(0, str(ROOT / "Strata-236" / "terminal" / "tools"))
    import jinja2
    import strata_tokenizer as ST
    vocab = json.loads((TOKDIR / "vocab.json").read_text(encoding="utf-8"))
    tokens = [None] * len(vocab)
    for t, i in vocab.items():
        tokens[i] = t
    merges = [m for m in (TOKDIR / "merges.txt").read_text(encoding="utf-8").split("\n") if m]
    types = json.loads((TOKDIR / "token_type.json").read_text())
    tcfg = json.loads((TOKDIR / "tokenizer.json").read_text(encoding="utf-8"))
    tok = ST.Tokenizer(tokens, merges, types, tcfg.get("pre") or "qwen35", tcfg.get("special_ids") or None, normalizer=tcfg.get("normalizer"))
    tpl = jinja2.Environment().from_string((TOKDIR / "chat_template.jinja").read_text(encoding="utf-8"))
    return tok, tpl


class Engine:
    def __init__(self, env, extra, log):
        import os
        e = dict(os.environ)
        e["PATH"] = CUDA_BIN + ";" + e.get("PATH", "")
        e.update(env)
        self.logf = open(log, "ab")
        self.p = subprocess.Popen([str(EXE)] + BASE_ARGS + extra, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self.logf,
                                  env=e, cwd=str(EXE.parent), bufsize=0)
        t0 = time.time()
        while True:
            ln = self.p.stdout.readline().decode("utf-8", "replace").strip()
            if not ln and self.p.poll() is not None:
                raise SystemExit(f"engine exited ({self.p.returncode}) before READY; see {log}")
            if ln.startswith("READY"):
                break
        print(f"engine READY in {time.time() - t0:.0f}s", flush=True)

    def gen(self, ids, max_new, keys=""):
        line = f"GEN {max_new}{keys} " + ",".join(str(i) for i in ids) + "\n"
        self.p.stdin.write(line.encode())
        self.p.stdin.flush()
        out, resume = [], 0
        while True:
            ln = self.p.stdout.readline().decode("utf-8", "replace").strip()
            if not ln:
                if self.p.poll() is not None:
                    raise SystemExit("engine exited")
                continue
            if ln.startswith("T "):
                out.append(int(ln[2:]))
            elif ln.startswith("RESUME "):
                resume = int(ln.split()[1])
            elif ln.startswith("DONE "):
                f = ln.split()
                return out, {"gen": int(f[1]), "prompt": int(f[2]), "pp_ms": float(f[3]), "tg_ms": float(f[4]), "finish": f[5],
                             "mtp_acc": int(f[6]), "mtp_drafted": int(f[7]), "resume": resume}
            elif ln.startswith("ERR"):
                raise SystemExit(ln)

    def quit(self):
        try:
            self.p.stdin.write(b"QUIT\n")
            self.p.stdin.flush()
            self.p.wait(timeout=30)
        except Exception:
            self.p.kill()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--env", action="append", default=[], help="engine env NAME=VALUE")
    ap.add_argument("--arg", action="append", default=[], help="extra engine argument (repeat; e.g. --arg=--spec-sampled --arg=1)")
    ap.add_argument("--label", default="")
    ap.add_argument("--log", default=str(ROOT / "Strata" / "strata-nemochonk-mtp-direct.log"))
    a = ap.parse_args()
    env = dict(kv.split("=", 1) for kv in a.env)
    tok, tpl = tokenizer()
    text = tpl.render(messages=[{"role": "user", "content": "Explain in detail how a heat pump works, and when it pays off in an old house. "
                                                           "Write at least eight paragraphs."}],
                      add_generation_prompt=True, bos_token="<s>", reasoning_effort="none")
    prompt = tok.encode(text, parse_special=True) + [34, 35]  # serve's reasoning-none tail: an empty [THINK][/THINK]
    eng = Engine(env, a.arg, a.log)
    rows = []
    try:
        seq = list(prompt)
        for name, n, keys in [("S1", 128, " temperature=1.0 seed=7"), ("G2", 96, ""), ("S3", 96, " temperature=1.0 seed=8"), ("G4", 96, "")]:
            out, d = eng.gen(seq, n, keys)
            # the end-of-generation checkpoint covers every fed token: all but the last one emitted (it is the next prompt's tail)
            d.update({"req": name, "label": a.label, "expect_resume": len(seq) + len(out) - 1, "ts": time.strftime("%Y-%m-%d %H:%M:%S")})
            tps = (d["gen"] - 1) / (d["tg_ms"] / 1000.0) if d["tg_ms"] > 0 else 0
            print(f"{name}: prompt {d['prompt']:5d} resume {d['resume']:5d}  gen {d['gen']:3d} ({d['finish']})  tg {tps:6.1f} tok/s  "
                  f"MTP {d['mtp_acc']}/{d['mtp_drafted']}", flush=True)
            rows.append(d)
            seq = seq + out
    finally:
        eng.quit()
    RESULTS.parent.mkdir(exist_ok=True)
    with RESULTS.open("a", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")
    ok = all(r["mtp_drafted"] > 0 for r in rows if r["req"].startswith("G")) and all(r["resume"] > 0 for r in rows[1:])
    print("PASS: greedy turns after sampled ones draft with MTP" if ok else "FAIL: a greedy turn after a sampled one had no MTP drafts (or no resume)")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
