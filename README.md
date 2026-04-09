# Cassius

**A fully local, zero-dependency AI agent system with 21 agents, governance-aware prompts, persistent memory, and agent-to-agent handoffs.**

No cloud. No API keys. No subscriptions. Runs entirely on your hardware via [Ollama](https://ollama.com).

---

## What is this?

Cassius is a command-line AI agent orchestrator that coordinates 21 local language models organized into 5 tiers. You give it a task from your terminal, and it routes it to the right agent, reviews the output, escalates if needed, and remembers everything for next time.

```
cassius "find bugs in my code" --file server.py
cassius "write a REST API and review it" --chain "smith>tribune"
cassius --recall "what did we decide about auth"
cassius --status
```

Everything runs on your machine through Ollama. The only cost is electricity.

## Features

- **21 named agents** across 5 tiers (Goblin → Soldier → Centurion → Consul → Sovereign), each with a specific model and role
- **Governance-aware prompts** — SOUL.md, USER.md, BOOTSTRAP.md, and IDENTITY.md are auto-injected into every agent dispatch
- **Agent-to-agent handoffs** — chain agents together manually (`smith>tribune`) or let Tribune auto-plan the chain
- **File-aware analysis** — point agents at your actual code files with `--file`, supports globs
- **Persistent memory** — every session auto-saves, agents get recent context injected automatically, search past sessions with `--recall`
- **LLM-assisted review** — Tribune evaluates output quality via actual inference, not just regex checks
- **Overnight autonomous work** — queue tasks with priorities, run them unattended via cron/Task Scheduler
- **CLI-first** — one command from any terminal, works in PowerShell, CMD, and bash
- **Zero external dependencies** — pure Python stdlib (`urllib`, `json`, `os`). No pip installs. No frameworks.

## Requirements

- **Python 3.11+**
- **[Ollama](https://ollama.com)** running locally with models pulled
- **Windows, macOS, or Linux** (developed on Windows, portable to any OS)
- **8GB+ RAM** recommended (16GB+ for larger models like 30B/32B)

## Quick start

### 1. Install Ollama and pull models

```bash
# Install Ollama from https://ollama.com
# Then pull at minimum these models:
ollama pull qwen3:4b
ollama pull qwen3:8b
ollama pull qwen3:14b
```

For the full 21-agent setup, see [Model roster](#model-roster) below.

### 2. Clone this repo

```bash
git clone https://github.com/YOUR_USERNAME/cassius.git
cd cassius
```

### 3. Set up the workspace

```bash
# Copy the orchestrator and governance docs
mkdir -p ~/.openclaw/workspace/cassius_orchestrator
mkdir -p ~/.openclaw/workspace/memory

cp cassius_orchestrator/*.py ~/.openclaw/workspace/cassius_orchestrator/
cp governance/*.md ~/.openclaw/workspace/
cp openclaw.json ~/.openclaw/
```

### 4. Add the CLI to your PATH

**Windows (PowerShell):**
```powershell
# Create a bin folder and add to PATH
mkdir ~/bin
cp cassius.ps1 ~/bin/
# Add C:\Users\YOURNAME\bin to your PATH via Environment Variables
```

**macOS/Linux:**
```bash
chmod +x cassius.sh
cp cassius.sh /usr/local/bin/cassius
```

### 5. Test it

```bash
cassius --status
cassius "hello" --no-review
```

## Usage

### Basic dispatch
```bash
cassius "explain quantum computing in 3 sentences"
```
Routes to Tribune (Centurion tier, default). Change the tier or target a specific agent:

```bash
cassius -t Goblin "what is 2+2"              # Fast, small model
cassius -t Sovereign "prove this theorem"      # Biggest model, last resort
cassius -a smith "write a fibonacci function"  # Specific agent by name
```

### File-aware mode
```bash
cassius "find bugs in this code" --file server.py
cassius "review all handlers" --file src/*.py
cassius "compare these" --file old.py new.py
```

Reads file content, truncates intelligently, and injects it into the prompt.

### Agent chains
```bash
# Manual chain: you pick the agents
cassius "write a sorting algorithm" --chain "smith>tribune"

# Auto chain: Tribune plans the decomposition
cassius "build a REST API with tests" --chain
```

In manual chains, each agent's output flows to the next via `{prev}`. In auto chains, Tribune breaks the task into subtasks and assigns specialists.

### Memory
```bash
# Search past sessions
cassius --recall "vendor pitch"
cassius --recall "ORION"

# Memory is automatic — every dispatch saves to ~/.openclaw/workspace/memory/
```

Agents get the last 3 days of session context + MEMORY.md durable truths injected into their system prompt automatically.

### Task queue (overnight work)
```bash
cassius "refactor all CSS files" --queue --priority high
cassius "write documentation for every module" --queue

# Run the queue manually:
python cassius_orchestrator/cron_runner.py

# Or set up a scheduled task (Windows):
# Run setup-cron.bat as Administrator for daily 2AM runs
```

### System info
```bash
cassius --status     # Ollama, governance, agents, queue
cassius --agents     # List all 21 agents with models
cassius --models     # List locally available Ollama models
```

## Architecture

```
Terminal
  │
  ▼
cassius CLI (cassius_cli.py)
  │
  ├── Governance Loader ──── SOUL.md, USER.md, BOOTSTRAP.md, IDENTITY.md
  ├── Memory Manager ─────── memory/*.md session logs + MEMORY.md truths
  │
  ▼
Dispatcher (dispatcher.py)
  │  Builds system prompt = governance + memory + agent identity
  │  Sends to local Ollama (localhost:11434)
  │
  ├── Single dispatch ────── One agent handles the task
  ├── Chain dispatch ─────── Multiple agents in sequence
  │     smith → tribune → architect
  │
  ▼
Reviewer (reviewer.py)
  │  Rule-based pre-check + Tribune LLM evaluation
  │
  ▼
Escalation Engine (escalation.py)
  │  Retry → Tribune review → Escalate to next tier
  │
  ▼
Response + routing block + session saved to memory
```

## Tier system

| Tier | Name | Default Agent | Model | Use case |
|------|------|--------------|-------|----------|
| 0 | Goblin | goblin | qwen3:4b | Fast simple tasks |
| 1 | Soldier | scout | qwen3:8b | General tasks, research |
| 2 | Centurion | tribune | qwen3:14b | Review, quality evaluation |
| 3 | Consul | praetor | phi4:latest | Planning, complex reasoning |
| 4 | Sovereign | sovereign | deepseek-r1:32b | Last resort, hardest problems |

## Model roster

The full 21-agent setup uses these Ollama models:

```
qwen3:4b          — goblin, whisper
qwen3:8b          — main, shield, scout
qwen3:14b         — tribune
qwen3:30b         — reaper, helldiver
qwen3-coder:30b   — varro
qwen2.5-coder:7b  — smith
qwen2.5-coder:14b — architect
phi4:latest       — praetor, ironhand
phi4-mini:latest  — scribe, quartermaster
mistral-small     — oracle
deepseek-r1:8b    — oracle-minor
deepseek-r1:32b   — sovereign
gemma4:e4b        — lysander
qwen3-vl:8b       — aegis
qwen3-vl:30b      — aegis-ascendant
```

You don't need all of them to start. Pull `qwen3:4b`, `qwen3:8b`, and `qwen3:14b` for a working 3-tier system.

## Governance docs

Cassius uses markdown files as governance documents that define how agents behave:

| File | Purpose |
|------|---------|
| `SOUL.md` | Core identity, values, behavioral rules |
| `USER.md` | User preferences, working style, priorities |
| `BOOTSTRAP.md` | Routing format, logging rules, output constraints |
| `IDENTITY.md` | Agent persona and voice |
| `MEMORY.md` | Durable truths, learned lessons, system doctrine |

These are injected into every agent's system prompt automatically. Edit them to change how your agents think and behave.

## Project structure

```
~/.openclaw/
├── openclaw.json                  # Agent registry (21 agents)
└── workspace/
    ├── SOUL.md                    # Governance docs
    ├── USER.md
    ├── BOOTSTRAP.md
    ├── IDENTITY.md
    ├── MEMORY.md
    ├── memory/                    # Session logs (auto-generated)
    │   ├── 2026-04-09.md
    │   └── ...
    ├── task-queue.json            # Overnight task queue
    └── cassius_orchestrator/
        ├── cassius_cli.py         # CLI entry point
        ├── dispatcher.py          # Ollama dispatch with governance + memory
        ├── reviewer.py            # Rule-based + Tribune LLM review
        ├── chain_dispatcher.py    # Agent-to-agent handoffs
        ├── memory_manager.py      # Persistent memory system
        ├── governance_loader.py   # Auto-loads governance docs
        ├── cron_runner.py         # Overnight autonomous runner
        ├── orchestrator.py        # Main orchestration loop
        ├── escalation.py          # Tier escalation engine
        ├── classifier.py          # Task classification
        ├── registry.py            # Agent registry
        ├── models.py              # Shared data models
        ├── config.py              # Configuration constants
        └── logger.py              # Routing logger
```

## Philosophy

- **Local first.** Your data never leaves your machine.
- **Zero dependencies.** Pure Python stdlib. No pip install, no frameworks, no lock-in.
- **Governance over chaos.** Agents follow rules defined in plain markdown. Change the rules, change the behavior.
- **Right-sized models.** Don't use a 32B model for "what is 2+2." The tier system matches task complexity to model size.
- **Memory matters.** Agents should know what happened yesterday without you telling them.
- **Supervised autonomy.** Agents work independently inside boundaries you define. Nothing runs without structure.

## Contributing

This project is in early development. If you want to contribute:

1. Fork the repo
2. Create a feature branch
3. Keep it zero-dependency (stdlib only)
4. Follow the governance-first philosophy
5. Submit a PR

## License

MIT License. See [LICENSE](LICENSE) for details.

## Credits

Built by Ethan Grant. Named after Cassius au Bellona — disciplined, principled, and bound by code rather than impulse.

Powered by [Ollama](https://ollama.com) and the open-source model community.
