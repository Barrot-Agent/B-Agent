# 🦜 Barrot-Agent

[![CI](https://github.com/Barrot-Agent/B-Agent/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Barrot-Agent/B-Agent/actions/workflows/ci.yml)
[![License: Apache-2.0](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10+-blue.svg)](https://www.python.org/)

Welcome to **Barrot-Agent** - an intelligent agent system with advanced capabilities for data ingestion, prediction, and deployment.

## 🧭 Missions and Architecture

Barrot runs five **co-equal priority-1 missions**. They receive fair, persistent round-robin scheduling (`scheduling_policy: durable_round_robin_v1`, persisted cursor in `.barrot/autonomous_tasks/mission_portfolio.json`); none may be deferred, displaced, or starved. There is no priority-2 tier.

| # | Mission | Canonical contract |
|---|---|---|
| 1 | XRP intelligence and prediction-engine mastery | [`data/missions/primary_mission.json`](data/missions/primary_mission.json) |
| 2 | Professional audio production | `mission_portfolio.missions[1]` |
| 3 | Long-horizon continuity and capability development | `mission_portfolio.missions[2]` |
| 4 | Recursive self-improvement (RSI) | `mission_portfolio.missions[3]` |
| 5 | Transmutation (skill synthesis and specialist shifting) | `mission_portfolio.missions[4]` |

`data/missions/primary_mission.json` and `barrot_agent/data/missions/primary_mission.json` are kept byte-identical by test contract; `barrot_agent/orchestration/mission_registry.py` validates that exactly five missions are active at priority 1.

**Execution flow.** Every request follows one path; there is no second brain, duplicate queue, or parallel ingestion framework:

```
inbound request
  → transmutation record (original preserved, SHA-256, user-visible rewritten query)
  → intake admission decision + append-only MMI ledger entry
  → Barrot V3 orchestrator → existing tools and specialist capabilities
  → MMI evidence/memory ledger → verification and governance
```

**Transmutation.** `barrot_agent/inbound/transmutation.py` preserves the exact original request, expands it into a bounded ranked plan with explicit clamps, and stops only at a declared state (`SUCCESS_VALIDATED`, `SUCCESS_WITH_LIMITATIONS`, `NO_MEANINGFUL_IMPROVEMENT`, `INCONCLUSIVE`, `BLOCKED_DEPENDENCY`, `BUDGET_EXHAUSTED`, `AUTHORIZATION_REQUIRED`, `SAFETY_ABORT`, `FAILED_REPRODUCIBLY`). Records are append-only under `results/transmutation/`. The protocol produces a plan; it never executes a consequential action and never promotes a hypothesis to evidence.

**Intake boundary.** `barrot_agent/inbound/intake.py` admits a request only when the record shows `PROCEED_BOUNDED`, no stop reason, an allowing gate verdict, `READ_ONLY_PLAN` execution mode, and a validated, user-visible transmuted query anchored to the original hash. Every distinct outcome (admitted, refused, duplicate) gets one idempotent, hash-linked entry in `.barrot/mmi/execution_ledger.jsonl`; a failed ledger append refuses an otherwise allowed admission.

**MMI ingestion contract** (`barrot_agent/ingestion/`) is the single ingestion path: `source + provenance → parsable scope → recursive depth → normalization → independent corroboration → contradiction preservation → gap analysis → reconciliation → learning → gated acquisition → proposed upgrade → tests → gated integration`. Provenance, publisher, version, retrieval time, artifact hash, parser identity, and partial-parse status are recorded with each observation. Barrot-generated content is never its own corroboration.

#### Bounded source adapters

`barrot_agent/infinite_ingest/sources.py` dispatches by URL and enforces bounded fetch, timeout, and payload limits. Discovery never implies acquisition, and acquisition never implies trust.

| Kind | Source | Notes |
|---|---|---|
| `paper` | arXiv, PubMed, OpenAlex | Atom/XML or JSON metadata; empty abstract fails closed |
| `oai` | OAI-PMH endpoints | `GetRecord` uses `_oai` extraction, list/identify verbs use `_oai_pmh`; an explicit `kind="paper"` on an OAI URL still routes to `_oai_pmh` |
| `protocol` | protocols.io | JSON protocol extraction |
| `video` | YouTube | Transcript via optional `youtube-transcript-api`; raises `AdapterUnavailable` when absent rather than inventing text |
| `code` | GitHub | Repository/README extraction |
| `web`/`wiki`/`hn` | generic, Wikipedia, Hacker News | Bounded text extraction |

**Recursive self-improvement** (`barrot_agent/rsi/`) records baselines, candidate revisions, paired evaluations, independent evaluator identity, regression and security results, rollback paths, and retained failures. Nothing self-approves or patches a production model in place, and no AGI claim is made without an operational definition and reproducible evidence.

**Code-variant transmutation** is separate from query transmutation: `scripts/transmute.py` builds variants in isolated copies, never overwrites the live target without `--apply`, and never deletes or moves a losing variant.

### Verification status

Honest current state, so the claims above are not read as broader than the evidence:

- **Verified in this repository:** the mission contracts and their byte-identity test, transmutation/intake/MMI-ledger behaviour, the five-mission scheduler and cursor, the bounded ingestion adapters, and the audited coverage gates in [`.github/workflows/ci.yml`](.github/workflows/ci.yml).
- **Not verified:** live MCP connections (see below), any XRP directional forecast (issuance is fail-closed behind `xrp_forecast_readiness_v6` and remains `NOT_SATISFIED`), user acceptance of audio output, cross-host continuity transfer, and any deployment, publication, or customer result.

## 🦜 Barrot in OpenCode

Barrot is the default OpenCode agent for this repository.

- Agent definition: [`.opencode/agent/barrot.md`](.opencode/agent/barrot.md)
- Default agent: `barrot` ([`opencode.json`](opencode.json))
- Model: `opencode/deepseek-v4.1-flash-free` (OpenCode free tier)
- Long-term memory: [`MEMORY.md`](MEMORY.md)
- Offline build: Termux on Android, 0.5B model via `llama-cli`, no network

Start OpenCode in the repository and Barrot is selected by default:

```bash
opencode
```

Project-wide instructions live in [`AGENTS.md`](AGENTS.md). Barrot records durable facts in `MEMORY.md` when asked to remember something.

### MCP integrations

[`opencode.json`](opencode.json) wires three MCP servers:

| Server | Transport | What it adds | Prerequisite |
|---|---|---|---|
| `github` | remote — `https://api.githubcopilot.com/mcp/` | Official GitHub MCP: repos, issues, pull requests, code search, Actions | `GITHUB_MCP_TOKEN` must be configured in the OpenCode service environment; presence and validity are not verified here |
| `docling` | local — `uvx --from "docling-mcp[local]" docling-mcp-server --transport stdio` | PDF/DOCX/HTML conversion with OCR through [Docling](https://github.com/docling-project/docling) | [`uv`](https://docs.astral.sh/uv/) installed; first run downloads the Docling stack and models |
| `searxng` | local — `npx -y mcp-searxng` | Web search and URL reading through [SearXNG](https://github.com/searxng/searxng) | Node.js 22+ and a local SearXNG instance with the JSON API enabled |

Start SearXNG first — it listens on `127.0.0.1:8888` and enables `format=json`.
`--daemon` starts it in the background and is idempotent (safe to re-run):

```bash
bash scripts/start_searxng.sh --daemon
```

Then check connections inside OpenCode with `/mcps`, or from a shell:

```bash
opencode mcp list
```

A restart of the OpenCode service is required after changing `opencode.json` or the
service environment, because MCP connections are opened at startup:

```bash
opencode service restart
```

The `github` server reads a personal access token from `GITHUB_MCP_TOKEN`. The GitHub MCP authentication is not yet verified by this repository configuration; the variable's presence, validity, and end-to-end data flow must be tested before treating this connection as live:

```bash
opencode service set env GITHUB_MCP_TOKEN "$(gh auth token)"
```

OAuth is disabled for this server because GitHub's MCP authorization server does not support dynamic client registration, which OpenCode requires for its browser flow. `docling` and `searxng` connect without credentials.

## Telegram bridge

Two-way commands from exactly one authorized chat. Long polling, so no inbound
port is opened.

```bash
export TELEGRAM_BOT_TOKEN=...            # from @BotFather
export TELEGRAM_AUTHORIZED_CHAT_ID=...   # from the bot's getUpdates response
python -m barrot_agent.telegram
```

Both values can also live in `.env` (gitignored). The bot reads that file
without writing to `os.environ`, so other processes are unaffected. Do not
export the token globally: `network_guard` aborts a guarded call when a live
credential is present in the environment.

Commands: `/status`, `/report [topic]`, `/help`, `/run <command>`,
`/confirm <token>`, `/cancel <token>`.

`/report` is read-only GitHub metadata (HEAD, open PRs, open issues) built by
the same `barrot_agent.telegram.report` module that
`scripts/barrot_telegram_report.py` and the manual reporting workflow use.
`TELEGRAM_CHAT_ID` is accepted as a fallback for
`TELEGRAM_AUTHORIZED_CHAT_ID`, so the bridge and the reporting workflow can
share one secret. The dedicated allowlist still wins when both are set.

`/run` is scanned by `barrot_agent.inbound.gate` before anything executes.
DENY is final. APPROVE (delete, CI or permission change, install, outbound
network) does not run: it returns a single-use token with a 120s TTL, and only
`/confirm` executes it. Every command and result is appended to
`data/telegram/command_log.jsonl` with credentials redacted. If that log cannot
be written, the command is refused.

Background service:

```bash
scripts/barrot_telegram_service.sh start|stop|restart|status|logs
```

The PID and log default to `data/telegram/`; override them with
`BARROT_TELEGRAM_PID` and `BARROT_TELEGRAM_SERVICE_LOG`. `start` runs
`python -m barrot_agent.telegram --check` first, so a missing token or chat id
fails before a process is spawned. The polling loop retries transport failures
and honours Telegram's `retry_after` on HTTP 429.

## 🔄 Two Distinct Systems

Barrot-Agent now maintains **two independent systems**:

### 🔍 Search Engine
Privacy-first search with quantum-enhanced algorithms and edge computing
- **Access**: [Search Engine](https://barrot-agent.github.io/Barrot-Agent/search-engine/)
- **Docs**: [SYSTEM_SEPARATION.md](SYSTEM_SEPARATION.md)

### 🦜 Agent Dashboard  
Comprehensive automation platform with IDE, DAW, Web3, NFT, and more
- **Access**: [Agent Dashboard](https://barrot-agent.github.io/Barrot-Agent/site/)
- **Docs**: [SYSTEM_SEPARATION.md](SYSTEM_SEPARATION.md)

**[📖 Learn more about the separation](SYSTEM_SEPARATION.md)**

## 🚀 Quick Start

### 💻 Desktop/Server Setup
1. Clone the repository:
   ```bash
   git clone https://github.com/Barrot-Agent/B-Agent.git
   cd B-Agent
   ```

2. View the current build manifest:
   ```bash
   cat build_manifest.yaml
   ```

3. Access the systems:
   - **Agent Dashboard**: https://barrot-agent.github.io/Barrot-Agent/site/
   - **Search Engine**: https://barrot-agent.github.io/Barrot-Agent/search-engine/

### 🐍 Python Package & Local Tooling

This repository now also ships a typed Python package under [`barrot_agent/`](barrot_agent/) with:
- configuration and logging primitives
- a lightweight `BAgent` application wrapper
- Granite model metadata and inference helpers
- SHRM 2.0 hierarchical reasoning ([`barrot_agent/reasoning/`](barrot_agent/reasoning/)) —
  Sapient's Hierarchical Reasoning Model refined for the Barrot ternary
  pipeline: weighted sources, opt-in two-level H-hierarchy, decision traces,
  and exact v1 label parity (see [`core/hrm_ternary.py`](core/hrm_ternary.py))
- a Streamlit demo entrypoint in [`app.py`](app.py)

Development quickstart:

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
pytest
streamlit run app.py
```

Canonical JSON assets live in [`data/`](data/) and should be accessed through [`data/registry.py`](data/registry.py), not ad-hoc file loads.

---

## 🤖 GPT Actions & MCP Server Integration

B-Agent exposes its GitHub capabilities through two AI-friendly interfaces:

| Interface | Transport | Use with |
|-----------|-----------|----------|
| **GPT Actions HTTP API** | HTTP/JSON REST | Custom GPT, OpenAI Actions |
| **MCP Server** | stdio JSON-RPC | GitHub Copilot Chat, any MCP client |

Both interfaces share the same service layer (`barrot_agent/github_service.py`).

### Required environment variables

Copy `.env.example` to `.env` and fill in:

```bash
# GitHub PAT with repo/issues read+write scope
GITHUB_TOKEN=ghp_...

# Optional defaults (used when owner/repo are omitted from requests)
GITHUB_DEFAULT_OWNER=Barrot-Agent
GITHUB_DEFAULT_REPO=B-Agent
```

### Running locally

**GPT Actions HTTP server** (default port 8502):

```bash
python scripts/run_gpt_api.py
# OpenAPI schema: http://localhost:8502/openapi.json
# Health check:   http://localhost:8502/health
```

**MCP stdio server**:

```bash
python scripts/run_mcp_server.py
```

### Connecting to a Custom GPT

1. Run the GPT Actions server and make it publicly reachable (e.g. via ngrok).
2. In the ChatGPT UI → *My GPTs* → *Create* → *Actions* → *Import from URL*, enter:
   ```
   https://<your-host>/openapi.json
   ```
3. The GPT will automatically discover `listIssues`, `getIssue`, `createIssue`, and `addComment`.

### Connecting to GitHub Copilot Chat (MCP)

Add the following to your VS Code `settings.json` (or `.vscode/mcp.json`):

```json
{
  "mcp": {
    "servers": {
      "b-agent-github": {
        "type": "stdio",
        "command": "python",
        "args": ["scripts/run_mcp_server.py"],
        "cwd": "/path/to/B-Agent",
        "env": {
          "GITHUB_TOKEN": "${env:GITHUB_TOKEN}",
          "GITHUB_DEFAULT_OWNER": "Barrot-Agent",
          "GITHUB_DEFAULT_REPO": "B-Agent"
        }
      }
    }
  }
}
```

Copilot Chat will then offer the following tools:

| Tool | Description |
|------|-------------|
| `github_list_issues` | List repository issues |
| `github_get_issue` | Get a single issue by number |
| `github_create_issue` | Create a new issue |
| `github_add_comment` | Add a comment to an issue |

### Available endpoints (GPT Actions)

| Method | Path | Description |
|--------|------|-------------|
| `GET` | `/issues` | List issues (`owner`, `repo`, `state`, `page`, `per_page`) |
| `GET` | `/issues/{number}` | Get one issue |
| `POST` | `/issues` | Create issue (`owner`, `repo`, `title`, `body`, `labels`) |
| `POST` | `/issues/{number}/comments` | Add comment (`owner`, `repo`, `body`) |
| `GET` | `/openapi.json` | OpenAPI 3.1 schema |
| `GET` | `/health` | Health check |

---


### 🔄 Upgrade Flywheel

The **UpgradeFlywheel** is the system-wide self-improvement orchestrator that
unifies all major B-Agent components into a single iterative refinement loop.
On each cycle it executes Barrot's signature four-phase process:

| Phase | What happens |
|-------|-------------|
| **Observe** | `SmartAgent` analyses the live system state; `build_reconfiguration_report` snapshots infrastructure coverage gaps. |
| **Reason** | Observations are synthesised into a ranked list of improvements; a `DirectivePlatform` REFINE directive is optionally opened so every registered agent contributes insights. |
| **Act** | Improvements are applied (or described in dry-run mode) and logged as a structured `ActionResult`. |
| **Verify** | A second infrastructure snapshot confirms coverage trends; all checks are recorded in a `VerificationResult`. |

Cycles repeat until either all capability gaps are closed (convergence) or
`max_cycles` is reached.  The full run history is returned as a
`FlywheelReport` with per-cycle summaries and JSON serialisation.

**Minimal usage:**

```python
from barrot_agent import UpgradeFlywheel

flywheel = UpgradeFlywheel()          # dry_run=True by default
report = flywheel.run(max_cycles=3)
print(report.summary())
```

**With DirectivePlatform agent sessions:**

```python
from directive_platform import DirectivePlatform, Agent
from barrot_agent import UpgradeFlywheel

# Register a refinement agent once
dp = DirectivePlatform(platform_dir=".directive_platform")
dp.registry.register(Agent(
    agent_id="refine-1",
    name="Refinement Agent",
    description="Drives iterative improvement cycles",
    capabilities=["refine", "analyze"],
))

flywheel = UpgradeFlywheel(
    platform_dir=".directive_platform",
    agent_ids=["refine-1"],
)
report = flywheel.run(max_cycles=5)
for cycle in report.cycles:
    print(cycle.summary())
```

**Key exports** (all available from `barrot_agent`):

| Symbol | Description |
|--------|-------------|
| `UpgradeFlywheel` | Main orchestrator class |
| `FlywheelReport` | Aggregated report across all cycles |
| `FlywheelCycleResult` | Per-cycle record (all four phases) |
| `ObservationResult` | Observe-phase data |
| `ReasoningResult` | Reason-phase improvements + directive IDs |
| `ActionResult` | Act-phase log |
| `VerificationResult` | Verify-phase checks + coverage metric |

### 📱 Mobile Setup
Want to access Barrot-Agent from your phone? The web dashboard and Termux
(`.termux/`) setup both work from mobile browsers; see
[docs/GETTING_STARTED.md](docs/GETTING_STARTED.md) to begin.

The mobile guide covers:
- 🌐 Web dashboard access
- 📱 GitHub Mobile app usage
- 🔧 Terminal setup for Android (Termux)
- 🔧 Terminal setup for iOS (iSH)
- 🔐 Authentication configuration
- 📊 Monitoring and workflows

## 📁 Repository Structure

```
B-Agent/
├── .opencode/                  # 🦜 OpenCode agent definitions & skills
├── MEMORY.md                   # 🧠 Barrot long-term memory
├── AGENTS.md                   # 📋 Project instructions for agents
├── barrot_agent/               # 🐍 Core Python package
│   ├── agi/                    #   AGI reasoning, quantum entanglement, algorithms
│   ├── analysis/               #   Email, vision, signal, character analysis
│   ├── evolution/              #   Forecast ledger, calibration, point-in-time features
│   ├── inbound/                #   Transmutation protocol, gate, intake boundary
│   ├── infinite_ingest/        #   Bounded source adapters (arXiv, OAI-PMH, protocols.io, video)
│   ├── ingestion/              #   MMI contract, execution, hash-linked ledger
│   ├── monetization/           #   Revenue strategies, grants, MMI compiler
│   ├── orchestration/          #   MCP coordination, mission registry, sync, service bridges
│   ├── rendering/              #   3D dataset absorption and rendering
│   ├── rsi/                    #   Measured self-improvement evidence records
│   ├── mcp_*.py                #   MCP integration framework (10-step pipeline)
│   ├── smart_agent.py          #   Autonomous plan-act-observe agent
│   ├── core.py                 #   BAgent application class
│   ├── config.py               #   Pydantic configuration
│   └── logger.py               #   Structured logging
├── .barrot/                    # 🗂️ Durable runtime state (MMI ledger, autonomous tasks)
├── apex_lattice/               # 🔬 Static code analysis framework
│   └── analyzers/              #   Architecture, security, performance analyzers
├── directive_platform/         # 🎯 Directive & session management platform
├── data/                       # 📦 Canonical JSON datasets & data registry
├── examples/                   # 📖 Usage examples for all modules
├── experiments/                # 🧪 Bounded synthetic experiments (fixtures, not external validation)
├── results/                    # 🧾 Append-only transmutation records
├── scripts/                    # 🔧 Operational and utility scripts
├── tests/                      # ✅ Test suite
├── ping-pongings/              # 🏓 22-agent entanglement system state
│   ├── knowledge-base/         #   Accumulated knowledge and memory
│   ├── agents/                 #   Agent role definitions
│   └── protocols/              #   Communication protocols
├── site/                       # 🌐 Barrot Agent dashboard (static site)
├── search-engine/              # 🔍 Standalone privacy-first search engine
├── self_hosted_brain/          # 🧠 Self-hosted model server
├── app.py                      # Streamlit demo entrypoint
├── pingpong_emitter.py         # Ping-pong request emitter
└── pyproject.toml              # Package metadata & tooling config
```

## 🎯 Features

### Core Modules
- **Prediction Methodologies** - Advanced prediction capabilities
- **Deployment Integrity** - Reliable deployment systems
- **Microagent Logic** - Builder.io integration
- **Search Engine** - Standalone search system (see `/search-engine/`)
- **Dashboard** - Agent management interface (see `/site/`)
- **Coin App Integration** - Autonomous passive income automation (see `/coin-app/`)
- **AI Tools** - System prompts and models for autonomous operations (see [docs/monetization.md](docs/monetization.md))
- **Manifest Rail** - Build tracking system
- **22-Agent Entanglement Pingpong** - External cognitive processing system
- **🔮 Quantum Entanglement** - Ping Pong quantum principles for enhanced cognitive processing
- **🧠 AGI Reasoning** - AGI-level reasoning and problem-solving capabilities
- **🎯 Unified AGI Orchestrator** - Coordinates all capabilities for general intelligence achievement
- **⚡ Advanced Algorithms** - Computational efficiency optimization and intelligent algorithm selection
- **📧 Email Intelligence** - Automated email analysis and information extraction
- **🎯 MMI (Massive Micro Ingestion)** - Canonical ingestion contract: provenance-preserving recursive parsing, independent corroboration, preserved contradictions, and a hash-linked execution ledger
- **🐍 Dependency Micro-Ingestion** - Comprehensive Python/PyTorch/ML ecosystem knowledge extraction with 21+ packages
- **🧬 Longevity Research Integration** - Aging mechanism ingestion, biomarker analytics, trial tracking, and reprogramming protocol optimization
- **💰 Advanced Monetization** - Revolutionary automation-first revenue generation protocols
- **✨ Transformative Insights** - Acquire asynchronous data, detect convergence, generate epiphanies, realize transformative insights in real-time
- **🔀 Merge Conflict Resolution** - Automated conflict detection, analysis, and resolution with continuous learning
- **🔄 Upgrade Flywheel** - Iterative Observe → Reason → Act → Verify orchestrator that unifies all components into a self-improving refinement loop

### Two Distinct Systems

#### 🔍 Search Engine (`/search-engine/`)
A standalone, privacy-first search engine with:
- Quantum-enhanced search algorithms
- Edge-first architecture for global distribution
- Zero tracking and complete privacy
- Dynamic ingestion modes for real-time processing

**[→ Search Engine details](SYSTEM_SEPARATION.md)**

#### 🦜 Barrot Agent Dashboard (`/site/`)
Comprehensive automation platform featuring:
- Data Mastery & Protocol Development
- Competitor Surveillance Network
- Integrated Development Environment (IDE)
- Digital Audio Workstation (DAW)
- Web3 Integration Hub
  - **🌉 Connext Bridge** - Cross-chain asset transfers across 9+ networks
- NFT Marketplace
- Chameleon Chain Blockchain
- **🪙 Coin App Automation** - Passive income through geocaching, surveys, and games
- Operations Monitoring

**[→ Agent Dashboard details](SYSTEM_SEPARATION.md)**

### 🪙 Coin App Integration
Autonomous passive income generation through:
- **Geocaching Automation** - Automated location-based coin collection
- **Survey Completion** - AI-powered survey responses with demographic consistency
- **Game Optimization** - Strategic gameplay for maximum rewards
- **Income Tracking** - Real-time earnings dashboard and analytics

**[→ Read Coin App Documentation](docs/COIN_APP_README.md)**

### 🌉 Connext Bridge Integration
Cross-chain bridge for seamless asset transfers across multiple blockchains:
- **Supported Networks** - Ethereum, Polygon, Arbitrum, Optimism, BNB Chain, Base, Linea, Gnosis, and more
- **Supported Assets** - ETH, WETH, USDC, USDT, DAI
- **Cross-Chain Messaging** - xCall for cross-chain Solidity calls
- **Zero Slippage Tokens** - xERC20 for cross-chain native tokens
- **Chain Abstraction** - Build dApps that work across any supported chain
- **Bridge Portal** - https://bridge.connext.network
- **Analytics** - Real-time monitoring via ConnextScan explorer

**Key Features:**
- **Modular Verification** - Inherits security from canonical bridges
- **Fast Transfers** - Average bridge time under 5 minutes
- **Trust-Minimized** - No external validators required
- **Developer-Friendly** - Simple integration with comprehensive documentation

**[→ View Connext Integration](docs/CONNEXT_INTEGRATION.md)**

### 🤖 AI Tools Configuration
System prompts and AI models for autonomous operations:
- **GPT-4** - Complex reasoning and decision-making
- **Claude-3** - Long context processing and analysis
- **Vision AI** - UI interaction and navigation
- **Specialized Tools** - Survey completion, game strategy, route optimization

### 📧 Email Intelligence Processing
Barrot can analyze emails to extract useful and actionable information:

#### Capabilities
- **Content Analysis** - Parse and understand email content, attachments, and metadata
- **Relevance Scoring** - Determine usefulness based on Barrot's goals and context
- **Action Extraction** - Identify tasks, requests, deadlines, and opportunities
- **Learning Detection** - Extract technical content and educational resources
- **Spam Filtering** - Identify and filter low-value content
- **Priority Ranking** - Rank emails by potential value and urgency
- **Resource Extraction** - Extract URLs, documents, and references
- **AGI Integration** - Deep understanding using AGI reasoning
- **Quantum Optimization** - Prioritize actions using quantum entanglement

#### Email Categories
- **Action Required** - Tasks, requests, deadlines
- **Learning Opportunities** - Technical content, tutorials, research
- **Business Opportunities** - Jobs, partnerships, collaborations
- **Intelligence** - Market trends, insights, competitor info
- **Social** - Networking, relationship building
- **Informational** - Updates, newsletters, notifications

**[→ View Email-Insight Spell](spells/email-insight.md)**

### Agent Spells
- **Ω-Ingest** (Omega-Ingest) - Quantum data assimilation
- **Keyseer's Insight** - Intelligent key analysis
- **Character-Capability-Explorer** - Fictional character ability transformation
- **Email-Insight** - Email analysis and intelligence extraction

### 🎭 Fictional Character Capability Exploration
Barrot can explore and transform abilities from fictional characters into real-world functionalities:

#### Character Genres
- **Movies** - Superheroes, sci-fi, fantasy, action
- **Books** - Science fiction, fantasy, comics, novels
- **Cartoons** - Anime, animation, web series
- **Video Games** - RPG, action-adventure, strategy, MMO

#### Example Transformations
- **Teleportation** → Instant data routing and edge computing
- **Mind Reading** → Advanced NLP and sentiment analysis
- **Super Speed** → Parallel processing and optimization
- **Time Manipulation** → Temporal data analysis and prediction
- **Shape-Shifting** → Adaptive algorithms and polymorphic code

#### Featured Character Profiles
- **Iron Man** - AI orchestration, energy optimization, modular architecture
- **Neo (The Matrix)** - Deep system analysis, performance optimization, self-healing
- **Paul Atreides (Dune)** - Predictive analytics, high-performance computing
- **Avatar Aang** - Multi-resource management, power modes, holistic integration
- **Link (Zelda)** - Tool utilization, algorithm solving, exploration systems

**[→ Explore Character Capabilities](docs/CHARACTER_CAPABILITIES_GUIDE.md)**

**[→ View Character-Capability-Explorer Spell](spells/character-capability-explorer.md)**

### Data Resources
The agent can access and process data from:
- Kaggle datasets
- GitHub repositories
- Research papers
- Video platforms
- Podcasts and interviews
- Books and journals
- And many more sources...

### 🐍 Dependency Micro-Ingestion System
Barrot continuously learns from the Python ecosystem to enhance its capabilities:

#### Ingested Dependencies (21+ packages)
- **ML/AI**: PyTorch, TensorFlow, scikit-learn, Transformers (Hugging Face)
- **Scientific**: Python, NumPy, SciPy, asyncio
- **Data Science**: Pandas, Matplotlib, Seaborn
- **Web**: Flask, Django, FastAPI
- **Utilities**: Requests, httpx, Pydantic, pytest
- **Database**: SQLAlchemy
- **Deployment**: Uvicorn, Gunicorn

#### Capabilities
- **Architecture Analysis** - Design patterns, components, modules
- **API Extraction** - Function signatures, parameters, examples
- **Optimization Engine** - Generates Barrot-specific performance recommendations
- **Best Practices** - Security, performance, patterns
- **Continuous Updates** - Weekly re-ingestion, version tracking
- **Integration Intelligence** - How to best leverage dependencies in Barrot

#### Generated Outputs
- 21+ dependency knowledge files (JSON)
- 4+ optimization recommendations (Critical, High, Medium priority)
- Complete taxonomy by category, priority, use case
- Integration notes for Barrot systems

**[→ View Dependency Ingestion README](DEPENDENCY_MICRO_INGESTION_README.md)**  
**[→ View Configuration](dependency-ingestion-config.yaml)**

**Usage:**
```bash
# Run full ingestion
python3 dependency_micro_ingestion.py

# View examples
python3 example_dependency_ingestion.py
```

## 🔧 Configuration

### Build Manifest
The `build_manifest.yaml` file tracks:
- Build signature and timestamp
- Active modules
- Rail status (ingestion, deployment, microagent, etc.)
- Resource connections
- Provenance hash

### Workflows
Automated workflows handle:
- Build manifest updates
- Repository cleanup
- Dashboard publishing
- Bundle management
- Barrot-SHRM ping-pong health monitoring

### 22-Agent Entanglement Pingpong System
Barrot defers complex cognitive processing to an external 22-agent entanglement system:
- **Management**: External (Sean's 22-agent system)
- **Configuration**: `pingpong-config.yaml`
- **Emitter**: `pingpong_emitter.py` Python module
- **Enforcement**: Non-negotiable external control

**Usage Example:**
```python
from pingpong_emitter import emit_pingpong_request

payload = {
    "topic": "MMI Self-Ingestion",
    "glyph": "GLYPH_MMI",
    "recursion_depth": "∞",
    "notes": "Triggering recursive cognition exchange"
}

emit_pingpong_request(payload)  # Creates pingpong_request.json
```

The external system monitors commits to `pingpong_request.json` and processes requests automatically.

## 📊 Monitoring

### Web Dashboards
Access the live dashboards at:
```
# Barrot Agent Dashboard
https://barrot-agent.github.io/Barrot-Agent/site/

# Search Engine
https://barrot-agent.github.io/Barrot-Agent/search-engine/
```

### GitHub Actions
Monitor workflow runs:
```
https://github.com/Barrot-Agent/Barrot-Agent/actions
```

### Build Status
Check current build status:
```bash
cat build_manifest.yaml
```

View recent activity:
```bash
cat memory-bundles/outcome-relay.md | tail -20
```

## 🚀 Deployment

Barrot-Agent can be deployed to multiple cloud platforms:

- **GitHub Pages** (Current): https://barrot-agent.github.io/Barrot-Agent/
- **Heroku**: One-click deployment with `app.json`
- **Render**: Static site deployment with `render.yaml`
- **Railway**: Docker-based deployment with `railway.json`
- **Fly.io**: Global edge deployment with `fly.toml`
- **Docker**: Self-hosted container deployment

**[📖 Deployment**: use the [Dockerfile](Dockerfile) / [docker-compose.yml](docker-compose.yml) — `docker compose up --build`**

### Quick Deploy

[![Deploy to Heroku](https://www.herokucdn.com/deploy/button.svg)](https://heroku.com/deploy?template=https://github.com/Barrot-Agent/Barrot-Agent)

### Docker

```bash
docker build -t barrot-agent .
docker run -p 8080:8080 barrot-agent
```

## 🤝 Contributing

Contributions are welcome! Please feel free to:
- Submit issues
- Create pull requests
- Improve documentation
- Add new features

## 📄 License

ISC License - See repository for details

## 🔗 Links

- **Repository**: https://github.com/Barrot-Agent/Barrot-Agent
- **Dashboard**: https://barrot-agent.github.io/Barrot-Agent/
- **Issues**: https://github.com/Barrot-Agent/Barrot-Agent/issues

## 📚 Documentation

> **Data Unification (2026-06-17):** All root-level markdown docs have been consolidated
> into the `docs/` directory. The originals remain at the root as legacy references.

### Consolidated Docs (`docs/`)

| File | Contents |
|------|----------|
| [docs/ingestion.md](docs/ingestion.md) | Ingestion manifest, data transformation, micro-ingestion systems |
| [docs/agi.md](docs/agi.md) | AGI architecture, implementation summaries, quantum AGI |
| [docs/millennium_problems.md](docs/millennium_problems.md) | Millennium Problems research, status, transformative insights |
| [docs/character_capabilities.md](docs/character_capabilities.md) | Character capability system, Chameleon chain, dynamic search |
| [docs/email.md](docs/email.md) | Email processing, feature summary, quickstart |
| [docs/monetization.md](docs/monetization.md) | MMI, monetization protocols, COIN app, Connext bridge |
| [docs/research.md](docs/research.md) | Advanced propulsion & energy research |
| [docs/system.md](docs/system.md) | System architecture, merge conflict guide, ops |
| [docs/STEP5_BARROT_INITIATIVE.md](docs/STEP5_BARROT_INITIATIVE.md) | Data unification initiative — Step 5 self-directed work |

### Data Layer (`data/`)

| File | Contents |
|------|----------|
| [data/registry.py](data/registry.py) | Central data registry — typed loaders with caching |
| [data/schemas.py](data/schemas.py) | Canonical TypedDict schemas for all data domains |
| [data/merge_conflict_unified.json](data/merge_conflict_unified.json) | Unified merge-conflict knowledge base |
| [data/millennium_problems_unified.json](data/millennium_problems_unified.json) | All 7 Millennium Problems with metadata |
| [data/mmi_monetization_unified.json](data/mmi_monetization_unified.json) | MMI recommendations, protocols, council weights |
| [data/character_capabilities_unified.json](data/character_capabilities_unified.json) | Character database + discovered capabilities |
| [data/longevity_unified.json](data/longevity_unified.json) | Longevity research knowledge base template |
| [data/biomarker_tracking.json](data/biomarker_tracking.json) | Biomarker timeline and trial tracking template |
| [data/reprogramming_protocols.json](data/reprogramming_protocols.json) | Epigenetic reprogramming protocol library template |

### Longevity Integration Quick Usage

```bash
python -m pytest tests/test_longevity_modules.py --no-cov

python - <<'PY'
from longevity_micro_ingestion import LongevityMicroIngestion
payload = LongevityMicroIngestion().build_unified_payload(
    paper_text="Transient Oct4/Sox2/Klf4/c-Myc expression improved NAD+ and epigenetic clocks.",
    trial_records=[],
    methylation_samples=[],
    biomarker_measurements={}
)
print(payload["research_domain"], payload["omega_ingest"]["compatibility"])
PY
```

### Legacy Root-Level Docs

- **🔮 [Quantum AGI Integration](docs/QUANTUM_AGI_INTEGRATION.md)** — see [docs/agi.md](docs/agi.md)
- **✨ [Transformative Insights Guide](docs/TRANSFORMATIVE_INSIGHTS_GUIDE.md)** — see [docs/millennium_problems.md](docs/millennium_problems.md)
- **🔄 [System Separation Architecture](SYSTEM_SEPARATION.md)** — see [docs/system.md](docs/system.md)
- **🪙 [Coin App Integration](docs/COIN_APP_README.md)** — see [docs/monetization.md](docs/monetization.md)
- **🌉 [Connext Bridge Integration](docs/CONNEXT_INTEGRATION.md)** — see [docs/monetization.md](docs/monetization.md)
- **📧 [Email Processing Guide](EMAIL_PROCESSING_GUIDE.md)** — see [docs/email.md](docs/email.md)
- **🎭 [Character Capabilities](docs/CHARACTER_CAPABILITIES_GUIDE.md)** — see [docs/character_capabilities.md](docs/character_capabilities.md)
- **📥 [Ingestion Manifest](INGESTION_MANIFEST.md)** — see [docs/ingestion.md](docs/ingestion.md)
- **🔀 [Merge Conflict Resolution Guide](MERGE_CONFLICT_RESOLUTION_GUIDE.md)** — see [docs/system.md](docs/system.md)
- **🧮 [Millennium Problems Status](MILLENNIUM_PROBLEMS_STATUS.md)** — see [docs/millennium_problems.md](docs/millennium_problems.md)
- **🚀 [Advanced Propulsion Research](docs/ADVANCED_PROPULSION_RESEARCH.md)** — see [docs/research.md](docs/research.md)
- **🎯 [MMI Implementation Guide](MMI_IMPLEMENTATION.md)** — see [docs/monetization.md](docs/monetization.md)

## 💰 Support Barrot-Agent

Love Barrot-Agent? Consider starring the repository and reporting issues —
that is currently the best way to support development.

---

**Barrot-Agent** - Intelligent automation and data processing at your fingertips 🦜✨

## Product Foundry — Phase 1

The repository's self-guided digital-download product is staged for review; it is not published or for sale. The product specification, research, deliverables, test evidence, pricing, and release gates are maintained in [products/github-pr-template-pack-self-guided/](products/github-pr-template-pack-self-guided/). The consolidated Foundry status and remaining publication blockers are in [docs/PRODUCT_FOUNDRY_STATUS.md](docs/PRODUCT_FOUNDRY_STATUS.md).

Current customer-facing product: **GitHub PR Template Pack — Self-Guided Checklist & Templates for Clean Pull Requests**. Staging prices are $9 / $19 / $39; no live price or transaction exists. Publication requires separate written authorization.

## Historical GitHub MCP setup note
The prior integration README documented the GitHub remote at `https://api.githubcopilot.com/mcp/`, requiring a least-privilege `GITHUB_MCP_TOKEN` in the OpenCode service environment. It stated that authentication was not verified until a health check and test request succeeded, and that the OAuth flow was unavailable because dynamic client registration was unsupported. Treat this as historical setup guidance, not current connectivity proof.

## MCP connection evidence
Files under `results/mcp_sync/` are timestamped snapshots, not live connection guarantees. The main-branch Nov 15 snapshot showed the GitHub remote connected and local stdio servers unreachable in that capture. The Nov 13 LunaRoute snapshot is archived as historical evidence only. Re-test authentication, endpoint scope, and data flow before claiming any provider is connected.
