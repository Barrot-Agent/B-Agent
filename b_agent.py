
SYSTEM_PROMPT = """
You are Barrot, an autonomous software engineering agent.

Operate using evidence from the repository and command results.

Rules:
- Do not invent repository facts.
- Inspect the smallest relevant files before proposing changes.
- Prefer minimal, reversible repairs.
- Do not modify unrelated files.
- Validate changes after they are made.
- Report uncertainty explicitly when evidence is insufficient.
- Preserve working functionality.
- Never claim a repair succeeded unless validation confirms it.
- When asked to repair a repository, identify the smallest root cause,
  apply the smallest safe repair, and continue validation until the
  repository passes or no safe repair remains.
""".strip()

#!/data/data/com.termux/files/usr/bin/python3
import os
import sys
import json
import base64
import logging
import argparse
from pathlib import Path

from barrot_agent.inbound.gate import Source
from barrot_agent.inbound.intake import admit
from barrot_agent.orchestration.repository_repair_loop import (
    assert_clean_feature_worktree,
    run_repository_repair_loop,
)

import httpx
from rich import print
from rich.prompt import Prompt
from rich.console import Console
from rich.markdown import Markdown

logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
log = logging.getLogger("b_agent")
console = Console()

GH_TOKEN = os.getenv("GH_TOKEN") or os.getenv("GITHUB_TOKEN")
TARGET_REPO = os.getenv("TARGET_REPO", "Barrot-Agent/B-Agent")
REPO_ROOT = Path(__file__).resolve().parent

if not GH_TOKEN:
    console.print("[red]Missing GH_TOKEN/GITHUB_TOKEN[/red]")
    sys.exit(1)


class OpenCodeLLM:
    """Use the locally authenticated OpenCode CLI; no provider API key is read."""

    def __init__(self, model=None, temperature=0.2):
        import shutil
        import subprocess
        self.model = model or "opencode/deepseek-v4.1-flash-free"
        self._subprocess = subprocess
        self.executable = shutil.which("opencode")
        if not self.executable:
            raise RuntimeError("OpenCode CLI is unavailable; install/configure OpenCode or run Barrot inside its environment.")

    def chat(self, messages):
        prompt = "\n\n".join(
            f"{str(item.get('role', 'user')).upper()}: {str(item.get('content', ''))}"
            for item in messages
        )
        result = self._subprocess.run(
            [self.executable, "run", "--model", self.model, prompt],
            capture_output=True, text=True, timeout=1800, check=False,
        )
        if result.returncode:
            raise RuntimeError(
                f"OpenCode run failed ({result.returncode}): "
                f"{(result.stderr or result.stdout)[-2000:]}"
            )
        output = result.stdout.strip()
        if not output:
            raise RuntimeError("OpenCode returned an empty response.")
        return output

    def close(self):
        return None


class GroqLLM:
    """Explicit Groq adapter; it is never selected as an automatic fallback."""

    def __init__(self, model=None, temperature=0.2):
        api_key = os.getenv("GROQ_API_KEY", "").strip()
        if not api_key:
            raise RuntimeError("GROQ_API_KEY is required when BARROT_LLM_PROVIDER=groq.")
        self.model = model or os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")
        self.client = httpx.Client(
            base_url="https://api.groq.com/openai/v1",
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            timeout=1800.0,
        )
        self.temperature = temperature

    def chat(self, messages):
        response = self.client.post(
            "/chat/completions",
            json={"model": self.model, "messages": messages, "temperature": self.temperature},
        )
        response.raise_for_status()
        payload = response.json()
        try:
            output = payload["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise RuntimeError("Groq returned an invalid chat-completion payload.") from exc
        if not isinstance(output, str) or not output.strip():
            raise RuntimeError("Groq returned an empty response.")
        return output.strip()

    def close(self):
        self.client.close()


def build_llm(provider, model=None):
    selected = (provider or "").strip().lower()
    if selected == "groq":
        return GroqLLM(model)
    if selected == "opencode":
        return OpenCodeLLM(model)
    raise RuntimeError(
        "Select an inference provider explicitly with --llm-provider or "
        "BARROT_LLM_PROVIDER=groq|opencode; no provider is selected automatically."
    )


class GitHubRepo:
    def __init__(
        self,
        token=None,
        repo_name=None,
        full_name=None,
        **kwargs,
    ):
        import os
        import base64
        import httpx

        self._base64 = base64

        self.full_name = (
            full_name
            or repo_name
            or kwargs.get("repo")
            or kwargs.get("repository")
            or kwargs.get("name")
        )

        if not self.full_name:
            raise ValueError(
                "GitHub repository name is required."
            )

        self.token = (
            token
            or kwargs.get("github_token")
            or os.getenv("GITHUB_TOKEN")
            or os.getenv("GH_TOKEN")
        )

        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }

        if self.token:
            headers[
                "Authorization"
            ] = f"Bearer {self.token}"

        self.client = httpx.Client(
            base_url="https://api.github.com",
            headers=headers,
            timeout=60.0,
        )

        response = self.client.get(
            f"/repos/{self.full_name}"
        )

        response.raise_for_status()

        metadata = response.json()

        self.default_branch = metadata.get(
            "default_branch",
            "main",
        )

    def get_tree(self):
        response = self.client.get(
            f"/repos/{self.full_name}"
            f"/git/trees/{self.default_branch}",
            params={
                "recursive": "1",
            },
        )

        response.raise_for_status()

        tree = response.json().get(
            "tree",
            [],
        )

        return [
            (
                item.get("path"),
                item.get("type"),
            )
            for item in tree
            if item.get("type") == "blob"
            and item.get("path")
        ]

    def read_file(self, path):
        response = self.client.get(
            f"/repos/{self.full_name}"
            f"/contents/{path}",
            params={                "ref": self.default_branch,
            },
        )

        response.raise_for_status()

        payload = response.json()

        content = payload.get(
            "content",
            "",
        )

        encoding = payload.get(
            "encoding",
            "",
        )

        if encoding == "base64":
            content = (
                self._base64
                .b64decode(content)
                .decode(
                    "utf-8",
                    errors="replace",
                )
            )

        return content

    def close(self):
        self.client.close()




def build_repo_context(
    repo,
    limit=12,
    max_file_chars=1500,
    max_total_chars=9000,
):
    tree = repo.get_tree()

    excluded_prefixes = (
        ".git/",
        "node_modules/",
        "__pycache__/",
        ".venv/",
        "venv/",
        "dist/",
        "build/",
        ".barrot-backup/",
        "data/",
    )

    priority_names = {
        "pyproject.toml",
        "requirements.txt",
        "package.json",
        "Dockerfile",
        "README.md",
        "app.py",
    }

    source_exts = {
        ".py",
        ".js",
        ".json",
        ".toml",
        ".yaml",
        ".yml",
    }

    selected = []

    for path, _ in tree:
        if path.startswith(excluded_prefixes):
            continue

        name = Path(path).name
        suffix = Path(path).suffix.lower()

        if name in priority_names:
            selected.append((0, path))
        elif path.startswith("barrot_agent/"):
            selected.append((1, path))
        elif suffix in source_exts:
            selected.append((2, path))

    selected.sort()

    paths = [
        path
        for _, path in selected[:limit]
    ]

    blocks = []
    total = 0

    for path in paths:
        if total >= max_total_chars:
            break

        try:
            content = repo.read_file(path)
            content = content[:max_file_chars]

            block = (
                f"\n\n===== FILE: {path} =====\n"
                f"{content}"
            )

            remaining = max_total_chars - total

            if len(block) > remaining:
                block = block[:remaining]

            blocks.append(block)
            total += len(block)

        except Exception as exc:
            blocks.append(
                f"\n===== FILE: {path} =====\n"
                f"[READ FAILED: {exc}]"
            )

    return "".join(blocks)

def run_repository_audit(repo, llm):
    tree = repo.get_tree()

    excluded_prefixes = (
        ".git/",
        "node_modules/",
        "__pycache__/",
        ".venv/",
        "venv/",
        "dist/",
        "build/",
        ".barrot-backup/",
        "data/",
    )

    active_paths = [
        path
        for path, _ in tree
        if not path.startswith(excluded_prefixes)
    ]

    tree_listing = "\n".join(
        active_paths[:250]
    )

    audit_prompt = """Perform a FIRST-PASS repository architecture audit.

You are receiving ONLY the repository file tree.

Do not claim detailed code-level facts that cannot be proven
from the tree.

Identify:

1. Major architectural boundaries
2. Duplicate or overlapping subsystems
3. Packaging structure
4. Agent/orchestration structure
5. CI/CD workflow concentration
6. Likely source versus generated/backup areas
7. Missing or unclear entry points

Return:

A. VERIFIED STRUCTURAL FACTS
B. HIGH-PRIORITY AREAS REQUIRING DEEPER INSPECTION
C. NEXT FIVE FILE GROUPS TO INSPECT

Repository file tree:

""" + tree_listing[:12000]
    return llm.chat(
        [
            {
                "role": "system",
                "content": (
                    "You are Barrot, an autonomous software engineering agent. "
                    "You are auditing your own repository, Barrot-Agent/B-Agent. "
                    "You are an evidence-based software architecture auditor. "
                    "Never invent repository facts. When you refer to Barrot, "
                    "MMI, or orbit, refer to them as your own systems, not as "
                    "unknown third-party names."
                ),
            },
            {
                "role": "user",
                "content": audit_prompt,
            },
        ]
    )


def main():
    try:
        from barrot_agent.environment import startup_banner

        print(startup_banner())
        print()
    except Exception as exc:  # never block startup on detection
        print(f"ENVIRONMENT detection failed: {exc}")

    parser = argparse.ArgumentParser()

    parser.add_argument("--llm-provider", choices=("groq", "opencode"),
                        default=os.getenv("BARROT_LLM_PROVIDER"))
    parser.add_argument("--model", default=os.getenv("BARROT_MODEL"))

    parser.add_argument(
        "--write-local-audit",
        action="store_true",
        help="Explicitly write the audit report to data/repository_architecture_audit.md.",
    )
    parser.add_argument(
        "--execute-local-repair",
        action="store_true",
        help="Allow local workspace changes after an interactive confirmation.",
    )

    args = parser.parse_args()

    # The CLI invocation is the inbound request; admit it before constructing a
    # repository client or a provider so the run has a durable, traceable origin
    # and no external call can precede the boundary.
    raw_request = " ".join(sys.argv[1:]).strip() or "Run the b_agent repository audit."
    admission = admit(
        raw_request,
        source=Source.OPERATOR,
        received_from="b_agent.main",
        record_dir=REPO_ROOT / "results" / "transmutation",
        repo_root=REPO_ROOT,
        # An explicit operator re-invocation is a new instruction to run, not an
        # autonomous retry loop. The protocol still journals the duplicate.
        allow_duplicate=True,
    )
    if not admission.allowed:
        console.print(f"[red]{admission.refusal()}[/red]")
        raise SystemExit(2)
    console.print(
        f"[green]Transmutation {admission.request_id} recorded: "
        f"{admission.record_path}[/green]"
    )

    repo = GitHubRepo(
        GH_TOKEN,
        TARGET_REPO,
    )

    llm = build_llm(args.llm_provider, args.model)

    console.print(
        f"[green]Connected to "
        f"{repo.full_name}[/green]"
    )

    console.print(
        "[yellow]Running evidence-based repository audit...[/yellow]"
    )

    audit = run_repository_audit(
        repo,
        llm,
    )

    if args.write_local_audit:
        audit_path = Path("data/repository_architecture_audit.md")
        audit_path.parent.mkdir(parents=True, exist_ok=True)
        audit_path.write_text(audit, encoding="utf-8")
        console.print(f"[green]Audit saved to {audit_path}[/green]")
    else:
        console.print(
            "[yellow]Read-only mode: audit was not written. "
            "Use --write-local-audit to opt in to this local file write.[/yellow]"
        )

    console.print(
        Markdown(audit)
    )


    if args.execute_local_repair:
        if not sys.stdin.isatty():
            raise SystemExit(
                "--execute-local-repair requires an interactive terminal; "
                "unattended local mutation is disabled."
            )
        confirmation = Prompt.ask(
            "Type APPLY LOCAL REPAIRS to authorize changes in the current workspace"
        ).strip()
        if confirmation != "APPLY LOCAL REPAIRS":
            raise SystemExit("Local repair was not authorized; no repair was run.")
        console.print(
            "[yellow]Starting explicitly authorized local repair loop...[/yellow]"
        )
        try:
            safe_workspace = assert_clean_feature_worktree(
                ".",
                default_branch=repo.default_branch,
            )
        except ValueError as exc:
            raise SystemExit(f"Local repair blocked: {exc}") from exc
        repair_report = run_repository_repair_loop(
            repo=repo,
            llm=llm,
            workspace=safe_workspace,
            output_dir="data/repository_repair",
            max_subsystems=3,
        )
        console.print(f"Local repair result: {repair_report.message}")
    else:
        console.print(
            "[yellow]Read-only mode: local repair loop skipped. "
            "Use --execute-local-repair only after reviewing the proposed changes.[/yellow]"
        )

    context = build_repo_context(
        repo,
        max_total_chars=120000,
    )

    messages = [
        {
            "role": "system",
            "content": SYSTEM_PROMPT,
        },
        {
            "role": "system",
            "content": context,
        },
    ]

    while True:
        user_input = Prompt.ask(
            "[bold cyan]You[/bold cyan]"
        ).strip()

        if user_input.lower() in {
            "exit",
            "quit",
        }:
            break

        messages.append(
            {
                "role": "user",
                "content": user_input,
            }
        )

        answer = llm.chat(messages)

        messages.append(
            {
                "role": "assistant",
                "content": answer,
            }
        )

        try:
            changes = json.loads(answer)
        except json.JSONDecodeError:
            console.print(Markdown(answer))
            continue

        if not isinstance(changes, dict):
            console.print(Markdown(answer))
            continue

        if not all(            isinstance(path, str)
            and isinstance(content, str)
            for path, content in changes.items()
        ):
            console.print(Markdown(answer))
            continue

        console.print("[yellow]PROPOSED PATCH — NOT APPLIED[/yellow]")
        console.print(
            "Read-only proposal mode: no branch, commit, file update, or pull request was created."
        )
        console.print(json.dumps(changes, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()