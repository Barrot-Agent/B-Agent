#!/usr/bin/env python3
"""Render kaggle/worker/{worker.py,kernel-metadata.json} into build/ for push."""
import argparse, json, pathlib, shlex

ROOT = pathlib.Path(__file__).resolve().parents[1]
SRC = ROOT / "kaggle" / "worker"
BUILD = SRC / "build"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--username", required=True)
    ap.add_argument("--module", required=True)
    ap.add_argument("--args", default="")
    ap.add_argument("--pip", default="")
    ap.add_argument("--ref", default="main")
    a = ap.parse_args()

    cmd = f"python3 -m {a.module} {a.args}".strip()
    spec = {
        "repo": "https://github.com/Barrot-Agent/B-Agent.git",
        "ref": a.ref,
        "cmd": cmd,
        "pip": [p.strip() for p in a.pip.split(",") if p.strip()],
    }
    BUILD.mkdir(parents=True, exist_ok=True)
    (BUILD / "worker.py").write_text(
        (SRC / "worker.py").read_text(encoding="utf-8")
        .replace("__JOB_SPEC__", json.dumps(spec)))
    (BUILD / "kernel-metadata.json").write_text(
        (SRC / "kernel-metadata.json").read_text(encoding="utf-8")
        .replace("__KAGGLE_USERNAME__", a.username))
    print("rendered:", BUILD, "| cmd:", cmd)


if __name__ == "__main__":
    main()
