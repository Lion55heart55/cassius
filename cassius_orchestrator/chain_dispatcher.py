"""
chain_dispatcher.py — Agent-to-agent handoff system for Cassius.

Enables multi-agent task chains where one agent can delegate subtasks
to specialist agents, receive their output, and incorporate it into
a final response.

Two modes:
  1. PLANNED CHAIN: You define the chain upfront
     chain = [
         ChainStep(agent="goblin", task="extract the function names from this code"),
         ChainStep(agent="smith", task="write unit tests for: {prev}"),
         ChainStep(agent="tribune", task="review these unit tests: {prev}"),
     ]
     result = chain_dispatch(chain)

  2. AUTO CHAIN: The orchestrator detects subtask needs and farms them out
     result = auto_chain("refactor server.py and write tests for it")
     → classifier splits into subtasks → each goes to the right agent

Integrates with existing models (Handoff, Task, DispatchResult) and
the escalation engine. All local Ollama, zero external dependencies.
"""

import json
import time
import logging
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone

import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from dispatcher import dispatch, ping_ollama
from memory_manager import save_session

logger = logging.getLogger("cassius.chain")

# Agent registry — maps agent IDs to their Ollama models
# This reads from openclaw.json at runtime
OPENCLAW_ROOT = os.path.expanduser(r"~\.openclaw")
REGISTRY_CACHE: dict[str, str] | None = None


def _load_registry() -> dict[str, str]:
    """Load agent ID → model mapping from openclaw.json."""
    global REGISTRY_CACHE
    if REGISTRY_CACHE is not None:
        return REGISTRY_CACHE

    path = os.path.join(OPENCLAW_ROOT, "openclaw.json")
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        agents = data.get("agents", {}).get("list", [])
        REGISTRY_CACHE = {}
        for a in agents:
            model = a.get("model", "")
            if model.startswith("ollama/"):
                model = model[7:]
            REGISTRY_CACHE[a["id"]] = model
        return REGISTRY_CACHE
    except Exception as e:
        logger.error(f"Failed to load registry: {e}")
        return {}


def _resolve_agent(agent_id: str) -> tuple[str, str]:
    """Resolve agent ID to (name, model). Raises if not found."""
    registry = _load_registry()
    if agent_id not in registry:
        raise ValueError(f"Unknown agent: {agent_id}. Available: {list(registry.keys())}")
    return agent_id, registry[agent_id]


# ── Chain Step ─────────────────────────────────────────

@dataclass
class ChainStep:
    """A single step in a multi-agent chain."""
    agent: str              # Agent ID (e.g., "smith", "tribune")
    task: str               # Task prompt. Use {prev} to inject previous step's output
    role: str = ""          # Optional role override
    timeout: int = None     # Optional timeout override
    temperature: float = 0.7

    # Filled after execution
    response: str = ""
    success: bool = False
    elapsed_s: float = 0.0
    error: str = ""


@dataclass
class ChainResult:
    """Result of a full chain execution."""
    steps: list[ChainStep]
    final_response: str = ""
    total_elapsed_s: float = 0.0
    success: bool = False
    chain_log: list[dict] = field(default_factory=list)

    def summary(self) -> str:
        """Human-readable chain summary."""
        lines = [f"Chain: {len(self.steps)} steps, {self.total_elapsed_s:.1f}s total"]
        for i, step in enumerate(self.steps):
            status = "OK" if step.success else "FAIL"
            lines.append(f"  {i+1}. [{status}] {step.agent} ({step.elapsed_s:.1f}s)")
        lines.append(f"  Result: {'SUCCESS' if self.success else 'FAILED'}")
        return "\n".join(lines)


# ── Planned Chain ──────────────────────────────────────

def chain_dispatch(steps: list[ChainStep], stop_on_failure: bool = True) -> ChainResult:
    """
    Execute a planned chain of agent steps.
    
    Each step can reference {prev} in its task to inject the previous
    step's output. Steps execute sequentially.
    
    Args:
        steps: List of ChainStep defining the chain
        stop_on_failure: If True, abort chain on first failure
        
    Returns:
        ChainResult with all step outcomes
    """
    if not ping_ollama():
        return ChainResult(
            steps=steps,
            success=False,
            chain_log=[{"error": "Ollama not running"}],
        )

    total_start = time.time()
    prev_output = ""
    chain_log = []

    for i, step in enumerate(steps):
        # Resolve agent
        try:
            agent_name, model = _resolve_agent(step.agent)
        except ValueError as e:
            step.error = str(e)
            step.success = False
            chain_log.append({"step": i + 1, "agent": step.agent, "error": str(e)})
            if stop_on_failure:
                break
            continue

        # Inject previous output into task
        task_prompt = step.task
        if "{prev}" in task_prompt and prev_output:
            task_prompt = task_prompt.replace("{prev}", prev_output)

        # Dispatch
        logger.info(f"[Chain] Step {i+1}/{len(steps)}: {agent_name} ({model})")
        print(f"  Step {i+1}/{len(steps)}: [{agent_name}] Working...", end="", flush=True)
        result = dispatch(
            agent_name=agent_name,
            agent_model=model,
            prompt=task_prompt,
            agent_role=step.role,
            timeout=step.timeout,
            temperature=step.temperature,
        )
        print(f" done ({result['elapsed_s']}s)")

        step.response = result["response"]
        step.success = result["success"]
        step.elapsed_s = result["elapsed_s"]
        step.error = result.get("error", "")

        chain_log.append({
            "step": i + 1,
            "agent": agent_name,
            "model": model,
            "success": step.success,
            "elapsed_s": step.elapsed_s,
            "response_length": len(step.response),
        })

        if step.success:
            prev_output = step.response
        elif stop_on_failure:
            logger.warning(f"[Chain] Step {i+1} failed, aborting chain")
            break

    total_elapsed = round(time.time() - total_start, 2)
    all_succeeded = all(s.success for s in steps if s.response or s.error)

    result = ChainResult(
        steps=steps,
        final_response=prev_output,
        total_elapsed_s=total_elapsed,
        success=all_succeeded,
        chain_log=chain_log,
    )

    # Save chain to memory
    task_summary = " → ".join(f"{s.agent}:{s.task[:30]}" for s in steps)
    save_session(
        task=f"[CHAIN] {task_summary}",
        agent_name="chain",
        response=prev_output[:500],
        success=all_succeeded,
        elapsed_s=total_elapsed,
    )

    return result


# ── Auto Chain (classifier-driven) ─────────────────────

# Subtask patterns that trigger delegation
SUBTASK_PATTERNS = {
    "write code": "smith",
    "write a function": "smith",
    "write tests": "smith",
    "unit test": "smith",
    "refactor": "architect",
    "review": "tribune",
    "evaluate": "tribune",
    "critique": "tribune",
    "plan": "praetor",
    "design": "praetor",
    "architecture": "architect",
    "research": "scout",
    "find": "scout",
    "search": "scout",
    "summarize": "goblin",
    "translate": "goblin",
    "explain": "goblin",
    "reason": "oracle-minor",
    "analyze": "oracle-minor",
    "complex": "sovereign",
}

# Agent specialties for the planner prompt
AGENT_ROSTER = """Available agents and their specialties:
- goblin (qwen3:4b): Fast, simple tasks — summaries, translations, quick answers
- scout (qwen3:8b): Research, information gathering, file scanning
- shield (qwen3:8b): General tasks, default handler
- smith (qwen2.5-coder:7b): Code writing, implementation, debugging
- tribune (qwen3:14b): Review, quality evaluation, critique
- architect (qwen2.5-coder:14b): Code architecture, refactoring, system design
- praetor (phi4:latest): Planning, strategy, reasoning
- oracle-minor (deepseek-r1:8b): Analysis, deep reasoning on focused problems
- varro (qwen3-coder:30b): Heavy code tasks, large refactors
- reaper (qwen3:30b): Complex multi-part tasks
- sovereign (deepseek-r1:32b): Last resort, hardest problems only
"""


def auto_chain(
    user_input: str,
    planner_agent: str = "tribune",
    max_steps: int = 4,
) -> ChainResult:
    """
    Automatically decompose a task into subtasks and chain agents.
    
    Uses a planner agent (default: Tribune) to break down the task,
    then executes each subtask with the appropriate specialist.
    
    Args:
        user_input: The user's task description
        planner_agent: Which agent plans the chain (default: tribune)
        max_steps: Maximum number of chain steps
        
    Returns:
        ChainResult from executing the planned chain
    """
    # Step 1: Have the planner decompose the task
    plan_prompt = f"""Break this task into {max_steps} or fewer sequential subtasks.
For each subtask, assign the best agent from the roster below.

TASK: {user_input}

{AGENT_ROSTER}

Respond ONLY with a JSON array, no other text, no markdown backticks:
[
  {{"agent": "agent_id", "task": "specific subtask description"}},
  {{"agent": "agent_id", "task": "specific subtask description. Use the output from the previous step: {{prev}}"}}
]

Rules:
- Use {{prev}} in a task to reference the previous step's output
- Pick the smallest capable agent for each subtask
- Don't use sovereign unless absolutely necessary
- Keep subtasks specific and actionable
- Maximum {max_steps} steps
"""

    planner_name, planner_model = _resolve_agent(planner_agent)

    logger.info(f"[AutoChain] Planning with {planner_name}...")
    plan_result = dispatch(
        agent_name=planner_name,
        agent_model=planner_model,
        prompt=plan_prompt,
        temperature=0.3,
    )

    if not plan_result["success"]:
        return ChainResult(
            steps=[],
            success=False,
            chain_log=[{"error": f"Planner failed: {plan_result['error']}"}],
        )

    # Step 2: Parse the plan
    steps = _parse_plan(plan_result["response"], max_steps)
    if not steps:
        # Fallback: try simple pattern matching
        steps = _simple_decompose(user_input, max_steps)

    if not steps:
        # Last fallback: just run it as a single task on tribune
        steps = [ChainStep(agent="tribune", task=user_input)]

    logger.info(f"[AutoChain] Plan: {len(steps)} steps")
    for i, s in enumerate(steps):
        logger.info(f"  {i+1}. {s.agent}: {s.task[:60]}")

    # Step 3: Execute the chain
    return chain_dispatch(steps)


def _parse_plan(response: str, max_steps: int) -> list[ChainStep]:
    """Parse the planner's JSON response into ChainSteps."""
    # Strip markdown fences
    clean = response.strip()
    clean = re.sub(r"^```(?:json)?\s*", "", clean)
    clean = re.sub(r"\s*```$", "", clean)

    # Find JSON array in response
    match = re.search(r"\[.*\]", clean, re.DOTALL)
    if not match:
        logger.warning("[AutoChain] No JSON array found in planner response")
        return []

    try:
        plan = json.loads(match.group())
    except json.JSONDecodeError as e:
        logger.warning(f"[AutoChain] JSON parse error: {e}")
        return []

    if not isinstance(plan, list):
        return []

    steps = []
    registry = _load_registry()
    for item in plan[:max_steps]:
        agent = item.get("agent", "").lower()
        task = item.get("task", "")
        if not agent or not task:
            continue
        # Validate agent exists
        if agent not in registry:
            # Try to find closest match
            agent = _fuzzy_match_agent(agent, registry)
            if not agent:
                continue
        steps.append(ChainStep(agent=agent, task=task))

    return steps


def _fuzzy_match_agent(name: str, registry: dict) -> str | None:
    """Try to match a mistyped agent name."""
    name_lower = name.lower().strip()
    for agent_id in registry:
        if name_lower in agent_id or agent_id in name_lower:
            return agent_id
    return None


def _simple_decompose(user_input: str, max_steps: int) -> list[ChainStep]:
    """
    Fallback: pattern-match the task to a simple chain.
    Used when the planner fails to produce valid JSON.
    """
    input_lower = user_input.lower()
    steps = []

    # Check for compound tasks (contains "and", "then", multiple verbs)
    if " and " in input_lower or " then " in input_lower:
        # Split on "and" / "then"
        parts = re.split(r"\s+(?:and|then)\s+", user_input, maxsplit=max_steps - 1)
        for part in parts:
            agent = _match_subtask_agent(part)
            steps.append(ChainStep(agent=agent, task=part.strip()))
    else:
        # Single task — check if it needs review
        agent = _match_subtask_agent(user_input)
        steps.append(ChainStep(agent=agent, task=user_input))

        # Add review step if the task seems substantial
        if len(user_input) > 50 and agent != "tribune":
            steps.append(ChainStep(
                agent="tribune",
                task="Review the following output for quality and correctness: {prev}",
            ))

    return steps[:max_steps]


def _match_subtask_agent(text: str) -> str:
    """Match a subtask description to the best agent via keywords."""
    text_lower = text.lower()
    for pattern, agent in SUBTASK_PATTERNS.items():
        if pattern in text_lower:
            return agent
    return "shield"  # Default
