"""Barrot infinite ingest: papers -> claim triples -> ISI cross-domain -> MMI ledger."""
from __future__ import annotations
import argparse, hashlib, json, re, sys, time, urllib.parse, urllib.request
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Any
from barrot_agent.ingestion.mmi_ledger import MMILedger

ROOT = Path(".")
BARROT = ROOT / ".barrot" / "science" / "barrot"
BARROT.mkdir(parents=True, exist_ok=True)
LEDGER = ROOT / ".barrot" / "mmi" / "execution_ledger.jsonl"

MECH: dict[str, tuple[str, ...]] = {
    "feedback_loop": ("feedback", "amplif", "damp", "stabiliz", "gain", "error", "reinforc", "homeostasis", "congestion"),
    "contagion": ("spread", "transmi", "infect", "contagio", "propagat", "epidemic", "rumor", "diffus", "percolat"),
    "selection": ("select", "competit", "surviv", "fitness", "advantage", "eliminat", "triage"),
    "threshold_transition": ("threshold", "critical", "phase transition", "tipping", "bifurcat", "regime change", "onset"),
    "coupling": ("coupl", "synchro", "entrain", "resonan", "coher", "phase-lock", "mutual influence"),
    "flow": ("flow", "flux", "transport", "current", "gradient", "drift", "channel", "conduit", "advect"),
    "homeostasis": ("homeost", "setpoint", "set-point", "regulat", "equilib", "buffer", "resilien", "self-correct"),
    "cascade": ("cascade", "chain reaction", "avalanche", "domino", "runaway", "failure propagation", "cascading"),
    "bifurcation": ("bifurcat", "symmetry break", "branch", "diverge", "pitchfork", "split"),
    "hysteresis": ("hysteresis", "path-depend", "lock-in", "irrevers", "memory", "latch", "history-depend"),
}

FAMILY: dict[str, tuple[str, ...]] = {
    "biology": ("biology", "ecology", "epidemiology", "medicine", "neuroscience"),
    "physics": ("physics", "mathematics", "chemistry", "materials"),
    "social": ("sociology", "psychology", "economics", "political_science"),
    "engineering": ("engineering", "computer_science", "control_theory", "systems"),
}

DIST: dict[tuple[str, str], float] = {
    ("biology", "physics"): 0.7, ("biology", "social"): 0.6,
    ("biology", "engineering"): 0.7, ("physics", "social"): 0.8,
    ("physics", "engineering"): 0.2, ("social", "engineering"): 0.6,
}

@dataclass(frozen=True)
class Claim:
    subject: str
    predicate: str
    object: str
    domain: str
    mechanism: str
    source_id: str
    signature: str
    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

def _family(domain: str) -> str:
    d = (domain or "").lower().strip()
    for fam, members in FAMILY.items():
        if d == fam or d in members:
            return fam
    return "other"

def semantic_distance(a: str, b: str) -> float:
    fa, fb = _family(a), _family(b)
    if fa == fb: return 0.0
    if fa == "other" or fb == "other": return 0.5
    key = (fa, fb) if (fa, fb) in DIST else (fb, fa)
    return DIST.get(key, 0.5)

def classify_mechanism(text: str) -> str:
    t = (text or "").lower()
    best, score = "unknown", 0
    for name, keywords in MECH.items():
        hits = sum(1 for k in keywords if k in t)
        if hits > score: best, score = name, hits
    return best if score > 0 else "unknown"

VERBS = (r"causes|leads to|drives|results in|triggers|inhibits|suppresses|"
         r"blocks|prevents|increases|decreases|reduces|requires|"
         r"correlates with|is associated with")
PAT = re.compile(
    r"(?P<s>[A-Za-z][\w\-\s]{1,60}?)\s+(?P<p>" + VERBS + r")\s+"
    r"(?P<o>[A-Za-z][\w\-\s]{1,60}?)(?:[.;,]\s|$)", re.I)

def extract_claims(text: str, domain: str, source_id: str) -> list[Claim]:
    out: list[Claim] = []
    for sent in re.split(r"(?<=[.!?])\s+", (text or "").strip()):
        for m in PAT.finditer(sent):
            subj = m.group("s").strip()
            pred = m.group("p").strip().lower()
            obj = m.group("o").strip()
            if not subj or not obj: continue
            mech = classify_mechanism(f"{subj} {pred} {obj}")
            sig = hashlib.sha256(f"{subj}|{pred}|{obj}|{domain}".encode()).hexdigest()[:16]
            out.append(Claim(subj, pred, obj, domain, mech, source_id, sig))
    out.extend(_mechanism_sentence_claims(text, domain, source_id))
    seen = set(); dedup = []
    for c in out:
        if c.signature not in seen:
            seen.add(c.signature); dedup.append(c)
    return dedup

def mechanism_alignment(a: Claim, b: Claim) -> float:
    same = 1.0 if (a.mechanism == b.mechanism and a.mechanism != "unknown") else 0.0
    pred = 1.0 if a.predicate == b.predicate else 0.0
    ka = {k for k in MECH.get(a.mechanism, ()) if k in f"{a.subject} {a.object}".lower()}
    kb = {k for k in MECH.get(b.mechanism, ()) if k in f"{b.subject} {b.object}".lower()}
    union = ka | kb
    jacc = len(ka & kb) / len(union) if union else 0.0
    raw = 0.6 * same + 0.15 * pred + 0.25 * jacc
    if not same: raw = min(raw, 0.35)
    return round(raw, 4)

def isi_score(a: Claim, b: Claim) -> dict[str, Any]:
    mas = mechanism_alignment(a, b)
    dist = semantic_distance(a.domain, b.domain)
    gated = mas if mas >= 0.5 else 0.0
    rarity = 1.0 + 0.5 * dist
    isi = dist * gated * rarity / 1.5
    return {"isi": round(isi, 4), "mas": mas, "semantic_distance": dist,
            "same_mechanism": a.mechanism == b.mechanism and a.mechanism != "unknown",
            "mechanism": a.mechanism if a.mechanism == b.mechanism else f"{a.mechanism}|{b.mechanism}"}

def _abstract(inv) -> str:
    if not inv: return ""
    pos = sorted((i, w) for w, idxs in inv.items() for i in idxs)
    return " ".join(w for _, w in pos)

def _openalex(query: str, per_page: int = 5) -> list[dict[str, Any]]:
    params = {"search": query, "per-page": per_page, "mailto": "barrot@localhost"}
    url = "https://api.openalex.org/works?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": "barrot-barrot/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            data = json.load(r)
    except Exception as exc:
        print(f"openalex error {query!r}: {exc}", file=sys.stderr)
        return []
    out = []
    for w in data.get("results", []):
        pt = w.get("primary_topic") or {}
        field = (pt.get("field") or {}).get("display_name") or "general"
        out.append({
            "title": w.get("title") or "",
            "abstract": _abstract(w.get("abstract_inverted_index")),
            "source_id": (w.get("doi") or w.get("id") or "").replace("https://doi.org/", ""),
            "domain": field.lower(),
            "year": w.get("publication_year"),
            "url": w.get("id"),
        })
    return out

def ingest_query(query: str, per_page: int = 5) -> list[Claim]:
    records = _openalex(query, per_page)
    claims: list[Claim] = []
    with (BARROT / "corpus.jsonl").open("a", encoding="utf-8") as fh:
        for rec in records:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
            claims.extend(extract_claims(f"{rec['title']}. {rec['abstract']}", rec["domain"], rec["source_id"]))
    return claims

def rank_pairs(claims: list[Claim], min_isi: float = 0.25) -> list[dict[str, Any]]:
    items = list({c.signature: c for c in claims}.values())
    pairs = []
    for i, a in enumerate(items):
        for b in items[i + 1:]:
            if a.domain == b.domain: continue
            if "unknown" in (a.mechanism, b.mechanism): continue
            r = isi_score(a, b)
            if r["isi"] < min_isi: continue
            pairs.append({"a": a.to_dict(), "b": b.to_dict(), **r})
    pairs.sort(key=lambda x: -x["isi"])
    return pairs

def make_hypothesis(pair: dict[str, Any]) -> dict[str, Any]:
    a, b, mech = pair["a"], pair["b"], pair["mechanism"]
    text = (f"{mech} in {a['domain']} ({a['subject']} {a['predicate']} {a['object']}) "
            f"maps to {b['domain']} ({b['subject']} {b['predicate']} {b['object']})")
    sig = hashlib.sha256(text.encode()).hexdigest()[:16]
    payload = {
        "hypothesis_signature": sig, "hypothesis": text,
        "iv": {"name": "cross_domain", "levels": [a["domain"], b["domain"]]},
        "domain": "science", "source": "barrot_infinite_ingest",
        "mechanism": mech, "isi": pair["isi"], "mas": pair["mas"],
        "semantic_distance": pair["semantic_distance"],
        "provenance": [a["source_id"], b["source_id"]],
        "falsification_test": (f"If {mech} transports, {b['subject']} should {b['predicate']} "
                               f"{b['object']} in {b['domain']}; falsified if sandbox shows no effect."),
        "status": "proposed",
    }
    payload["proposal_hash"] = hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return payload

def _append_proposal(payload: dict[str, Any]) -> str:
    for ledger, tag in ((LEDGER, "main"), (BARROT / "barrot_mmi.jsonl", "barrot")):
        try:
            MMILedger(ledger).append("EXPERIMENT_PROPOSED", payload)
            return tag
        except Exception:
            continue
    return "file-only"

def run_cycle(queries, per_page=5, min_isi=0.25, top_n=5, sandbox=False) -> dict[str, Any]:
    claims: list[Claim] = []
    for q in queries:
        claims.extend(ingest_query(q, per_page))
    pairs = rank_pairs(claims, min_isi)
    seen_pairs = set()
    deduped = []
    for p in pairs:
        key = tuple(sorted([p["a"]["source_id"], p["b"]["source_id"]]))
        if key in seen_pairs:
            continue
        seen_pairs.add(key)
        deduped.append(p)
        if len(deduped) >= top_n:
            break
    proposals = [make_hypothesis(p) for p in deduped]
    with (BARROT / "proposals.jsonl").open("a", encoding="utf-8") as fh:
        for p in proposals:
            fh.write(json.dumps(p, ensure_ascii=False) + "\n")
            _append_proposal(p)
    summary = {"queries": queries, "n_claims": len(claims), "n_pairs": len(pairs),
               "n_proposals": len(proposals), "top_pairs": pairs[:top_n], "proposals": proposals}
    if sandbox:
        try:
            from barrot_agent.science.sandbox_refiner import run_sandboxed_flywheel
            summary["sandbox"] = run_sandboxed_flywheel(workspace=str(ROOT), max_cycles=1, base_trials=5, promote=False)
        except Exception as exc:
            summary["sandbox_error"] = str(exc)
    (BARROT / "last_cycle.json").write_text(json.dumps(summary, indent=2, default=str), encoding="utf-8")
    return summary

def next_queries(queries, pairs):
    extra = [f"{p['mechanism'].replace('_', ' ')} {p['a']['domain']} {p['b']['domain']}" for p in pairs[:5]]
    out = []
    for q in extra + list(queries):
        if q not in out: out.append(q)
    return out[:12]

def main() -> None:
    ap = argparse.ArgumentParser(description="Barrot infinite ingest / cross-domain loop")
    ap.add_argument("--queries", default="feedback loop stability, contagion network, threshold transition")
    ap.add_argument("--cycles", type=int, default=1, help="0 = infinite")
    ap.add_argument("--per-page", type=int, default=5)
    ap.add_argument("--min-isi", type=float, default=0.25)
    ap.add_argument("--top", type=int, default=5)
    ap.add_argument("--sandbox", action="store_true")
    ap.add_argument("--sleep", type=int, default=60)
    args = ap.parse_args()
    queries = [q.strip() for q in args.queries.split(",") if q.strip()]
    cycle = 0
    while True:
        s = run_cycle(queries, per_page=args.per_page, min_isi=args.min_isi, top_n=args.top, sandbox=args.sandbox)
        print(json.dumps({"cycle": cycle + 1, "queries": queries, "n_claims": s["n_claims"],
                          "n_pairs": s["n_pairs"], "n_proposals": s["n_proposals"],
                          "top_isi": [p["isi"] for p in s["top_pairs"][:3]]}, indent=2))
        cycle += 1
        if args.cycles and cycle >= args.cycles: break
        queries = next_queries(queries, s["top_pairs"])
        time.sleep(args.sleep)



def _mechanism_sentence_claims(text: str, domain: str, source_id: str) -> list[Claim]:
    """Fallback: emit a claim for each sentence that mentions a mechanism keyword.
    Handles passive-voice / compound-sentence abstracts the strict regex misses."""
    out: list[Claim] = []
    for sent in re.split(r"(?<=[.!?])\s+", (text or "").strip()):
        if not sent.strip() or len(sent) < 20:
            continue
        low = sent.lower()
        mech = "unknown"
        matched_kw = ""
        for name, keywords in MECH.items():
            for kw in keywords:
                if kw in low:
                    mech, matched_kw = name, kw
                    break
            if mech != "unknown":
                break
        if mech == "unknown":
            continue
        idx = low.find(matched_kw)
        subj = sent[:max(20, idx)].strip()[:80] or sent[:80]
        # reject sentence-fragment subjects
        if len(subj.split()) < 3 or subj.lower().startswith(("from ", "by ", "the ", "in ", "of ", "this ", "these ")):
            continue
        obj = sent[idx + len(matched_kw):].strip()[:80] or sent[-80:]
        sig = hashlib.sha256(f"{subj}|{matched_kw}|{obj}|{domain}".encode()).hexdigest()[:16]
        out.append(Claim(subj, f"involves_{matched_kw}", obj, domain, mech, source_id, sig))
    return out


if __name__ == "__main__":
    main()
