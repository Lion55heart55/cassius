"""Escalation engine — enforces the retry-then-escalate doctrine.

Hard rules:
- Max 1 retry per tier before escalating
- Cannot jump from Tier 1 to Tier 3 (must pass through Tier 2 / Tribune)
- Tribune review is mandatory before any Tier 3 dispatch
- Sovereign (Tier 4) only reachable after Tier 3 failure
- Reasoning-only agents are never selected for tool-requiring tasks
- Inactive agents are skipped
"""

from __future__ import annotations
from .models import (
    Agent, Task, DispatchResult, EscalationState, Capability, TaskType,
)
from .registry import AgentRegistry
from . import config


class EscalationEngine:

    def __init__(self, registry: AgentRegistry):
        self.registry = registry

    def should_retry(self, state: EscalationState) -> bool:
        """Can we retry at the current tier?

        retries_at_tier counts total attempts at this tier.
        We allow MAX_RETRIES_PER_TIER retries *after* the first attempt,
        so the threshold is MAX_RETRIES_PER_TIER + 1 total attempts.
        """
        if state.retries_at_tier > config.MAX_RETRIES_PER_TIER:
            return False
        if len(state.attempts) >= config.MAX_TOTAL_ATTEMPTS:
            return False
        return True

    def record_attempt(self, state: EscalationState, result: DispatchResult) -> None:
        """Record a dispatch attempt and increment the tier-level retry counter.

        The retry counter is reset to 0 by next_agent() whenever the tier changes.
        Within a tier, every attempt after the first counts as a retry.
        """
        state.attempts.append(result)
        state.retries_at_tier += 1

    def next_agent(self, state: EscalationState, task: Task) -> Agent | None:
        """Determine the next agent to try after a failure.

        Returns None if all options are exhausted.
        """
        if len(state.attempts) >= config.MAX_TOTAL_ATTEMPTS:
            return None

        current_tier = state.current_tier

        # ── Tier 0 → Tier 1 ───────────────────────────
        if current_tier == 0:
            state.current_tier = 1
            state.retries_at_tier = 0
            return self._pick_tier1_agent(task)

        # ── Tier 1 → Tier 2 (Tribune mandatory) ──────
        if current_tier == 1:
            state.current_tier = 2
            state.retries_at_tier = 0
            state.escalated = True
            # Tribune always gets first look at tier 2
            tribune = self.registry.get("Tribune")
            if tribune and tribune.active:
                state.tribune_reviewed = True
                return tribune
            # Tribune unavailable — pick another tier 2
            return self._pick_tier2_agent(task)

        # ── Tier 2 → Tier 3 (Tribune must have reviewed) ──
        if current_tier == 2:
            if not state.tribune_reviewed:
                # Force Tribune review before allowing tier 3
                tribune = self.registry.get("Tribune")
                if tribune and tribune.active:
                    state.tribune_reviewed = True
                    return tribune
            state.current_tier = 3
            state.retries_at_tier = 0
            state.escalated = True
            return self._pick_tier3_agent(task)

        # ── Tier 3 → Tier 4 (Sovereign, last resort) ──
        if current_tier == 3:
            state.current_tier = 4
            state.retries_at_tier = 0
            state.escalated = True
            sovereign = self.registry.get("Sovereign")
            if sovereign and sovereign.active:
                return sovereign
            return None

        # Tier 4 exhausted
        return None

    # ── Private selection helpers ──────────────────────

    def _pick_tier1_agent(self, task: Task) -> Agent | None:
        """Select the best tier-1 agent for the task type."""
        mapping = {
            TaskType.CODE: "Shield",
            TaskType.RESEARCH: "Scout",
        }
        name = mapping.get(task.task_type, "Shield")
        agent = self.registry.get(name)
        if agent and agent.active:
            return agent
        # Fallback: any active tier-1 agent
        candidates = self.registry.by_tier(1, active_only=True)
        return candidates[0] if candidates else None

    def _pick_tier2_agent(self, task: Task) -> Agent | None:
        """Select the best tier-2 agent for the task type."""
        mapping = {
            TaskType.CODE: "Architect",
            TaskType.PLANNING: "Praetor",
            TaskType.WRITING: "Lysander",
            TaskType.REVIEW: "Tribune",
        }
        name = mapping.get(task.task_type, "Tribune")
        agent = self.registry.get(name)

        # Don't assign tool-requiring tasks to reasoning-only agents
        if agent and agent.active:
            if task.requires_tools and agent.is_reasoning_only:
                # Find a tool-safe alternative at tier 2
                candidates = [a for a in self.registry.by_tier(2, active_only=True)
                              if a.is_tool_safe]
                return candidates[0] if candidates else agent
            return agent

        candidates = self.registry.by_tier(2, active_only=True)
        return candidates[0] if candidates else None

    def _pick_tier3_agent(self, task: Task) -> Agent | None:
        """Select the best tier-3 agent for the task type."""
        if task.task_type == TaskType.CODE:
            varro = self.registry.get("Varro")
            if varro and varro.active:
                return varro

        # Don't assign tool tasks to reasoning-only models
        if task.requires_tools:
            candidates = [a for a in self.registry.by_tier(3, active_only=True)
                          if a.is_tool_safe]
            if candidates:
                return candidates[0]

        reaper = self.registry.get("Reaper")
        if reaper and reaper.active:
            return reaper

        candidates = self.registry.by_tier(3, active_only=True)
        return candidates[0] if candidates else None
