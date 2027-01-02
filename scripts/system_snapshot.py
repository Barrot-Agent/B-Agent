#!/usr/bin/env python3
"""Emit a read-only, secret-safe snapshot of the current Barrot system.

Purpose
-------
Give an independent reviewer (human or another model) the exact state of this
checkout without granting it execution, network access, or credentials. Every
field is derived from files in the working tree or from read-only ``git``
queries; nothing is executed, installed, or mutated.

Guarantees
----------
* No network access and no repository code execution.
* No secret values: environment variables are reported only as set/unset, and
  every emitted string passes through a redaction pass before printing.
* Deterministic ordering. ``--deterministic`` also removes timestamps so two
  runs on an unchanged tree are byte-identical.
* Paths are repository-relative; absolute host paths are never emitted.

Usage
-----
    python scripts/system_snapshot.py                    # Markdown to stdout
    python scripts/system_snapshot.py --format json      # JSON to stdout
    python scripts/system_snapshot.py --deterministic    # stable output
    python scripts/system_snapshot.py --output /tmp/snapshot.json --format json

Exit status is 0 when a snapshot was produced, 2 on an unusable invocation.
A snapshot that cannot inspect a section reports the reason in that section;
it does not fail the run.
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import os
import platform
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

FORMAT_ID = "barrot-system-snapshot/1"
MAX_DIRTY_ENTRIES = 200
MAX_TREE_FILES = 200_000
GIT_TIMEOUT = 15
EXCLUDED_DIRS = {
    ".git",
    ".hg",
    ".svn",
    "build",
    "dist",
    "node_modules",
    ".venv",
    "venv",
    "env",
    "__pycache__",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    ".barrot-backup",
    "site-packages",
    ".tox",
    ".nox",
}
EXCLUDED_SUFFIXES = {".pyc", ".pyo", ".so", ".dylib", ".dll", ".egg-info"}

# Entry points that can reach a provider, a repository, or a shell. The
# snapshot records whether each one crosses the transmutation boundary before
# it can act, because that ordering is the enforceable part of the protocol.
ENTRYPOINTS = (
    "scripts/ask_barrot.py",
    "scripts/barrot_a2a_runner.py",
    "scripts/barrot_agent.py",
    "scripts/barrot_mcp_server.py",
    "b_agent.py",
    "app.py",
    "barrot_agent/smart_agent.py",
)
EXTERNAL_CALL_MARKERS = (
    "requests.post",
    "requests.get",
    "requests.put",
    "requests.request",
    "httpx.get",
    "httpx.post",
    "httpx.Client",
    "httpx.AsyncClient",
    "subprocess.run",
    "subprocess.Popen",
    "subprocess.call",
    "subprocess.check_call",
    "subprocess.check_output",
    "os.system",
    "os.popen",
    "urllib.request.urlopen",
    "build_llm",
    "GitHubRepo",
)

# Only presence is reported. These names are the credential surfaces referenced
# by the checked-in configuration or the documented platform map.
SECRET_ENV_NAMES = (
    "GITHUB_MCP_TOKEN",
    "GH_TOKEN",
    "GITHUB_TOKEN",
    "GROQ_API_KEY",
    "OPENAI_API_KEY",
    "ANTHROPIC_API_KEY",
    "XAI_API_KEY",
    "GOOGLE_API_KEY",
    "GEMINI_API_KEY",
    "CLOUDFLARE_API_TOKEN",
    "CLOUDFLARE_ACCOUNT_ID",
    "BARROT_AGENT_SECRET",
    "BRAIN_SHARED_SECRET",
    "DATABRICKS_TOKEN",
    "HF_TOKEN",
    "KAGGLE_KEY",
    "TELEGRAM_BOT_TOKEN",
)

_SECRET_VALUE_PATTERNS = (
    re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}"),
    re.compile(r"github_pat_[A-Za-z0-9_]{20,}"),
    re.compile(r"(?<![A-Za-z0-9])sk-[A-Za-z0-9_-]{20,}"),
    re.compile(r"xox[baprs]-[A-Za-z0-9-]{10,}"),
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"(?i)bearer[ \t]+[A-Za-z0-9._\-]{16,}"),
)

_URL_USERINFO = re.compile(r"(?P<scheme>[a-z][a-z0-9+.-]*://)[^/@\s]+@")


# ---------------------------------------------------------------------------
# Safety helpers
# ---------------------------------------------------------------------------


def redact_url(value: str) -> str:
    """Drop userinfo from a URL; never echo a credential embedded in one."""
    return _URL_USERINFO.sub(r"\g<scheme>", value)


def redact_secrets(text: str, env: Mapping[str, str] | None = None) -> str:
    """Remove environment values and recognisable credential shapes.

    The function is deliberately belt-and-braces: the snapshot never reads a
    credential into a field, and this pass also scrubs accidental leaks.
    """
    environment = os.environ if env is None else env
    for name in SECRET_ENV_NAMES:
        value = environment.get(name, "")
        if value and len(value) >= 8:
            text = text.replace(value, f"[REDACTED:{name}]")
    for pattern in _SECRET_VALUE_PATTERNS:
        text = pattern.sub("[REDACTED]", text)
    return text


def short_hash(value: bytes) -> str:
    return "sha256:" + hashlib.sha256(value).hexdigest()


# ---------------------------------------------------------------------------
# Collectors
# ---------------------------------------------------------------------------


def _git(root: Path, *args: str) -> tuple[int, str]:
    try:
        completed = subprocess.run(
            ["git", "-C", str(root), *args],
            capture_output=True,
            text=True,
            timeout=GIT_TIMEOUT,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return 1, f"{type(exc).__name__}: {exc}"
    return completed.returncode, completed.stdout


def collect_git(root: Path) -> dict[str, Any]:
    code, inside = _git(root, "rev-parse", "--is-inside-work-tree")
    if code != 0 or inside.strip() != "true":
        return {"available": False, "reason": "not a git work tree"}

    def value(*args: str) -> str | None:
        rc, out = _git(root, *args)
        return out.strip() if rc == 0 else None

    status_code, status_out = _git(root, "status", "--porcelain=v1", "-z")
    entries: list[dict[str, str]] = []
    staged = modified = untracked = 0
    if status_code == 0:
        for raw in status_out.split("\0"):
            if not raw or len(raw) < 4:
                continue
            code_part, path = raw[:2], raw[3:]
            if code_part == "??":
                untracked += 1
            elif code_part[0] not in (" ", "?"):
                staged += 1
            else:
                modified += 1
            if len(entries) < MAX_DIRTY_ENTRIES:
                entries.append({"status": code_part, "path": path})

    ahead = behind = None
    rc, counts = _git(root, "rev-list", "--left-right", "--count", "HEAD...@{upstream}")
    if rc == 0 and counts.strip():
        parts = counts.split()
        if len(parts) == 2:
            ahead, behind = int(parts[0]), int(parts[1])

    origin = value("remote", "get-url", "origin")

    return {
        "available": True,
        "branch": value("rev-parse", "--abbrev-ref", "HEAD"),
        "head": value("rev-parse", "HEAD"),
        "head_subject": value("log", "-1", "--format=%s"),
        "head_date": value("log", "-1", "--format=%cI"),
        "origin_url": redact_url(origin) if origin else None,
        "ahead": ahead,
        "behind": behind,
        "dirty": {
            "count": staged + modified + untracked,
            "staged": staged,
            "modified": modified,
            "untracked": untracked,
            "entries": entries,
            "truncated": (staged + modified + untracked) > len(entries),
        },
    }


def _skip(relative: Path) -> bool:
    if any(part in EXCLUDED_DIRS for part in relative.parts):
        return True
    return relative.suffix in EXCLUDED_SUFFIXES


def collect_tree(root: Path) -> dict[str, Any]:
    by_top: dict[str, dict[str, int]] = {}
    total_files = 0
    total_bytes = 0
    truncated = False
    for directory, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in EXCLUDED_DIRS)
        for name in sorted(filenames):
            path = Path(directory) / name
            try:
                relative = path.relative_to(root)
            except ValueError:
                continue
            if _skip(relative) or name.endswith(".egg-info"):
                continue
            try:
                size = path.stat().st_size
            except OSError:
                continue
            top = relative.parts[0] if len(relative.parts) > 1 else "."
            bucket = by_top.setdefault(top, {"files": 0, "bytes": 0})
            bucket["files"] += 1
            bucket["bytes"] += size
            total_files += 1
            total_bytes += size
            if total_files >= MAX_TREE_FILES:
                truncated = True
                break
        if truncated:
            break
    return {
        "total_files": total_files,
        "total_bytes": total_bytes,
        "truncated": truncated,
        "by_top_level": [
            {"name": name, "files": bucket["files"], "bytes": bucket["bytes"]}
            for name, bucket in sorted(by_top.items())
        ],
    }


def collect_packages(root: Path) -> list[dict[str, Any]]:
    packages: list[dict[str, Any]] = []
    base = root / "barrot_agent"
    if not base.is_dir():
        return packages
    for directory in sorted(p for p in base.iterdir() if p.is_dir()):
        if directory.name in EXCLUDED_DIRS:
            continue
        files = sorted(directory.rglob("*.py"))
        if not files:
            continue
        lines = 0
        for path in files:
            try:
                lines += len(path.read_text(encoding="utf-8", errors="replace").splitlines())
            except OSError:
                continue
        packages.append(
            {
                "name": f"barrot_agent/{directory.name}",
                "modules": len(files),
                "lines": lines,
                "has_init": (directory / "__init__.py").is_file(),
            }
        )
    return packages


def _call_name(node: ast.AST) -> str:
    """Return ``module.function`` for a call target, or ``""``."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        base = _call_name(node.value)
        return f"{base}.{node.attr}" if base else node.attr
    return ""


def _local_external_functions(tree: ast.AST) -> set[str]:
    """Module-level helpers that can reach a direct external call.

    The closure is transitive over module-level function calls (bounded by the
    number of functions), so a wrapper such as ``configure_git() -> run() ->
    subprocess.run`` is classified correctly. Methods are not followed.
    """
    functions = {
        node.name: node
        for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }
    direct: set[str] = set()
    edges: dict[str, set[str]] = {name: set() for name in functions}
    for name, node in functions.items():
        for sub in ast.walk(node):
            if not isinstance(sub, ast.Call):
                continue
            called = _call_name(sub.func)
            if called in EXTERNAL_CALL_MARKERS:
                direct.add(name)
            if isinstance(sub.func, ast.Name) and sub.func.id in functions:
                edges[name].add(sub.func.id)

    external = set(direct)
    changed = True
    while changed:
        changed = False
        for name, callees in edges.items():
            if name in external:
                continue
            if callees & external:
                external.add(name)
                changed = True
    return external


def _external_call_sites(tree: ast.AST) -> list[tuple[int, str]]:
    local = _local_external_functions(tree)
    sites: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        name = _call_name(node.func)
        if name in EXTERNAL_CALL_MARKERS or (
            isinstance(node.func, ast.Name) and name in local
        ):
            sites.append((getattr(node, "lineno", 0), name))
    return sorted(sites)


def _admitting_function(tree: ast.AST) -> ast.AST | None:
    """Return the innermost function that calls ``admit(...)``, if any."""
    hits: list[ast.AST] = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for sub in ast.walk(node):
            if isinstance(sub, ast.Call) and _call_name(sub.func).rsplit(".", 1)[-1] == "admit":
                hits.append(node)
                break
    if not hits:
        return None
    return min(
        hits,
        key=lambda node: getattr(node, "end_lineno", 10**9) - getattr(node, "lineno", 0),
    )


def collect_entrypoints(root: Path) -> list[dict[str, Any]]:
    """Describe whether each entry point admits before it can act.

    The ordering is derived from the AST of the admitting function, not from a
    text search: a module-level endpoint constant or an import must not read as
    an earlier external call, and a constructor that can reach the network
    (``GitHubRepo``) must not be ignored.
    """
    found: list[dict[str, Any]] = []
    for relative in ENTRYPOINTS:
        path = root / relative
        if not path.is_file():
            found.append({"path": relative, "exists": False})
            continue
        try:
            source = path.read_text(encoding="utf-8", errors="replace")
            tree = ast.parse(source)
        except (OSError, SyntaxError) as exc:
            found.append(
                {
                    "path": relative,
                    "exists": True,
                    "parse_error": type(exc).__name__,
                    "admits": "admit(" in path.read_text(
                        encoding="utf-8", errors="replace"
                    ),
                }
            )
            continue

        sites = _external_call_sites(tree)
        function = _admitting_function(tree)
        if function is None:
            found.append(
                {
                    "path": relative,
                    "exists": True,
                    "lines": source.count("\n") + 1,
                    "admits": False,
                    "external_call_sites": len(sites),
                    "sha256": short_hash(path.read_bytes()),
                }
            )
            continue

        admit_line = min(
            getattr(sub, "lineno", 0)
            for sub in ast.walk(function)
            if isinstance(sub, ast.Call)
            and _call_name(sub.func).rsplit(".", 1)[-1] == "admit"
        )
        end_line = getattr(function, "end_lineno", 10**9)
        in_scope = [
            (line, name) for line, name in sites if function.lineno <= line <= end_line
        ]
        before = [(line, name) for line, name in in_scope if line < admit_line]
        after = [(line, name) for line, name in in_scope if line > admit_line]
        ordering: bool | None
        if not in_scope:
            ordering = None
        else:
            ordering = not before
        found.append(
            {
                "path": relative,
                "exists": True,
                "lines": source.count("\n") + 1,
                "admits": True,
                "admit_function": getattr(function, "name", None),
                "admit_line": admit_line,
                "external_calls_in_function": [
                    {"line": line, "call": name} for line, name in in_scope[:20]
                ],
                "external_calls_before_admission": [
                    {"line": line, "call": name} for line, name in before[:20]
                ],
                "external_calls_after_admission": len(after),
                "admission_before_external": ordering,
                "sha256": short_hash(path.read_bytes()),
            }
        )
    return found


def _default_record_dir(root: Path) -> Path:
    return root / "results" / "transmutation"


def _default_mmi_path(root: Path) -> Path:
    return root / ".barrot" / "mmi" / "execution_ledger.jsonl"


def _verify_chain(path: Path) -> dict[str, Any]:
    """Verify the append-only hash chain without importing repository code."""
    if not path.is_file():
        return {"exists": False, "lines": 0, "chain_valid": None}
    records: list[dict[str, Any]] = []
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                records.append(json.loads(line))
    except (OSError, json.JSONDecodeError) as exc:
        return {
            "exists": True,
            "lines": None,
            "chain_valid": False,
            "error": type(exc).__name__,
        }
    previous = "0" * 64
    for record in records:
        stored = record.get("record_hash")
        if not stored:
            return {"exists": True, "lines": len(records), "chain_valid": False}
        body = dict(record)
        body.pop("record_hash", None)
        expected = hashlib.sha256(
            json.dumps(body, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        if record.get("previous_hash") != previous or stored != expected:
            return {"exists": True, "lines": len(records), "chain_valid": False}
        previous = stored
    return {"exists": True, "lines": len(records), "chain_valid": True}


def collect_inbound(root: Path) -> dict[str, Any]:
    protocol_path = root / "barrot_agent" / "inbound" / "transmutation.py"
    gate_path = root / "barrot_agent" / "inbound" / "gate.py"
    details: dict[str, Any] = {
        "transmutation_module": str(protocol_path.relative_to(root)),
        "gate_module": str(gate_path.relative_to(root)),
        "protocol_version": None,
        "transformation_version": None,
        "stop_states": [],
        "record_dir": str(_default_record_dir(root).relative_to(root)),
        "records": 0,
        "mmi": {},
        "mmi_events": [],
    }
    for key, path, pattern in (
        ("protocol_version", protocol_path, r'^PROTOCOL_VERSION\s*=\s*"([^"]+)"'),
        (
            "transformation_version",
            protocol_path,
            r'^TRANSFORMATION_VERSION\s*=\s*"([^"]+)"',
        ),
    ):
        if path.is_file():
            match = re.search(pattern, path.read_text(encoding="utf-8"), re.MULTILINE)
            if match:
                details[key] = match.group(1)
    if gate_path.is_file():
        text = gate_path.read_text(encoding="utf-8")
        block = re.search(r"class StopState\(.*?\n\n", text, re.DOTALL)
        if block:
            details["stop_states"] = sorted(set(re.findall(r'=\s*"([A-Z_]+)"', block.group(0))))
    # The stop-state enum lives in the protocol module in current versions.
    if protocol_path.is_file() and not details["stop_states"]:
        try:
            tree = ast.parse(protocol_path.read_text(encoding="utf-8"))
        except SyntaxError:
            tree = None
        for node in getattr(tree, "body", []):
            if not isinstance(node, ast.ClassDef) or node.name != "StopState":
                continue
            states: list[str] = []
            for item in node.body:
                value = None
                if isinstance(item, ast.Assign) and isinstance(item.value, ast.Constant):
                    value = item.value.value
                elif isinstance(item, ast.AnnAssign) and isinstance(item.value, ast.Constant):
                    value = item.value.value
                if isinstance(value, str):
                    states.append(value)
            details["stop_states"] = sorted(set(states))
    record_dir = _default_record_dir(root)
    if record_dir.is_dir():
        details["records"] = sum(1 for _ in record_dir.rglob("*.json"))
    mmi_path = _default_mmi_path(root)
    details["mmi"] = {
        "path": str(mmi_path.relative_to(root)),
        **_verify_chain(mmi_path),
    }
    intake_path = root / "barrot_agent" / "inbound" / "intake.py"
    if intake_path.is_file():
        events = re.findall(
            r'^(MMI_EVENT_[A-Z_]+)\s*=\s*"([^"]+)"',
            intake_path.read_text(encoding="utf-8"),
            re.MULTILINE,
        )
        details["mmi_events"] = [value for _, value in sorted(events)]
    return details


def collect_missions(root: Path) -> list[dict[str, Any]]:
    missions: list[dict[str, Any]] = []
    for relative in (
        "barrot_agent/data/missions/primary_mission.json",
        "data/missions/primary_mission.json",
    ):
        path = root / relative
        if not path.is_file():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            missions.append({"source": relative, "parse_error": True})
            continue
        workstreams = data.get("workstreams")
        missions.append(
            {
                "source": relative,
                "mission_id": data.get("mission_id"),
                "title": data.get("title"),
                "priority": data.get("priority"),
                "status": data.get("status"),
                "workstreams": len(workstreams) if isinstance(workstreams, list) else None,
                "sha256": short_hash(path.read_bytes()),
            }
        )
    return missions


def collect_capabilities(root: Path, head_date: str | None) -> dict[str, Any]:
    path = root / "barrot_capability_audit.json"
    if not path.is_file():
        return {"audit_path": "barrot_capability_audit.json", "exists": False}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {
            "audit_path": "barrot_capability_audit.json",
            "exists": True,
            "parse_error": True,
        }
    gaps = data.get("gaps") or []
    audited_at = data.get("timestamp")
    stale: bool | None = None
    if isinstance(audited_at, str) and head_date:
        stale = audited_at < head_date
    return {
        "audit_path": "barrot_capability_audit.json",
        "exists": True,
        "status": data.get("status"),
        "current_capabilities": data.get("current_capabilities"),
        "target_capabilities": data.get("target_capabilities"),
        "gap_count": len(gaps),
        "gap_names": [
            gap.get("name") for gap in gaps if isinstance(gap, dict) and gap.get("name")
        ],
        "audited_at": audited_at,
        "audit_older_than_head": stale,
        "sha256": short_hash(path.read_bytes()),
    }


def collect_tests(root: Path) -> dict[str, Any]:
    tests_dir = root / "tests"
    files = sorted(tests_dir.glob("test_*.py")) if tests_dir.is_dir() else []
    functions = classes = 0
    for path in files:
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        functions += len(re.findall(r"^\s*def test_", text, re.MULTILINE))
        classes += len(re.findall(r"^class Test", text, re.MULTILINE))
    config_path = root / "pytest.ini"
    config: dict[str, Any] = {}
    if config_path.is_file():
        text = config_path.read_text(encoding="utf-8")
        for key in ("testpaths", "addopts", "python_files"):
            match = re.search(rf"^{key}\s*=\s*(.*)$", text, re.MULTILINE)
            if match:
                value = match.group(1).strip()
                config[key] = value if value else ""
    return {
        "files": len(files),
        "test_functions": functions,
        "test_classes": classes,
        "config": config,
    }


_QUARANTINE_CONDITION = re.compile(
    r"(?m)^[ \t]{2,}if:[ \t]*\$\{\{[ \t]*false[ \t]*\}\}[ \t]*$"
)
_QUARANTINE_NAME = re.compile(r"(?mi)^name:\s*.*quarantin")


def collect_workflows(root: Path) -> dict[str, Any]:
    directory = root / ".github" / "workflows"
    active: list[str] = []
    disabled: list[str] = []
    quarantined: list[str] = []
    if directory.is_dir():
        for path in sorted(directory.iterdir()):
            if not path.name.endswith((".yml", ".yaml", ".yml.disabled", ".yaml.disabled")):
                continue
            if path.name.endswith(".disabled"):
                disabled.append(path.name)
                continue
            active.append(path.name)
            try:
                text = path.read_text(encoding="utf-8")
            except OSError:
                continue
            if _QUARANTINE_CONDITION.search(text) or _QUARANTINE_NAME.search(text):
                quarantined.append(path.name)
    return {
        "active": active,
        "disabled": disabled,
        "quarantined": quarantined,
        "active_count": len(active),
        "disabled_count": len(disabled),
    }


def _env_placeholder(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    match = re.fullmatch(r"\{env:([A-Za-z_][A-Za-z0-9_]*)\}", value)
    return match.group(1) if match else None


def collect_mcp(root: Path) -> dict[str, Any]:
    path = root / "opencode.json"
    if not path.is_file():
        return {"config_path": "opencode.json", "exists": False, "servers": []}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"config_path": "opencode.json", "exists": True, "parse_error": True, "servers": []}
    servers = []
    raw = data.get("mcp", {}).get("servers", {})
    if isinstance(raw, Mapping):
        for name in sorted(raw):
            entry = raw[name] if isinstance(raw[name], Mapping) else {}
            command = entry.get("command")
            command_names = []
            if isinstance(command, list):
                command_names = [
                    Path(str(part)).name for part in command if str(part).strip()
                ]
            env_names: list[str] = []
            environment = entry.get("environment")
            if isinstance(environment, Mapping):
                env_names = sorted(str(key) for key in environment)
            headers = entry.get("headers")
            header_env: list[str] = []
            if isinstance(headers, Mapping):
                for header_value in headers.values():
                    placeholder = _env_placeholder(header_value)
                    if placeholder:
                        header_env.append(placeholder)
            url = entry.get("url")
            host = None
            if isinstance(url, str):
                match = re.match(r"[a-z]+://([^/]+)", url)
                host = match.group(1) if match else None
            servers.append(
                {
                    "name": name,
                    "type": entry.get("type"),
                    "disabled": bool(entry.get("disabled", False)),
                    "command_names": command_names,
                    "env_names": env_names,
                    "header_env_names": sorted(header_env),
                    "url_host": host,
                }
            )
    return {
        "config_path": "opencode.json",
        "exists": True,
        "default_agent": data.get("default_agent"),
        "model": data.get("model"),
        "servers": servers,
    }


def collect_secret_presence() -> dict[str, str]:
    return {name: ("set" if os.environ.get(name) else "unset") for name in SECRET_ENV_NAMES}


def collect_hashes(root: Path) -> dict[str, str]:
    hashes: dict[str, str] = {}
    for relative in (
        "pyproject.toml",
        "opencode.json",
        "AGENTS.md",
        "barrot_agent/inbound/transmutation.py",
        "barrot_agent/inbound/intake.py",
        "barrot_agent/ingestion/mmi_ledger.py",
    ):
        path = root / relative
        if path.is_file():
            hashes[relative] = short_hash(path.read_bytes())
    return hashes


def collect_snapshot(root: Path, *, deterministic: bool = False) -> dict[str, Any]:
    git = collect_git(root)
    snapshot: dict[str, Any] = {
        "format": FORMAT_ID,
        "generated_at": (
            None
            if deterministic
            else datetime.now(timezone.utc).replace(microsecond=0).isoformat()
        ),
        "deterministic": deterministic,
        "python": {
            "version": platform.python_version(),
            "implementation": platform.python_implementation(),
            "platform": platform.system(),
        },
        "git": git,
        "tree": collect_tree(root),
        "packages": collect_packages(root),
        "entrypoints": collect_entrypoints(root),
        "inbound": collect_inbound(root),
        "missions": collect_missions(root),
        "capabilities": collect_capabilities(root, git.get("head_date")),
        "tests": collect_tests(root),
        "workflows": collect_workflows(root),
        "mcp": collect_mcp(root),
        "secrets_present": collect_secret_presence(),
        "hashes": collect_hashes(root),
        "limitations": [
            "Working tree only: uncommitted changes are described, not evaluated.",
            "A present environment variable is not proof of valid credentials.",
            "MCP server entries are configuration; authentication and data flow are not tested.",
            "Quarantined workflows remain disabled by design and are not activated here.",
            "Test counts are static inventory; no test was executed to produce this snapshot.",
            "Capability audit staleness compares timestamps only, not behaviour.",
        ],
    }
    return snapshot


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------


def _yes(value: Any) -> str:
    if value is True:
        return "yes"
    if value is False:
        return "no"
    return "unknown"


def render_markdown(snapshot: Mapping[str, Any]) -> str:
    lines: list[str] = []
    add = lines.append

    add("# Barrot system snapshot")
    add("")
    add(f"Format: `{snapshot['format']}`")
    if snapshot.get("generated_at"):
        add(f"Generated: `{snapshot['generated_at']}`")
    add(f"Python: `{snapshot['python']['version']}` on `{snapshot['python']['platform']}`")
    add("")

    git = snapshot.get("git", {})
    add("## Repository")
    if git.get("available"):
        add(f"- Branch: `{git.get('branch')}`")
        add(f"- HEAD: `{git.get('head')}` — {git.get('head_subject')}")
        add(f"- HEAD date: `{git.get('head_date')}`")
        add(f"- Origin: `{git.get('origin_url')}`")
        ahead, behind = git.get("ahead"), git.get("behind")
        if ahead is not None and behind is not None:
            add(f"- Ahead/behind upstream: {ahead}/{behind}")
        dirty = git.get("dirty", {})
        add(
            f"- Working tree: {dirty.get('count', 0)} change(s) "
            f"({dirty.get('staged', 0)} staged, {dirty.get('modified', 0)} modified, "
            f"{dirty.get('untracked', 0)} untracked)"
        )
        for entry in dirty.get("entries", [])[:25]:
            add(f"  - `{entry['status']}` {entry['path']}")
        if dirty.get("truncated"):
            add("  - … truncated")
    else:
        add(f"- Unavailable: {git.get('reason')}")
    add("")

    tree = snapshot.get("tree", {})
    add("## Size")
    add(f"- Files: {tree.get('total_files', 0)}")
    add(f"- Bytes: {tree.get('total_bytes', 0)}")
    top = tree.get("by_top_level", [])[:12]
    if top:
        add("- Largest top-level entries by file count:")
        for item in sorted(top, key=lambda i: (-i["files"], i["name"]))[:8]:
            add(f"  - `{item['name']}`: {item['files']} files, {item['bytes']} bytes")
    add("")

    inbound = snapshot.get("inbound", {})
    add("## Inbound transmutation")
    add(f"- Protocol: `{inbound.get('protocol_version')}`")
    add(f"- Transformation: `{inbound.get('transformation_version')}`")
    add(f"- Stop states: {', '.join(inbound.get('stop_states') or []) or 'unknown'}")
    add(f"- Durable records: {inbound.get('records')}")
    mmi = inbound.get("mmi", {})
    add(
        f"- MMI ledger `{mmi.get('path')}`: exists={_yes(mmi.get('exists'))}, "
        f"lines={mmi.get('lines')}, chain_valid={_yes(mmi.get('chain_valid'))}"
    )
    add(f"- MMI events: {', '.join(inbound.get('mmi_events') or []) or 'none'}")
    add("")

    add("## Entry points")
    add("| Path | Admits | Function | Admit line | External before | Admits before external |")
    add("|---|---|---|---|---|---|")
    for item in snapshot.get("entrypoints", []):
        if not item.get("exists"):
            add(f"| `{item['path']}` | missing | — | — | — | — |")
            continue
        if item.get("parse_error"):
            add(f"| `{item['path']}` | parse error ({item['parse_error']}) | — | — | — | — |")
            continue
        before = item.get("external_calls_before_admission") or []
        add(
            f"| `{item['path']}` | {_yes(item.get('admits'))} | "
            f"`{item.get('admit_function') or '—'}` | {item.get('admit_line') or '—'} | "
            f"{len(before) if item.get('admits') else '—'} | "
            f"{_yes(item.get('admission_before_external'))} |"
        )
    for item in snapshot.get("entrypoints", []):
        for call in item.get("external_calls_before_admission") or []:
            add(f"- `{item['path']}:{call['line']}` calls `{call['call']}` before admission")
    add("")

    missions = snapshot.get("missions", [])
    add("## Missions")
    for mission in missions:
        if mission.get("parse_error"):
            add(f"- `{mission.get('source')}`: parse error")
            continue
        add(
            f"- `{mission.get('mission_id')}` — {mission.get('title')} "
            f"(priority {mission.get('priority')}, status {mission.get('status')}, "
            f"workstreams {mission.get('workstreams')}; source `{mission.get('source')}`)"
        )
    add("")

    capabilities = snapshot.get("capabilities", {})
    add("## Capability audit")
    if capabilities.get("exists"):
        add(f"- Status: `{capabilities.get('status')}`")
        add(
            f"- Inventory: {capabilities.get('current_capabilities')} present / "
            f"{capabilities.get('target_capabilities')} target; "
            f"{capabilities.get('gap_count')} gaps"
        )
        add(f"- Audited: `{capabilities.get('audited_at')}`")
        add(f"- Older than HEAD: {_yes(capabilities.get('audit_older_than_head'))}")
        for name in (capabilities.get("gap_names") or [])[:10]:
            add(f"  - gap: {name}")
    else:
        add("- No capability audit found")
    add("")

    tests = snapshot.get("tests", {})
    add("## Tests")
    add(f"- Files: {tests.get('files')}")
    add(f"- Test functions: {tests.get('test_functions')}")
    add(f"- Test classes: {tests.get('test_classes')}")
    for key, value in (tests.get("config") or {}).items():
        add(f"- `{key}`: `{value}`")
    add("")

    workflows = snapshot.get("workflows", {})
    add("## CI workflows")
    add(f"- Active: {workflows.get('active_count')}")
    add(f"- Disabled by suffix: {workflows.get('disabled_count')}")
    add(f"- Quarantined (fail-closed): {len(workflows.get('quarantined') or [])}")
    for name in workflows.get("quarantined") or []:
        add(f"  - {name}")
    add("")

    mcp = snapshot.get("mcp", {})
    add("## MCP servers")
    add(f"- Config: `{mcp.get('config_path')}`")
    add(f"- Default agent: `{mcp.get('default_agent')}`")
    add(f"- Model: `{mcp.get('model')}`")
    add("| Server | Type | Disabled | Command | Env names | Host |")
    add("|---|---|---|---|---|---|")
    for server in mcp.get("servers", []):
        add(
            f"| {server['name']} | {server.get('type')} | {_yes(server.get('disabled'))} | "
            f"{', '.join(server.get('command_names') or []) or '—'} | "
            f"{', '.join(server.get('env_names') or []) or '—'} | "
            f"{server.get('url_host') or '—'} |"
        )
    add("")

    add("## Credential presence (names only)")
    for name, state in (snapshot.get("secrets_present") or {}).items():
        add(f"- `{name}`: {state}")
    add("")

    add("## File hashes")
    for name, digest in (snapshot.get("hashes") or {}).items():
        add(f"- `{name}`: `{digest}`")
    add("")

    add("## Limitations")
    for item in snapshot.get("limitations", []):
        add(f"- {item}")
    add("")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--format",
        choices=("markdown", "json", "both"),
        default="markdown",
        help="Output format (default: markdown).",
    )
    parser.add_argument(
        "--deterministic",
        action="store_true",
        help="Omit timestamps so two runs on an unchanged tree are byte-identical.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        help="Write to this path instead of stdout. Never written outside an explicit path.",
    )
    parser.add_argument(
        "--root",
        type=Path,
        default=Path(__file__).resolve().parents[1],
        help="Repository root (defaults to this script's parent).",
    )
    args = parser.parse_args(argv)

    root = args.root.expanduser().resolve()
    if not root.is_dir():
        print(f"not a directory: {root}", file=sys.stderr)
        return 2

    snapshot = collect_snapshot(root, deterministic=args.deterministic)

    if args.format == "json":
        rendered = json.dumps(snapshot, indent=2, sort_keys=True, default=str)
    elif args.format == "both":
        rendered = (
            json.dumps(snapshot, indent=2, sort_keys=True, default=str)
            + "\n\n"
            + render_markdown(snapshot)
        )
    else:
        rendered = render_markdown(snapshot)

    rendered = redact_secrets(rendered)
    if args.output is not None:
        args.output.expanduser().write_text(rendered + "\n", encoding="utf-8")
    else:
        print(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
