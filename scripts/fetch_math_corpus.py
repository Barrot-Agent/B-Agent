"""Fetch a real mathematical corpus and convert it to the MathNode schema.

Source: ProofNet (MIT), a public benchmark of formal Lean theorem statements.
Dependencies are Mathlib import/open identifiers and may not appear as nodes
in this theorem-only sample. Only the standard library is used. If the fetch
or validation fails, the script exits non-zero and never writes fabricated
data.
"""

import hashlib
import json
import re
import sys
import urllib.error
import urllib.request
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]
SOURCE_URL = (
    "https://huggingface.co/datasets/hoskinson-center/proofnet/"
    "resolve/main/valid.jsonl"
)
SOURCE_LICENSE = "MIT"
OUTPUT_PATH = _REPO_ROOT / "data" / "math_corpus_real_sample.json"
MAX_BYTES = 2_000_000
TIMEOUT_SECONDS = 30
MIN_NODES = 20


class MathCorpusFetchError(RuntimeError):
    """Raised when the corpus cannot be fetched or validated."""


def _fetch(url: str | None = None) -> bytes:
    target = SOURCE_URL if url is None else url
    request = urllib.request.Request(
        target, headers={"User-Agent": "Barrot-MathCorpus/1.0"}
    )
    with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
        status = getattr(response, "status", 200)
        if status != 200:
            raise MathCorpusFetchError(f"unexpected HTTP status {status}")
        raw = response.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise MathCorpusFetchError(f"response exceeds {MAX_BYTES} bytes")
    return raw


def _clean_id(raw_id: str) -> str:
    cleaned = re.sub(r"[^0-9A-Za-z_.-]+", "_", raw_id)
    return f"proofnet.{cleaned}"


def _signature(record: dict) -> str:
    text = " ".join(str(record.get("formal_statement", "")).split())
    text = re.sub(
        r"^(?:@\[[^\]]*\]\s*)?(?:private\s+|protected\s+)?(?:theorem|lemma)\s+\S+\s*",
        "",
        text,
    )
    text = text.rsplit(":=", 1)[0].strip().lstrip(":").strip()
    if not text:
        text = " ".join(str(record.get("nl_statement", "")).split())
    return text


def _deps(header: str) -> list[str]:
    deps: set[str] = set()
    for line in header.splitlines():
        line = line.strip()
        if line.startswith("import "):
            for name in line[len("import "):].split():
                deps.add(f"import:{name}")
        elif line.startswith("open_locale "):
            for name in line[len("open_locale "):].split():
                deps.add(f"locale:{name}")
        elif line.startswith("open "):
            rest = line[len("open "):].strip()
            if rest.startswith("scoped "):
                for name in rest[len("scoped "):].split():
                    deps.add(f"locale:{name}")
            else:
                for name in rest.split():
                    deps.add(f"namespace:{name}")
    return sorted(deps)


def _parse(raw: bytes) -> tuple[list[dict], Counter]:
    nodes: list[dict] = []
    skipped = 0
    domains: Counter = Counter()
    seen: set[str] = set()

    for line in raw.decode("utf-8").splitlines():
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            skipped += 1
            continue
        if not isinstance(record, dict) or not record.get("id"):
            skipped += 1
            continue

        node_id = _clean_id(str(record["id"]))
        if node_id in seen:
            skipped += 1
            continue
        seen.add(node_id)

        domain = str(record["id"]).split("|", 1)[0].strip() or "proofnet"
        nodes.append({
            "id": node_id,
            "domain": domain,
            "signature": _signature(record),
            "deps": _deps(str(record.get("src_header", ""))),
        })
        domains[domain] += 1

    nodes.sort(key=lambda node: node["id"])
    return nodes, domains


def _write(nodes: list[dict]) -> None:
    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = OUTPUT_PATH.with_suffix(".json.tmp")
    tmp.write_text(
        json.dumps(nodes, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    tmp.replace(OUTPUT_PATH)


def main() -> int:
    try:
        raw = _fetch()
    except (urllib.error.URLError, TimeoutError, OSError, MathCorpusFetchError) as exc:
        print(f"FETCH_FAILED: {type(exc).__name__}: {exc}")
        return 1

    try:
        nodes, domains = _parse(raw)
    except (UnicodeDecodeError, ValueError) as exc:
        print(f"PARSE_FAILED: {type(exc).__name__}: {exc}")
        return 1

    if len(nodes) < MIN_NODES:
        print(f"INSUFFICIENT_DATA: extracted {len(nodes)} nodes, need {MIN_NODES}")
        return 1

    _write(nodes)
    print(f"source: {SOURCE_URL}")
    print(f"license: {SOURCE_LICENSE}")
    print(f"retrieved_at: {datetime.now(timezone.utc).isoformat()}")
    print(f"sha256: {hashlib.sha256(raw).hexdigest()}")
    print(f"bytes: {len(raw)}")
    print(f"nodes: {len(nodes)}  domains: {len(domains)}")
    print("domain_counts: " + ", ".join(f"{k}={v}" for k, v in sorted(domains.items())))
    print(f"wrote: {OUTPUT_PATH.relative_to(_REPO_ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
