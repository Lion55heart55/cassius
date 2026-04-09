"""Shared data models for the Cassius orchestration engine."""

from __future__ import annotations
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum


class TaskType(str, Enum):
    CODE = "code"
    RESEARCH = "research"
    PLANNING = "planning"
    WRITING = "writing"
    UTILITY = "utility"
    REVIEW = "review"
    VISION = "vision"


class Complexity(str, Enum):
    TRIVIAL = "trivial"
    NORMAL = "normal"
    COMPLEX = "complex"
    EXTREME = "extreme"


class Capability(str, Enum):
    TOOL_SAFE = "tool_safe"
    REASONING_ONLY = "reasoning_only"
    VISION = "vision"


# ── Agent ──────────────────────────────────────────────

@dataclass
class Agent:
    name: str
    model: str
    role: str
    tier: int
    capabilities: set[Capability]
    system_prompt: str = ""
    active: bool = True

    @property
    def is_tool_safe(self) -> bool:
        return Capability.TOOL_SAFE in self.capabilities

    @property
    def is_reasoning_only(self) -> bool:
        return Capability.REASONING_ONLY in self.capabilities

    @property
    def is_vision(self) -> bool:
        return Capability.VISION in self.capabilities


# ── Task ───────────────────────────────────────────────

@dataclass
class Task:
    raw_input: str
    task_type: TaskType = TaskType.UTILITY
    complexity: Complexity = Complexity.NORMAL
    requires_tools: bool = False
    requires_vision: bool = False
    suggested_agent: str = "Shield"
    suggested_tier: int = 1


# ── Handoff ────────────────────────────────────────────

@dataclass
class Handoff:
    goal: str
    relevant_files: list[str] = field(default_factory=list)
    constraints: list[str] = field(default_factory=list)
    prior_work: str = ""
    remaining: str = ""
    output_format: str = "plain text"
    escalation_threshold: str = "retry once then escalate"
    fallback_agent: str = ""

    def to_prompt(self) -> str:
        parts = [f"## Goal\n{self.goal}"]
        if self.relevant_files:
            parts.append(f"## Relevant Files\n" + "\n".join(f"- {f}" for f in self.relevant_files))
        if self.constraints:
            parts.append(f"## Constraints\n" + "\n".join(f"- {c}" for c in self.constraints))
        if self.prior_work:
            parts.append(f"## Prior Work\n{self.prior_work}")
        if self.remaining:
            parts.append(f"## Remaining\n{self.remaining}")
        parts.append(f"## Output Format\n{self.output_format}")
        return "\n\n".join(parts)


# ── Dispatch Result ────────────────────────────────────

@dataclass
class DispatchResult:
    agent_name: str
    model: str
    response_text: str = ""
    elapsed_seconds: float = 0.0
    success: bool = False
    error: str | None = None


# ── Review Verdict ─────────────────────────────────────

@dataclass
class ReviewVerdict:
    accepted: bool
    reason: str = ""
    quality_score: int = 3      # 1-5
    needs_retry: bool = False
    needs_escalation: bool = False
    review_agent: str = "self"


# ── Escalation State ──────────────────────────────────

@dataclass
class EscalationState:
    task: Task
    attempts: list[DispatchResult] = field(default_factory=list)
    current_tier: int = 0
    retries_at_tier: int = 0
    tribune_reviewed: bool = False
    escalated: bool = False
    resolved: bool = False

    @property
    def initial_model(self) -> str:
        return self.attempts[0].model if self.attempts else "none"

    @property
    def final_model(self) -> str:
        return self.attempts[-1].model if self.attempts else "none"

    @property
    def review_model(self) -> str:
        if self.tribune_reviewed:
            return "qwen3:14b"
        return "none"


# ── Routing Record ─────────────────────────────────────

@dataclass
class RoutingRecord:
    agent: str
    initial: str
    review: str
    final: str
    escalation: bool
    task_label: str
    attempts: int = 1
    elapsed: float = 0.0
    time: str = ""

    def __post_init__(self):
        if not self.time:
            self.time = datetime.now(timezone.utc).isoformat()


# ── Orchestrator Result ────────────────────────────────

@dataclass
class OrchestratorResult:
    routing_block: str
    final_response: str
    task: Task
    state: EscalationState
    record: RoutingRecord | None = None
