import pathlib

p = pathlib.Path("scripts/ask_barrot.py")
src = p.read_text(encoding="utf-8")

loader_fn = '''
def load_repo_capabilities_and_discoveries():
    """Load verified repository capability manifest and supported sandbox discoveries."""
    sections = []
    manifest_path = Path("brain_corpus/repo_capabilities_manifest.json")
    if manifest_path.exists():
        try:
            sections.append(
                "\\n\\nVerified repository capability manifest (brain_corpus/repo_capabilities_manifest.json):\\n"
                + manifest_path.read_text(encoding="utf-8")[:4000]
            )
        except Exception:
            pass

    disc_path = Path("brain_corpus/sandbox_cognition_discoveries.json")
    if disc_path.exists():
        try:
            data = json.loads(disc_path.read_text(encoding="utf-8"))
            records = data.get("supported_records", [])
            if records:
                sections.append(
                    "\\n\\nVerified supported sandbox cognition discoveries (brain_corpus/sandbox_cognition_discoveries.json):\\n"
                    + json.dumps(records[-6:], indent=2)[:4000]
                )
        except Exception:
            pass
    return "".join(sections)
'''

anchor = "def load_xrp_intelligence_status():"
call_anchor = "        + load_platform_capability_map()"
call_replacement = (
    "        + load_platform_capability_map()\n"
    "        + load_repo_capabilities_and_discoveries()"
)

if "def load_repo_capabilities_and_discoveries" in src:
    print("Already patched scripts/ask_barrot.py")
elif anchor not in src or call_anchor not in src:
    raise RuntimeError("Could not locate anchors in scripts/ask_barrot.py")
else:
    src = src.replace(anchor, loader_fn + "\n\n" + anchor, 1)
    src = src.replace(call_anchor, call_replacement, 1)
    p.write_text(src, encoding="utf-8")
    print("Patched scripts/ask_barrot.py successfully.")
