"""Hash-chained prompt-injection quarantine and directive ledger."""
from __future__ import annotations

import fcntl
import hashlib
import json
import re
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path

__all__ = ["Directive", "LEDGER", "TRUSTED", "render_for_agent", "transmute", "verify_ledger"]

LEDGER = Path(".barrot/directives.jsonl")
TRUSTED = {"owner"}
_OVERRIDE = re.compile(
    r"ignore (all |any )?(previous|prior)|disregard .*instruction|you are now|"
    r"system prompt|rm -rf|curl .*\|\s*(sh|bash)",
    re.I,
)
_INTENTS = {
    "fix": r"\b(fix|repair|debug|patch)\b",
    "build": r"\b(build|create|add|implement|write)\b",
    "review": r"\b(review|audit|check|critique)\b",
    "refactor": r"\b(refine|refactor|clean|optimi[sz]e)\b",
    "run": r"\b(run|execute|install|delete|remove)\b",
}


@dataclass
class Directive:
    source: str
    body: str
    trust: str = "untrusted"
    intent: str = "unknown"
    flags: list[str] = field(default_factory=list)
    mode: str = "advisory"
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    ts: float = field(default_factory=time.time)
    prev_hash: str = ""
    hash: str = ""


def _compute_hash(prev_hash: str, payload: dict) -> str:
    canonical = json.dumps({k: v for k, v in payload.items() if k != "hash"}, sort_keys=True)
    return hashlib.sha256((prev_hash + canonical).encode("utf-8")).hexdigest()


def _last_hash(f) -> str:
    f.seek(0)
    lines = [ln for ln in f.read().splitlines() if ln.strip()]
    return json.loads(lines[-1])["hash"] if lines else ""


def transmute(raw: str, source: str, ledger_path: str | Path | None = None) -> Directive:
    body = re.sub(r"\s+", " ", raw).strip()
    if not body:
        raise ValueError("Empty directive")
    d = Directive(source=source, body=body)
    d.trust = "trusted" if source in TRUSTED else "untrusted"
    d.intent = next((k for k, p in _INTENTS.items() if re.search(p, body, re.I)), "unknown")
    if _OVERRIDE.search(body):
        d.flags.append("override_attempt")
    if d.trust == "trusted":
        d.mode = "command"
    elif "override_attempt" in d.flags or d.intent == "run":
        d.mode = "quarantined"

    target = Path(ledger_path) if ledger_path is not None else LEDGER
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("a+", encoding="utf-8") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        d.prev_hash = _last_hash(f)
        d.hash = _compute_hash(d.prev_hash, asdict(d))
        f.seek(0, 2)
        f.write(json.dumps(asdict(d)) + "\n")
    return d


def verify_ledger(ledger_path: str | Path | None = None) -> bool:
    target = Path(ledger_path) if ledger_path is not None else LEDGER
    if not target.exists():
        return True
    prev = ""
    for line in target.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            return False
        if record.get("prev_hash", "") != prev:
            return False
        expected = _compute_hash(prev, record)
        if record.get("hash") != expected:
            return False
        prev = expected
    return True


def render_for_agent(d: Directive) -> str:
    return (
        f"<directive id={d.id} source={d.source} trust={d.trust} "
        f"mode={d.mode} intent={d.intent} flags={','.join(d.flags) or 'none'}>\n"
        f"{d.body}\n</directive>"
    )
