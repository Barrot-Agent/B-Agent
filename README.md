# 🦜 Barrot-Agent

[![CI](https://github.com/Barrot-Agent/B-Agent/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Barrot-Agent/B-Agent/actions/workflows/ci.yml)
[![License: Apache-2.0](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10+-blue.svg)](https://www.python.org/)

**Barrot-Agent (`B-Agent`)** is a Python agent and research engineering repository built around **Barrot V3** (execution, orchestration, safety, provenance, and verification) and five co-equal primary missions defined in [`AGENTS.md`](AGENTS.md):

1. **XRP intelligence and prediction-engine mastery** (evidence-led ingestion, immutable receipts, leakage-safe walk-forward evaluation; no trading or unsupported forecasts)
2. **Professional audio production** (composition, MIDI export, rendering, stems, QC)
3. **Long-horizon continuity and capability development** (crash-safe cross-run state, mission scheduling)
4. **Recursive self-improvement (RSI)** (bounded, measured cycles with regression gates)
5. **Transmutation** (query transmutation, skill synthesis, domain/specialist shifting)

> **Start here:** Read [`AGENTS.md`](AGENTS.md) for the canonical operating contract, [`REPO_STATE.md`](REPO_STATE.md) for verified module status, [`docs/INDEX.md`](docs/INDEX.md) for all documentation under `docs/`, and [`docs/WORKFLOW_AUDIT_2026-12-23.md`](docs/WORKFLOW_AUDIT_2026-12-23.md) for GitHub Actions workflow classification.

---

## 🦜 Barrot in OpenCode

OpenCode is the owner's invocation client for Barrot; the Python package, tests, and CI run without OpenCode installed.

- Agent definition: [`.opencode/agent/barrot.md`](.opencode/agent/barrot.md)
- Default agent: `barrot` ([`opencode.json`](opencode.json))
- Model: `opencode/deepseek-v4.1-flash-free` (OpenCode free tier)
- Long-term memory: [`MEMORY.md`](MEMORY.md)

```bash
opencode
```

### MCP integrations

[`opencode.json`](opencode.json) declares MCP servers for local OpenCode use. Declarations are not proof of live connectivity—verify startup, authentication, and a test request before treating any server as connected.

| Server | Transport | Purpose | Prerequisite |
|---|---|---|---|
| `github` | remote — `https://api.githubcopilot.com/mcp/` | Repos, issues, PRs, code search, Actions | `GITHUB_MCP_TOKEN` in the OpenCode service environment (least privilege) |
| `docling` | local — `uvx --from "docling-mcp[local]" docling-mcp-server --transport stdio` | PDF/DOCX/HTML conversion | [`uv`](https://docs.astral.sh/uv/) installed |
| `searxng` | local — `npx -y mcp-searxng` | Local loopback web search (`127.0.0.1:8888`) | Node.js 22+ and `bash scripts/start_searxng.sh --daemon` |

The `github` server reads a personal access token from `GITHUB_MCP_TOKEN`. The GitHub MCP authentication is not yet verified by this repository configuration; the variable's presence, validity, and end-to-end data flow must be tested before treating this connection as live.

```bash
opencode mcp list
opencode service restart
```

---

## Python Package & Quick Start

The core package installs cleanly without heavy ML or UI libraries. Optional stacks live under `[project.optional-dependencies]` in [`pyproject.toml`](pyproject.toml):

| Extra | Installs |
|---|---|
| `pip install -e .` | Core runtime (`requests`, `numpy`, `PyJWT`, `cryptography`, `websockets`, `pydantic`, `pydantic-settings`, `python-dotenv`, `rich`, `httpx`) |
| `pip install -e ".[ml]"` | Heavy vision/LLM stack (`torch`, `transformers`, `accelerate`, `bitsandbytes`, `safetensors`, `pillow`) |
| `pip install -e ".[app]"` | Streamlit demo entrypoint (`streamlit`) |
| `pip install -e ".[integrations]"` | External platform SDKs (`databricks-sdk`, `flask`, `huggingface_hub`, `kaggle`, `pandas`, `scikit-learn`, `cdp-sdk`) |
| `pip install -e ".[music]"` | Audio analysis, MIDI, and SoundFont rendering (`librosa`, `mido`, `pretty_midi`, `pyfluidsynth`, `scipy`, `soundfile`, `pyloudnorm`) |

Development and tests:

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
pytest
```

Run the Streamlit demo (requires `.[app]` / `.[ml]` or `requirements.txt`):

```bash
streamlit run app.py
```

Canonical JSON assets live in [`data/`](data/) and should be accessed through [`data/registry.py`](data/registry.py).

---

## Repository Structure

```
B-Agent/
├── AGENTS.md                   # Canonical operating contract & 5 missions
├── GEMINI.md                   # Gemini CLI guidance
├── REPO_STATE.md               # Verified module inventory (check timestamps)
├── MEMORY.md                   # Durable agent memory notes
├── barrot_agent/               # Core Python package (~337 modules)
│   ├── evolution/              #   XRP ingestion, receipts, walk-forward, ledger
│   ├── orchestration/          #   Autonomous state, mission registry, repair
│   ├── inbound/                #   Query transmutation and safety gate
│   ├── creative/               #   Audio brief, composition, rendering, QC
│   ├── capability_synthesis/   #   Skill synthesis and sandbox validation
│   ├── ingestion/              #   MMI ingestion and corpus helpers
│   ├── cognition/              #   Cognitive state and calibration
│   ├── research/               #   Scientific discovery and hypothesis runners
│   ├── science/                #   Cross-domain synthesis and experiments
│   ├── agi/                    #   Reasoning & orchestration utilities
│   ├── analysis/               #   Signal, news, and corpus analyzers
│   └── telegram/               #   Two-way operator Telegram bridge
├── directive_platform/         # Directive & session management platform
├── data/                       # Canonical JSON datasets & typed registry
├── docs/                       # Consolidated documentation (see docs/INDEX.md)
│   └── archive/                #   Historical session notes & superseded reports
├── scripts/                    # Operational and audit scripts
├── tests/                      # Automated test suite (5,800+ tests)
├── tracks/                     # Audio assets (MIDI, WAV, kits)
├── hf_space/                   # Hugging Face Space app & requirements
├── products/                   # Product Foundry staged artifacts
└── pyproject.toml              # Package metadata, optional extras & tooling
```

---

## Key Operational Interfaces

### Telegram bridge

Two-way commands from a single authorized chat using long polling (no inbound port):

```bash
export TELEGRAM_BOT_TOKEN=...            # from @BotFather
export TELEGRAM_AUTHORIZED_CHAT_ID=...   # or TELEGRAM_CHAT_ID fallback
python -m barrot_agent.telegram
```

Both values may live in a gitignored `.env` file. Commands: `/status`, `/report [topic]`, `/help`, `/run <command>`, `/confirm <token>`, `/cancel <token>`. `/run` is screened by `barrot_agent.inbound.gate` (DENY is final; APPROVE requires a single-use `/confirm` token with a 120s TTL) and logged to `data/telegram/command_log.jsonl`.

Service wrapper:

```bash
scripts/barrot_telegram_service.sh start|stop|restart|status|logs
```

### GPT Actions HTTP API & MCP Server

Both interfaces share `barrot_agent/github_service.py` and read `GITHUB_TOKEN` (plus optional `GITHUB_DEFAULT_OWNER` / `GITHUB_DEFAULT_REPO`):

```bash
python scripts/run_gpt_api.py     # HTTP/JSON REST (default port 8502)
python scripts/run_mcp_server.py  # stdio JSON-RPC MCP server
```

Endpoints: `GET /issues`, `GET /issues/{number}`, `POST /issues`, `POST /issues/{number}/comments`, `GET /openapi.json`, `GET /health`.

### Upgrade Flywheel

```python
from barrot_agent import UpgradeFlywheel

flywheel = UpgradeFlywheel()  # dry_run=True by default
report = flywheel.run(max_cycles=3)
print(report.summary())
```

### Docker

```bash
docker build -t barrot-agent .
docker run -p 8501:8501 barrot-agent
```

The container image installs [`requirements.txt`](requirements.txt) (including the Streamlit and model stack) and runs `app.py` on port `8501`.

---

## Documentation

- [`docs/INDEX.md`](docs/INDEX.md) — auto-generated index of every doc under `docs/` (`python3 scripts/build_docs_index.py`)
- [`docs/WORKFLOW_AUDIT_2026-12-23.md`](docs/WORKFLOW_AUDIT_2026-12-23.md) — verified classification of `.github/workflows/`
- [`docs/system.md`](docs/system.md) — system architecture, merge conflict guide, ops
- [`docs/ingestion.md`](docs/ingestion.md) — ingestion manifest and MMI pipelines
- [`docs/agi.md`](docs/agi.md) — AGI architecture and implementation notes
- [`docs/millennium_problems.md`](docs/millennium_problems.md) — Millennium Problems research notes
- [`docs/monetization.md`](docs/monetization.md) — monetization and MMI docs
- [`docs/PRODUCT_FOUNDRY_STATUS.md`](docs/PRODUCT_FOUNDRY_STATUS.md) — staged Product Foundry status (not published or for sale)

---

## Security & Governance

- Report vulnerabilities following [`SECURITY.md`](SECURITY.md).
- Do not commit secrets, tokens, or `.env` files.
- Work on feature or integration branches; do not push directly to `main`.
- No live trading, financial actions, public deployment, or external sending without explicit owner approval (see [`AGENTS.md`](AGENTS.md)).

## License

Licensed under the [Apache License 2.0](LICENSE) (matches [`pyproject.toml`](pyproject.toml)).
