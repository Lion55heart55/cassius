"""
dispatcher.py — Dispatches tasks to local Ollama agents with governance-aware system prompts.

Sends requests to the local Ollama API (http://localhost:11434) with system prompts
that include SOUL.md, USER.md, and agent identity. Zero external dependencies.

INTEGRATION NOTE: If you already have a dispatcher.py, the key change is:
  1. Import governance_loader
  2. Call governance.build_system_prompt(agent_name, agent_role) 
  3. Pass that as the 'system' field in the Ollama payload
  
Everything below is the full dispatcher for reference. Merge what you need.
"""

import json
import time
import logging
from urllib.request import urlopen, Request
from urllib.error import URLError

from governance_loader import get_loader
from memory_manager import build_memory_prompt

logger = logging.getLogger("cassius.dispatcher")

# Local Ollama endpoint — no external network calls
OLLAMA_BASE_URL = "http://localhost:11434"
OLLAMA_GENERATE = f"{OLLAMA_BASE_URL}/api/generate"
OLLAMA_CHAT = f"{OLLAMA_BASE_URL}/api/chat"

# Timeouts (seconds) — generous for big local models
DEFAULT_TIMEOUT = 300  # 5 min for large models like deepseek:32b
SMALL_MODEL_TIMEOUT = 60  # 1 min for goblin/soldier tier


def dispatch(
    agent_name: str,
    agent_model: str,
    prompt: str,
    agent_role: str = "",
    timeout: int = None,
    temperature: float = 0.7,
    use_chat_api: bool = False,
) -> dict:
    """
    Dispatch a task to a local Ollama agent.
    
    Args:
        agent_name: Name of the agent (e.g., "Tribune", "Varro")
        agent_model: Ollama model tag (e.g., "qwen3:8b", "deepseek-r1:7b")
        prompt: The user/task prompt to send
        agent_role: Optional role description for the agent
        timeout: Request timeout in seconds (auto-detected if None)
        temperature: Sampling temperature
        use_chat_api: Use /api/chat instead of /api/generate
        
    Returns:
        dict with keys: success, response, model, agent, elapsed_s, error
    """
    # Build governance-aware system prompt
    governance = get_loader()
    system_prompt = governance.build_system_prompt(agent_name, agent_role)

    # Inject memory context (recent sessions + durable truths)
    memory_context = build_memory_prompt()
    if memory_context:
        system_prompt = system_prompt + "\n\n---\n\n" + memory_context

    # Auto-detect timeout based on model size hints
    if timeout is None:
        timeout = _guess_timeout(agent_model)

    start = time.time()

    try:
        if use_chat_api:
            result = _call_chat(agent_model, system_prompt, prompt, temperature, timeout)
        else:
            result = _call_generate(agent_model, system_prompt, prompt, temperature, timeout)

        elapsed = round(time.time() - start, 2)

        return {
            "success": True,
            "response": result,
            "model": agent_model,
            "agent": agent_name,
            "elapsed_s": elapsed,
            "error": None,
        }

    except URLError as e:
        elapsed = round(time.time() - start, 2)
        error_msg = f"Ollama connection failed: {e.reason}"
        logger.error(f"[{agent_name}] {error_msg}")
        return {
            "success": False,
            "response": "",
            "model": agent_model,
            "agent": agent_name,
            "elapsed_s": elapsed,
            "error": error_msg,
        }
    except KeyboardInterrupt:
        elapsed = round(time.time() - start, 2)
        logger.warning(f"[{agent_name}] Interrupted by user after {elapsed}s")
        return {
            "success": False,
            "response": "",
            "model": agent_model,
            "agent": agent_name,
            "elapsed_s": elapsed,
            "error": "Interrupted by user",
        }
    except Exception as e:
        elapsed = round(time.time() - start, 2)
        error_msg = f"Dispatch error: {str(e)}"
        logger.error(f"[{agent_name}] {error_msg}")
        return {
            "success": False,
            "response": "",
            "model": agent_model,
            "agent": agent_name,
            "elapsed_s": elapsed,
            "error": error_msg,
        }


def _call_generate(model: str, system: str, prompt: str, temp: float, timeout: int) -> str:
    """Call Ollama /api/generate endpoint. Streams and collects full response."""
    payload = {
        "model": model,
        "system": system,
        "prompt": prompt,
        "stream": False,
        "options": {
            "temperature": temp,
        },
    }
    return _ollama_post(OLLAMA_GENERATE, payload, timeout)


def _call_chat(model: str, system: str, prompt: str, temp: float, timeout: int) -> str:
    """Call Ollama /api/chat endpoint with messages format."""
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": prompt},
        ],
        "stream": False,
        "options": {
            "temperature": temp,
        },
    }
    data = json.loads(_ollama_post_raw(OLLAMA_CHAT, payload, timeout))
    return data.get("message", {}).get("content", "")


def _ollama_post(url: str, payload: dict, timeout: int) -> str:
    """POST to Ollama and return the response text."""
    raw = _ollama_post_raw(url, payload, timeout)
    data = json.loads(raw)
    return data.get("response", "")


def _ollama_post_raw(url: str, payload: dict, timeout: int) -> str:
    """Raw POST to Ollama, returns response body as string."""
    body = json.dumps(payload).encode("utf-8")
    req = Request(url, data=body, headers={"Content-Type": "application/json"})
    with urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8")


def _guess_timeout(model: str) -> int:
    """Guess a reasonable timeout based on model name/size."""
    model_lower = model.lower()
    # Big models get more time
    if any(tag in model_lower for tag in ["32b", "27b", "70b", "qwq"]):
        return DEFAULT_TIMEOUT
    # Small models are fast
    if any(tag in model_lower for tag in ["1b", "3b", "0.5b", "1.5b"]):
        return SMALL_MODEL_TIMEOUT
    # Default for mid-tier
    return 120


def ping_ollama() -> bool:
    """Check if Ollama is running locally."""
    try:
        with urlopen(OLLAMA_BASE_URL, timeout=5) as resp:
            return resp.status == 200
    except Exception:
        return False


def list_local_models() -> list[str]:
    """List models available in local Ollama."""
    try:
        with urlopen(f"{OLLAMA_BASE_URL}/api/tags", timeout=10) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return [m["name"] for m in data.get("models", [])]
    except Exception:
        return []
