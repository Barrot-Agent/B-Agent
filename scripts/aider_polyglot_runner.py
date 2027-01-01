#!/usr/bin/env python3
"""Aider Polyglot — Python subset runner (no Docker; stdlib + pytest only).

Grades the 34 Exercism Python exercises from Aider-AI/polyglot-benchmark:
model edits the stub, pytest grades it, up to --passes attempts with test output.
Free-tier providers via env vars:
  GROQ_API_KEY       -> https://api.groq.com/openai/v1   (free, no card)
  GEMINI_API_KEY     -> https://generativelanguage.googleapis.com/v1beta/openai/
  OPENROUTER_API_KEY -> https://openrouter.ai/api/v1
  LLM_BASE_URL + LLM_API_KEY (+ LLM_MODEL) -> any OpenAI-compatible endpoint

Usage: python3 scripts/aider_polyglot_runner.py --limit 3   # smoke
       python3 scripts/aider_polyglot_runner.py --limit 0   # all 34
"""
from __future__ import annotations
import argparse, hashlib, json, os, re, shutil, subprocess, sys, time
import urllib.request, urllib.error
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORK = ROOT / "sandbox" / "polyglot_python"
REPO = WORK / "polyglot-benchmark"
RESULTS = ROOT / "results" / "aider_polyglot"
BENCH_URL = "https://github.com/Aider-AI/polyglot-benchmark.git"

PROVIDERS = [
    ("GROQ_API_KEY", "https://api.groq.com/openai/v1", "openai/gpt-oss-120b"),
    ("GEMINI_API_KEY", "https://generativelanguage.googleapis.com/v1beta/openai/", "gemini-2.5-flash"),
    ("OPENROUTER_API_KEY", "https://openrouter.ai/api/v1", "openrouter/free"),
]

def pick_provider(model=None):
    for env, base, default_model in PROVIDERS:
        key = os.environ.get(env)
        if key:
            return env, base, key, (model or default_model)
    base, key = os.environ.get("LLM_BASE_URL"), os.environ.get("LLM_API_KEY")
    if base and key:
        return "LLM_API_KEY", base, key, model or os.environ.get("LLM_MODEL", "")
    sys.exit("no LLM key in env — set GROQ_API_KEY / GEMINI_API_KEY / OPENROUTER_API_KEY / LLM_BASE_URL+LLM_API_KEY")

def chat(base, key, model, messages, timeout=120):
    req = urllib.request.Request(
        base.rstrip("/") + "/chat/completions",
        data=json.dumps({"model": model, "messages": messages, "temperature": 0.2}).encode(),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}",
                 "HTTP-Referer": "https://github.com/Barrot-Agent/B-Agent", "X-Title": "barrot-polyglot"})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                d = json.load(r)
            return d["choices"][0]["message"]["content"], d.get("model")
        except urllib.error.HTTPError as e:
            if e.code == 429 and attempt < 2:
                time.sleep(5 * (attempt + 1)); continue
            raise
    raise RuntimeError("chat failed after retries")

def ensure_corpus():
    if not REPO.exists():
        WORK.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "clone", "--depth", "1", "--filter=blob:none", "--sparse",
                        BENCH_URL, str(REPO)], check=True)
        subprocess.run(["git", "-C", str(REPO), "sparse-checkout", "set",
                        "python/exercises/practice"], check=True)
    return REPO / "python" / "exercises" / "practice"

def exercise_files(exdir):
    cfg = json.loads((exdir / ".meta" / "config.json").read_text())
    f = cfg.get("files", {})
    return f.get("solution", []), f.get("test", [])

def prompt_for(exdir, sols, tests):
    parts = []
    for name in ("instructions.md", "instructions.append.md"):
        p = exdir / ".docs" / name
        if p.exists():
            parts.append(p.read_text(errors="replace")[:6000])
    for s in sols:
        p = exdir / s
        parts.append(f"--- stub {s} ---\n" + (p.read_text(errors="replace") if p.exists() else ""))
    for t in tests:
        p = exdir / t
        parts.append(f"--- test {t} (do not edit) ---\n" + p.read_text(errors="replace")[:4000])
    return "\n\n".join(parts)

def strip_fences(text):
    text = text.strip()
    m = re.match(r"^```[\w+-]*\n(.*)\n```$", text, re.S)
    return m.group(1) if m else text

def run_tests(exdir, tests):
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *tests],
                       cwd=str(exdir), capture_output=True, text=True, timeout=180)
    return r.returncode == 0, (r.stdout + r.stderr)[-1500:]

def grade(exdir, base, key, model, passes, sleep_s):
    sols, tests = exercise_files(exdir)
    if not sols or not tests:
        return {"status": "skip", "reason": "no solution/test metadata"}
    work = WORK / "runs" / exdir.name
    if work.exists():
        shutil.rmtree(work)
    shutil.copytree(exdir, work)
    sys_msg = ("You are a precise Python programmer. Reply with the complete file content only, "
               "no explanations, no markdown fences.")
    messages = [{"role": "system", "content": sys_msg},
                {"role": "user", "content": prompt_for(work, sols, tests) + f"\n\nWrite the complete content of `{sols[0]}`."}]
    attempts = []
    used_model = None
    for i in range(passes):
        content, used_model = chat(base, key, model, messages)
        content = strip_fences(content)
        (work / sols[0]).write_text(content if content.endswith("\n") else content + "\n")
        ok, out = run_tests(work, tests)
        attempts.append({"pass": ok})
        if ok:
            break
        messages += [{"role": "assistant", "content": content},
                     {"role": "user", "content": f"Tests failed:\n{out}\n\nFix and return the full corrected `{sols[0]}` only."}]
        time.sleep(sleep_s)
    return {"pass@1": attempts[0]["pass"], f"pass@{passes}": any(a["pass"] for a in attempts),
            "attempts": attempts, "model": used_model,
            "prompt_sha": hashlib.sha256(prompt_for(work, sols, tests).encode()).hexdigest()[:12]}

def main():
    ap = argparse.ArgumentParser(description="Aider Polyglot Python subset runner (free-tier friendly)")
    ap.add_argument("--limit", type=int, default=0, help="0 = all 34")
    ap.add_argument("--passes", type=int, default=2, help="official pass@2")
    ap.add_argument("--model", default=None)
    ap.add_argument("--sleep", type=float, default=4.0, help="seconds between calls")
    ap.add_argument("--names", default="", help="comma-separated slugs (overrides limit)")
    a = ap.parse_args()
    env, base, key, model = pick_provider(a.model)
    corpus = ensure_corpus()
    dirs = sorted(d for d in corpus.iterdir() if d.is_dir())
    if a.names:
        want = set(a.names.split(","))
        dirs = [d for d in dirs if d.name in want]
    if a.limit:
        dirs = dirs[:a.limit]
    print(f"provider={env}  model={model}  exercises={len(dirs)}  passes={a.passes}", flush=True)
    RESULTS.mkdir(parents=True, exist_ok=True)
    ts = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    out = {"ts": ts, "provider": env, "model": model, "n": len(dirs),
           "passes": a.passes, "results": {}}
    for i, d in enumerate(dirs, 1):
        try:
            r = grade(d, base, key, model, a.passes, a.sleep)
        except Exception as e:
            r = {"error": f"{type(e).__name__}: {e}"}
        out["results"][d.name] = r
        print(f"[{i}/{len(dirs)}] {d.name}: pass@1={r.get('pass@1')} pass@{a.passes}={r.get(f'pass@{a.passes}')} {r.get('error','')}", flush=True)
        time.sleep(a.sleep)
    n = max(1, len(out["results"]))
    p1 = sum(1 for r in out["results"].values() if r.get("pass@1"))
    p2 = sum(1 for r in out["results"].values() if r.get(f"pass@{a.passes}"))
    out["pass@1_rate"] = round(p1 / n, 3)
    out[f"pass@{a.passes}_rate"] = round(p2 / n, 3)
    path = RESULTS / f"{ts}.json"
    path.write_text(json.dumps(out, indent=2))
    print(f"\npass@1 = {p1}/{n} ({p1/n:.1%})   pass@{a.passes} = {p2}/{n} ({p2/n:.1%})\n-> {path}")

if __name__ == "__main__":
    main()
