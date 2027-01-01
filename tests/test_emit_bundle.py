import hashlib
import json
import subprocess
import sys
import tarfile
from pathlib import Path

def test_emit_bundle_creates_verified_archive():
    repo_root = Path(__file__).resolve().parent.parent
    subprocess.run([sys.executable, str(repo_root / "scripts/emit_bundle.py")], cwd=repo_root, check=True)

    manifest_path = repo_root / "memory-bundles/latest_bundle_manifest.json"
    assert manifest_path.exists()
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

    archive_path = repo_root / manifest["archive_file"]
    assert archive_path.exists()
    assert tarfile.is_tarfile(archive_path)

    digest = hashlib.sha256(archive_path.read_bytes()).hexdigest()
    assert digest == manifest["archive_sha256"]
    assert (repo_root / "BARROT_TAKEOVER_BUNDLE.md").exists()
