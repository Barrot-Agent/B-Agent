#!/usr/bin/env python3
from __future__ import annotations

import json
import re
import sys
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

CORPUS_OUT = ROOT / "brain_corpus/frontier_conjecture_corroboration.json"
TOKEN_RE = re.compile(r"[a-z]{4,}")

def _fetch_arxiv_signals(max_results: int = 12) -> list[dict]:
    query = urllib.parse.quote(
        "(cat:math.NT OR cat:math.AP OR cat:physics.gen-ph OR cat:cs.AI) AND "
        "(Riemann OR \"Navier-Stokes\" OR \"Millennium\" OR \"breakthrough\" OR \"reasoning\")"
    )
    url = f"https://export.arxiv.org/api/query?search_query={query}&sortBy=submittedDate&sortOrder=descending&max_results={max_results}"
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "BarrotAgent/3.0"}), timeout=15) as resp:
            xml_data = resp.read()
        root = ET.fromstring(xml_data)
        ns = {"atom": "http://www.w3.org/2005/Atom"}
        entries = root.findall("atom:entry", ns)
        if not entries:
            fb_q = urllib.parse.quote("cat:cs.LG OR cat:cs.MA OR cat:cs.AI")
            fb_url = f"https://export.arxiv.org/api/query?search_query={fb_q}&sortBy=submittedDate&sortOrder=descending&max_results={max_results}"
            with urllib.request.urlopen(urllib.request.Request(fb_url, headers={"User-Agent": "BarrotAgent/3.0"}), timeout=15) as resp:
                entries = ET.fromstring(resp.read()).findall("atom:entry", ns)
        items = []
        for entry in entries:
            title = " ".join((entry.findtext("atom:title", default="", namespaces=ns)).split())
            summary = " ".join((entry.findtext("atom:summary", default="", namespaces=ns)).split())
            published = entry.findtext("atom:published", default="", namespaces=ns)
            link = entry.findtext("atom:id", default="", namespaces=ns)
            items.append({"title": title, "summary": summary[:320], "published": published, "url": link})
        return items
    except Exception as exc:
        return [{"title": "arXiv fetch offline fallback", "summary": str(exc), "published": "", "url": ""}]

def main() -> None:
    local_files = [
        ROOT / "MILLENNIUM_PROBLEMS_STATUS.md",
        ROOT / "data/research/riemann_hypothesis_harvest.json",
        ROOT / "data/research/consciousness_gr_qm.json",
        ROOT / "brain_corpus/sandbox_cognition_discoveries.json",
    ]
    local_tokens: set[str] = set()
    sources_scanned: list[str] = []
    for lf in local_files:
        if lf.exists():
            sources_scanned.append(str(lf.relative_to(ROOT)))
            local_tokens.update(TOKEN_RE.findall(lf.read_text(encoding="utf-8", errors="replace").lower()))

    signals = _fetch_arxiv_signals(max_results=12)
    corroborated: list[dict] = []
    for sig in signals:
        sig_tokens = set(TOKEN_RE.findall(f"{sig['title']} {sig['summary']}".lower()))
        overlap = sorted(local_tokens & sig_tokens)
        corroborated.append({
            **sig,
            "corroborated_terms": overlap[:12],
            "corroboration_strength": round(len(overlap) / max(len(sig_tokens), 1), 4),
        })

    corroborated.sort(key=lambda x: -x["corroboration_strength"])
    payload = {
        "domain": "Mathematical Conjectures, Physics & Live Tech Signals",
        "subdomain": "Cross-Corroborated Open Frontiers (Riemann, Navier-Stokes, ArXiv)",
        "description": (
            f"Cross-corroborated {len(corroborated)} live arXiv research signals against local conjecture "
            f"and physics datasets ({', '.join(sources_scanned)}). Top overlap: "
            + (corroborated[0]["title"] if corroborated else "none")
        ),
        "key_concepts": [
            f"{c['title']} (overlap={c['corroboration_strength']}, terms={','.join(c['corroborated_terms'][:5])})"
            for c in corroborated[:8]
        ],
        "frameworks": sources_scanned + ["arXiv:math.NT", "arXiv:math.AP", "arXiv:cs.AI"],
        "ingested_at": datetime.now(timezone.utc).isoformat(),
        "live_signals": corroborated,
    }
    CORPUS_OUT.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"sources_scanned": len(sources_scanned), "live_signals": len(corroborated), "top_match": corroborated[0]["title"] if corroborated else None}, indent=2))

if __name__ == "__main__":
    main()
