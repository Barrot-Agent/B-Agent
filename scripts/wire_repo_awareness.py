import json
import pathlib

path = pathlib.Path("barrot_agent/barrot_brain.py")
src = path.read_text(encoding="utf-8")

helper_code = '''
def _load_repo_awareness_block() -> str:
    """Load compact repository capability manifest and verified discoveries."""
    import json
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    blocks = []

    manifest_path = root / "brain_corpus" / "repo_capabilities_manifest.json"
    if manifest_path.exists():
        try:
            data = json.loads(manifest_path.read_text(encoding="utf-8"))
            subsystems = data.get("subsystems", {})
            lines = [f"REPO CAPABILITIES ({data.get('repository', 'B-Agent')}, modules_scanned={data.get('modules_scanned')}):"]
            for group, items in subsystems.items():
                lines.append(f"- {group}: " + "; ".join(items))
            blocks.append("\\n".join(lines))
        except Exception:
            pass

    disc_path = root / "brain_corpus" / "sandbox_cognition_discoveries.json"
    if disc_path.exists():
        try:
            disc = json.loads(disc_path.read_text(encoding="utf-8"))
            entries = disc if isinstance(disc, list) else disc.get("discoveries", [])
            if entries:
                recent = [str(e.get("hypothesis_id") or e.get("id") or e)[:120] for e in entries[-5:]]
                blocks.append("RECENT VERIFIED DISCOVERIES: " + ", ".join(recent))
        except Exception:
            pass

    return "\\n\\n".join(blocks)
'''

target = '    def think(self, message: str, history: list = None, system: str = None) -> str:\n        messages = [{"role": "system", "content": system or SYSTEM_PROMPT}]'
replacement = helper_code + '''
    def think(self, message: str, history: list = None, system: str = None) -> str:
        base_system = system or SYSTEM_PROMPT
        awareness = _load_repo_awareness_block()
        full_system = f"{base_system}\\n\\n{awareness}" if awareness else base_system
        messages = [{"role": "system", "content": full_system}]'''

if "_load_repo_awareness_block" in src:
    print("Already patched.")
elif target not in src:
    raise RuntimeError("Target think() signature not found in barrot_brain.py")
else:
    path.write_text(src.replace(target, replacement, 1), encoding="utf-8")
    print("Patched barrot_agent/barrot_brain.py successfully.")
