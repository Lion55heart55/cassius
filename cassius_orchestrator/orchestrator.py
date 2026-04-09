"""Orchestrator — the main loop. This is Cassius's brain.

Classifies → selects agent → dispatches → reviews → retries/escalates → logs.
"""

from __future__ import annotations
from .models import (
    Task, Handoff, EscalationState, RoutingRecord, OrchestratorResult,
)
from .registry import AgentRegistry
from .classifier import TaskClassifier
from .dispatcher import Dispatcher
from .escalation import EscalationEngine
from .reviewer import Reviewer
from .logger import RoutingLogger
from . import config


class Orchestrator:
    """Cassius orchestration engine — full dispatch-review-escalate loop."""

    def __init__(
        self,
        base_url: str | None = None,
        log_path: str | None = None,
    ):
        self.registry = AgentRegistry()
        self.classifier = TaskClassifier()
        self.dispatcher = Dispatcher(base_url=base_url)
        self.escalation = EscalationEngine(self.registry)
        self.reviewer = Reviewer()
        self.logger = RoutingLogger(log_path=log_path)

    # ── Main entry point ──────────────────────────────

    def run(self, user_input: str) -> OrchestratorResult:
        """Process a user request through the full orchestration pipeline."""

        # 1. Classify
        task = self.classifier.classify(user_input)

        # 2. Select initial agent
        agent = self.registry.get(task.suggested_agent)
        if agent is None or not agent.active:
            # Fallback to Shield (default 8B)
            agent = self.registry.get_or_raise("Shield")

        # 3. Build handoff
        handoff = self._build_handoff(task)

        # 4. Initialize escalation state
        state = EscalationState(task=task, current_tier=agent.tier)

        # 5. Dispatch loop
        while not state.resolved:
            result = self.dispatcher.dispatch(agent, handoff)
            self.escalation.record_attempt(state, result)

            # 6. Review
            reviewer_agent = self._get_reviewer(state)
            verdict = self.reviewer.review(task, result, reviewer_agent)

            if verdict.accepted:
                state.resolved = True
            elif self.escalation.should_retry(state):
                # Retry at same tier with refined handoff
                handoff = self._refine_handoff(handoff, verdict.reason)
            else:
                # Escalate
                next_agent = self.escalation.next_agent(state, task)
                if next_agent is None:
                    # Exhausted all options — accept best effort
                    state.resolved = True
                else:
                    agent = next_agent
                    handoff = self._build_handoff(task)  # fresh handoff for new agent

            # Safety: hard cap
            if len(state.attempts) >= config.MAX_TOTAL_ATTEMPTS:
                state.resolved = True

        # 7. Build routing block
        routing_block = self._build_routing_block(state)

        # 8. Build record and log
        record = RoutingRecord(
            agent="main",
            initial=state.initial_model,
            review=state.review_model,
            final=state.final_model,
            escalation=state.escalated,
            task_label=self._task_label(task),
            attempts=len(state.attempts),
            elapsed=sum(a.elapsed_seconds for a in state.attempts),
        )

        logged = self.logger.log(record)

        return OrchestratorResult(
            routing_block=routing_block,
            final_response=state.attempts[-1].response_text if state.attempts else "",
            task=task,
            state=state,
            record=record,
        )

    # ── Helpers ───────────────────────────────────────

    def _build_handoff(self, task: Task) -> Handoff:
        return Handoff(
            goal=task.raw_input,
            constraints=[
                "Be concise and direct.",
                "Do not introduce yourself.",
                "Start with the answer.",
            ],
            output_format="plain text",
            escalation_threshold="retry once then escalate",
        )

    def _refine_handoff(self, handoff: Handoff, failure_reason: str) -> Handoff:
        """Tighten the handoff after a failed attempt."""
        refined = Handoff(
            goal=handoff.goal,
            relevant_files=handoff.relevant_files,
            constraints=handoff.constraints + [
                f"Previous attempt failed: {failure_reason}",
                "Provide a more specific, substantive answer.",
                "Do not give generic filler.",
            ],
            prior_work=handoff.prior_work,
            remaining=handoff.remaining,
            output_format=handoff.output_format,
            escalation_threshold=handoff.escalation_threshold,
            fallback_agent=handoff.fallback_agent,
        )
        return refined

    def _get_reviewer(self, state: EscalationState) -> None:
        """For now, review is rule-based (self). LLM review can be added later."""
        return None

    def _build_routing_block(self, state: EscalationState) -> str:
        return (
            f"[Routing]\n"
            f"Initial: {state.initial_model}\n"
            f"Review: {state.review_model}\n"
            f"Final: {state.final_model}\n"
            f"Escalation: {'yes' if state.escalated else 'no'}"
        )

    def _task_label(self, task: Task) -> str:
        """Short label for the log."""
        words = task.raw_input.split()[:6]
        label = " ".join(words)
        if len(label) > 50:
            label = label[:47] + "..."
        return label

    # ── Diagnostics ───────────────────────────────────

    def check_ollama(self) -> dict:
        """Check Ollama connectivity and available models."""
        reachable = self.dispatcher.ping()
        models = self.dispatcher.list_models() if reachable else []
        registered = {a.model for a in self.registry.active_agents()}
        available = set(models)
        missing = registered - available

        return {
            "ollama_reachable": reachable,
            "models_available": sorted(models),
            "models_registered": sorted(registered),
            "models_missing": sorted(missing),
        }
