"""Configuration constants for the Cassius orchestration engine."""

import os

# ── Ollama ─────────────────────────────────────────────
OLLAMA_BASE_URL = os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434")
OLLAMA_CHAT_ENDPOINT = f"{OLLAMA_BASE_URL}/api/chat"
OLLAMA_TAGS_ENDPOINT = f"{OLLAMA_BASE_URL}/api/tags"

# ── Timeouts ───────────────────────────────────────────
DEFAULT_TIMEOUT = 120           # seconds per dispatch call
HEAVY_MODEL_TIMEOUT = 300       # seconds for tier 3-4 models

# ── Escalation ─────────────────────────────────────────
MAX_RETRIES_PER_TIER = 1        # retry once at same tier before escalating
MAX_TOTAL_ATTEMPTS = 6          # hard cap on total dispatch attempts

# ── Context ────────────────────────────────────────────
DEFAULT_CTX_SIZE = 8192
HEAVY_CTX_SIZE = 16384
DEFAULT_TEMPERATURE = 0.7

# ── Logging ────────────────────────────────────────────
LOG_DIR = os.environ.get("CASSIUS_LOG_DIR", "workspace/logs")
LOG_FILE = os.path.join(LOG_DIR, "routing-log.json")

# ── Workspace ──────────────────────────────────────────
WORKSPACE_ROOT = os.environ.get("CASSIUS_WORKSPACE", os.path.expanduser("~/workspace"))
