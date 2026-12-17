#!/usr/bin/env python3
from __future__ import annotations

import hashlib
import json
import subprocess
import tarfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BUNDLE_DIR = ROOT / "memory-bundles"
RELAY_PATH = BUNDLE_DIR / "outcome-relay.md"
MANIFEST_OUT = BUNDLE_DIR / "latest_bundle_manifest.json"
TAKEOVER_MD = ROOT / "BARROT_TAKEOVER_BUNDLE.md"

BUNDLE_SOURCES = [
    "brain_corpus/sandbox_cognition_discoveries.json",
    ".barrot/mmi/execution_ledger.jsonl",
    ".barrot/mmi/capability_gaps.jsonl",
    ".barrot/science/synthesis_manifest.json",
    ".barrot/science/termux_sync_status.json",
    "MEMORY.md",
    "AGENTS.md",
    "build_manifest.yaml",
    "barrot_agent/cognition/relativistic_perception.py",
]

def _git_head() -> str:
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, text=True
        ).strip()
    except Exception:
        return "unknown"

def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()

def main() -> None:
    BUNDLE_DIR.mkdir(parents=True, exist_ok=True)
    now = datetime.now(timezone.utc)
    stamp = now.strftime("%Y%m%dT%H%M%SZ")
    head = _git_head()
    archive_name = f"barrot-bundle-{stamp}-{head}.tar.gz"
    archive_path = BUNDLE_DIR / archive_name

    included: list[dict] = []
    with tarfile.open(archive_path, "w:gz") as tar:
        for rel in BUNDLE_SOURCES:
            p = ROOT / rel
            if p.is_file():
                tar.add(p, arcname=rel)
                included.append({
                    "path": rel,
                    "bytes": p.stat().st_size,
                    "sha256": _sha256(p),
                })

    archive_sha = _sha256(archive_path)

    corpus_summary = {}
    corpus_file = ROOT / "brain_corpus/sandbox_cognition_discoveries.json"
    if corpus_file.exists():
        c_data = json.loads(corpus_file.read_text(encoding="utf-8"))
        corpus_summary = {
            "supported_count": len(c_data.get("supported_records", [])),
            "subsystems_corroborated": len(c_data.get("subsystem_corroboration", {})),
            "winners": [r["hypothesis"] for r in c_data.get("supported_records", [])[:5]],
        }

    manifest = {
        "bundle_id": f"barrot-bundle-{stamp}",
        "created_at": now.isoformat(),
        "git_head": head,
        "archive_file": f"memory-bundles/{archive_name}",
        "archive_sha256": archive_sha,
        "archive_bytes": archive_path.stat().st_size,
        "files_included": len(included),
        "cognition_summary": corpus_summary,
        "artifacts": included,
    }
    MANIFEST_OUT.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")

    # Append compact relay entry
    relay_line = (
        f"- `{now.isoformat()}` | HEAD `{head}` | `{archive_name}` "
        f"(sha256=`{archive_sha[:12]}`, files={len(included)}, "
        f"supported={corpus_summary.get('supported_count', 0)})\n"
    )
    if not RELAY_PATH.exists():
        RELAY_PATH.write_text("# Barrot Outcome Relay\n\n", encoding="utf-8")
    with RELAY_PATH.open("a", encoding="utf-8") as rf:
        rf.write(relay_line)

    # Refresh BARROT_TAKEOVER_BUNDLE.md with deterministic live state
    winners_md = "\n".join(f"- {w}" for w in corpus_summary.get("winners", [])) or "- None promoted yet"
    files_md = "\n".join(f"- `{item['path']}` (`{item['bytes']}` B, `{item['sha256'][:12]}`)" for item in included)
    takeover_text = (
        f"# 🦜 Barrot Autonomous Takeover Bundle\n\n"
        f"- **Generated:** `{now.isoformat()}`\n"
        f"- **Repository HEAD:** `{head}`\n"
        f"- **Archive:** `memory-bundles/{archive_name}`\n"
        f"- **Archive SHA-256:** `{archive_sha}`\n"
        f"- **Verified SUPPORTED Discoveries:** `{corpus_summary.get('supported_count', 0)}` "
        f"across `{corpus_summary.get('subsystems_corroborated', 0)}` subsystems\n\n"
        f"## Promoted Cognition Optimizations\n{winners_md}\n\n"
        f"## Bundled Artifacts\n{files_md}\n"
    )
    TAKEOVER_MD.write_text(takeover_text, encoding="utf-8")

    print(json.dumps({
        "bundle_id": manifest["bundle_id"],
        "archive": manifest["archive_file"],
        "sha256": archive_sha[:16],
        "files_included": len(included),
        "supported_discoveries": corpus_summary.get("supported_count", 0),
    }, indent=2))

if __name__ == "__main__":
    main()
