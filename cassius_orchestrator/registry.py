"""Agent registry for the House of Cassius.

Every routable agent is defined here. If it's not in the registry, it doesn't exist at runtime.
"""

from __future__ import annotations
from .models import Agent, Capability


def _base_prompt(name: str, role: str, extra: str = "") -> str:
    """Build a minimal system prompt for a subagent."""
    lines = [
        f"You are {name}, a subagent in the House of Cassius.",
        f"Your role: {role}.",
        "Be concise, direct, and practical.",
        "Do not introduce yourself. Start with the answer.",
        "Your output is advisory — Cassius will review it before delivery.",
    ]
    if extra:
        lines.append(extra)
    return "\n".join(lines)


# ── Agent Definitions ──────────────────────────────────

_AGENTS: dict[str, Agent] = {}


def _register(agent: Agent) -> None:
    _AGENTS[agent.name] = agent


# Tier 0 — Triage
_register(Agent(
    name="Goblin",
    model="qwen3:4b",
    role="Lightweight utility and triage",
    tier=0,
    capabilities={Capability.TOOL_SAFE},
    system_prompt=_base_prompt("Goblin", "lightweight triage, formatting, and quick utility tasks"),
))

_register(Agent(
    name="Whisper",
    model="qwen3:4b",
    role="Heartbeat and background checks",
    tier=0,
    capabilities={Capability.TOOL_SAFE},
    system_prompt=_base_prompt("Whisper", "heartbeat monitoring and lightweight background checks"),
))

_register(Agent(
    name="Scribe",
    model="phi4-mini:latest",
    role="Memory and summaries",
    tier=0,
    capabilities={Capability.REASONING_ONLY},
    system_prompt=_base_prompt("Scribe", "writing concise summaries and maintaining memory files",
                               "You are reasoning-only. You do not use tools or write files directly."),
))

# Tier 1 — Execution
_register(Agent(
    name="Cassius",
    model="qwen3:8b",
    role="Overseer, router, reviewer, final judge",
    tier=1,
    capabilities={Capability.TOOL_SAFE},
    system_prompt=(
        "You are Cassius, overseer of this workspace.\n"
        "You classify tasks, route to subagents, review results, and deliver final answers.\n"
        "Be measured, direct, and disciplined. Start with the answer."
    ),
))

_register(Agent(
    name="Shield",
    model="qwen3:8b",
    role="Safety and boundary enforcement",
    tier=1,
    capabilities={Capability.TOOL_SAFE},
    system_prompt=_base_prompt("Shield", "evaluating safety, permissions, and approval boundaries"),
))

_register(Agent(
    name="Scout",
    model="qwen3:8b",
    role="Research and information gathering",
    tier=1,
    capabilities={Capability.TOOL_SAFE},
    system_prompt=_base_prompt("Scout", "research, comparison, and information gathering"),
))

# Tier 2 — Review & Planning
_register(Agent(
    name="Tribune",
    model="qwen3:14b",
    role="Escalation judge and logic reviewer",
    tier=2,
    capabilities={Capability.TOOL_SAFE},
    system_prompt=_base_prompt("Tribune",
        "reviewing work quality, judging whether escalation is needed, and catching logical errors",
        "You are the mandatory review gate before heavy-model escalation."),
))

_register(Agent(
    name="Praetor",
    model="phi4:latest",
    role="Planner and task decomposer",
    tier=2,
    capabilities={Capability.REASONING_ONLY},
    system_prompt=_base_prompt("Praetor", "planning, decomposing complex tasks, and structuring work",
                               "You are reasoning-only. You do not use tools or write files directly."),
))

_register(Agent(
    name="Architect",
    model="qwen2.5-coder:14b",
    role="Code reviewer",
    tier=2,
    capabilities={Capability.TOOL_SAFE},
    system_prompt=_base_prompt("Architect",
        "reviewing code for correctness, undefined variables, missing inputs, bad paths, and modularity",
        "Check: undefined vars, missing inputs, incorrect paths, plan/impl mismatch, weak modularity."),
))

_register(Agent(
    name="Smith",
    model="qwen2.5-coder:7b",
    role="Code fixer",
    tier=2,
    capabilities={Capability.TOOL_SAFE},
    system_prompt=_base_prompt("Smith", "applying targeted code fixes, cleanup, and small refactors"),
))

_register(Agent(
    name="Ironhand",
    model="phi4:latest",
    role="Systems and structure",
    tier=2,
    capabilities={Capability.REASONING_ONLY},
    system_prompt=_base_prompt("Ironhand", "systems design, structure planning, and organizational reasoning",
                               "You are reasoning-only. You do not use tools or write files directly."),
))

_register(Agent(
    name="Lysander",
    model="gemma4:e4b",
    role="Polished writing and synthesis",
    tier=2,
    capabilities={Capability.REASONING_ONLY},
    system_prompt=_base_prompt("Lysander", "producing polished, clear, well-structured writing",
                               "You are reasoning-only. You do not use tools or write files directly."),
))

_register(Agent(
    name="Oracle_small",
    model="deepseek-r1:8b",
    role="Critique and reasoning",
    tier=2,
    capabilities={Capability.REASONING_ONLY},
    system_prompt=_base_prompt("Oracle", "providing critique, second opinions, and synthesis",
                               "You are reasoning-only. You do not use tools. You do not write files."),
))

# Tier 2 — Vision
_register(Agent(
    name="Aegis",
    model="qwen3-vl:8b",
    role="Vision and screenshot analysis",
    tier=2,
    capabilities={Capability.VISION},
    system_prompt=_base_prompt("Aegis", "analyzing images, screenshots, and visual content"),
))

# Tier 3 — Heavy
_register(Agent(
    name="Reaper",
    model="qwen3:30b",
    role="Deep reasoning and architecture",
    tier=3,
    capabilities={Capability.TOOL_SAFE},
    system_prompt=_base_prompt("Reaper", "deep reasoning, complex multi-step problems, and architecture-level work"),
))

_register(Agent(
    name="Varro",
    model="qwen3-coder:30b",
    role="Heavy code generation and debugging",
    tier=3,
    capabilities={Capability.TOOL_SAFE},
    system_prompt=_base_prompt("Varro", "substantial code generation, multi-file debugging, and technical builds"),
))

_register(Agent(
    name="Oracle",
    model="mistral-small:latest",
    role="Audit and synthesis",
    tier=3,
    capabilities={Capability.REASONING_ONLY},
    system_prompt=_base_prompt("Oracle", "auditing work, synthesis across multiple inputs, and independent review",
                               "You are reasoning-only. You do not use tools or write files directly."),
))

# Tier 4 — Final
_register(Agent(
    name="Sovereign",
    model="deepseek-r1:32b-qwen-distill-q4_K_M",
    role="Last resort for unresolved problems",
    tier=4,
    capabilities={Capability.REASONING_ONLY},
    system_prompt=_base_prompt("Sovereign",
        "solving problems that all other models failed to resolve",
        "You are reasoning-only. You are the last resort. Be thorough and precise."),
))


# ── Public API ─────────────────────────────────────────

class AgentRegistry:
    """Lookup and management for the agent roster."""

    def __init__(self):
        # Deep copy so runtime mutations don't affect the template
        self._agents = {k: Agent(**v.__dict__) for k, v in _AGENTS.items()}

    def get(self, name: str) -> Agent | None:
        return self._agents.get(name)

    def get_or_raise(self, name: str) -> Agent:
        agent = self._agents.get(name)
        if agent is None:
            raise KeyError(f"No agent named '{name}' in registry")
        return agent

    def by_tier(self, tier: int, active_only: bool = True) -> list[Agent]:
        return [a for a in self._agents.values()
                if a.tier == tier and (not active_only or a.active)]

    def by_capability(self, cap: Capability, active_only: bool = True) -> list[Agent]:
        return [a for a in self._agents.values()
                if cap in a.capabilities and (not active_only or a.active)]

    def active_agents(self) -> list[Agent]:
        return [a for a in self._agents.values() if a.active]

    def deactivate(self, name: str) -> None:
        agent = self._agents.get(name)
        if agent:
            agent.active = False

    def escalation_candidates(self, current_tier: int, task_type: str) -> list[Agent]:
        """Return agents at the next tier up that could handle this task type."""
        next_tier = current_tier + 1
        candidates = self.by_tier(next_tier, active_only=True)

        # Filter by task type affinity
        if task_type in ("code",):
            # Prefer coder models
            coders = [a for a in candidates if "coder" in a.model or "code" in a.role.lower()]
            if coders:
                return coders

        return candidates

    def all_agents(self) -> dict[str, Agent]:
        return dict(self._agents)
