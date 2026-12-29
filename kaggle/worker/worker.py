"""Barrot worker — runs one job on Kaggle compute. Rendered before each push."""
import json, os, pathlib, subprocess, sys, time

JOB_SPEC = json.loads(r'''__JOB_SPEC__''')


def main() -> int:
    print("job:", json.dumps(JOB_SPEC), flush=True)
    work = pathlib.Path("/kaggle/working")
    code = work / "code"
    subprocess.run(
        ["git", "clone", "--depth", "1", "--branch",
         JOB_SPEC.get("ref", "main"),
         JOB_SPEC.get("repo", "https://github.com/Barrot-Agent/B-Agent.git"),
         str(code)], check=True)
    os.chdir(code)
    for pkg in JOB_SPEC.get("pip", []):
        subprocess.run([sys.executable, "-m", "pip", "install", "-q", pkg], check=False)
    cmd = JOB_SPEC["cmd"]
    print("cmd:", cmd, flush=True)
    rc = subprocess.run(cmd, shell=True).returncode
    (work / "job_done.json").write_text(json.dumps({
        "exit": rc, "cmd": cmd,
        "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}))
    return rc


if __name__ == "__main__":
    sys.exit(main())
