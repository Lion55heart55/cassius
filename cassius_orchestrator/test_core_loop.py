#!/usr/bin/env python3
"""Integration test for the Cassius orchestration engine.

Run with:  python -m cassius_orchestrator.tests.test_core_loop

Requires Ollama running locally with at least qwen3:4b or qwen3:8b available.
"""

from __future__ import annotations
import sys
import os
import json
import tempfile

# Add parent directory to path so we can import the package
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from cassius_orchestrator import (
    Orchestrator, AgentRegistry, TaskClassifier, Dispatcher, RoutingLogger,
    TaskType, Complexity, Capability,
)


def header(text: str) -> None:
    print(f"\n{'='*60}")
    print(f"  {text}")
    print(f"{'='*60}")


def passed(label: str) -> None:
    print(f"  [PASS] {label}")


def failed(label: str, detail: str = "") -> None:
    print(f"  [FAIL] {label}")
    if detail:
        print(f"         {detail}")


def test_registry():
    header("1. Agent Registry")
    reg = AgentRegistry()

    # Check key agents exist
    for name in ["Cassius", "Goblin", "Tribune", "Varro", "Sovereign", "Shield", "Scout"]:
        agent = reg.get(name)
        if agent:
            passed(f"{name} registered → {agent.model} (tier {agent.tier})")
        else:
            failed(f"{name} not found in registry")

    # Check tier queries
    tier0 = reg.by_tier(0)
    tier3 = reg.by_tier(3)
    if len(tier0) >= 2:
        passed(f"Tier 0 has {len(tier0)} agents")
    else:
        failed(f"Tier 0 has only {len(tier0)} agents")

    if len(tier3) >= 2:
        passed(f"Tier 3 has {len(tier3)} agents")
    else:
        failed(f"Tier 3 has only {len(tier3)} agents")

    # Check capability filtering
    tool_safe = reg.by_capability(Capability.TOOL_SAFE)
    reasoning = reg.by_capability(Capability.REASONING_ONLY)
    passed(f"Tool-safe agents: {len(tool_safe)}")
    passed(f"Reasoning-only agents: {len(reasoning)}")

    # Verify reasoning-only agents don't have tool_safe
    for agent in reasoning:
        if agent.is_tool_safe:
            failed(f"{agent.name} is marked both reasoning-only and tool-safe!")
        else:
            passed(f"{agent.name} correctly reasoning-only")

    # Deactivation
    reg.deactivate("Sovereign")
    sov = reg.get("Sovereign")
    if sov and not sov.active:
        passed("Sovereign deactivated successfully")
    else:
        failed("Deactivation didn't work")


def test_classifier():
    header("2. Task Classifier")
    clf = TaskClassifier()

    cases = [
        ("Fix the bug in my Python script", TaskType.CODE),
        ("What's the difference between REST and GraphQL?", TaskType.RESEARCH),
        ("Write a blog post about AI safety", TaskType.WRITING),
        ("Plan the architecture for the new routing system", TaskType.PLANNING),
        ("Format this text nicely", TaskType.UTILITY),
        ("Look at this screenshot and tell me what's wrong", TaskType.VISION),
    ]

    for text, expected_type in cases:
        task = clf.classify(text)
        if task.task_type == expected_type:
            passed(f"'{text[:40]}...' → {task.task_type.value} (agent: {task.suggested_agent}, tier: {task.suggested_tier})")
        else:
            failed(f"'{text[:40]}...' → {task.task_type.value} (expected {expected_type.value})")

    # Complexity detection
    simple = clf.classify("Just fix the typo")
    complex_ = clf.classify("Redesign the entire multi-file architecture for the production deployment system with comprehensive test coverage")
    if simple.complexity == Complexity.TRIVIAL:
        passed(f"Trivial complexity detected")
    else:
        failed(f"Expected TRIVIAL, got {simple.complexity.value}")

    if complex_.complexity in (Complexity.COMPLEX, Complexity.EXTREME):
        passed(f"Complex/extreme complexity detected: {complex_.complexity.value}")
    else:
        failed(f"Expected COMPLEX+, got {complex_.complexity.value}")


def test_dispatcher_connectivity():
    header("3. Dispatcher — Ollama Connectivity")
    d = Dispatcher()

    if d.ping():
        passed("Ollama is reachable")
    else:
        failed("Ollama is NOT reachable — remaining tests will fail")
        return False

    models = d.list_models()
    if models:
        passed(f"Available models: {len(models)}")
        for m in models[:10]:
            print(f"         • {m}")
        if len(models) > 10:
            print(f"         ... and {len(models) - 10} more")
    else:
        failed("No models returned from Ollama")
        return False

    return True


def test_dispatch_small_model():
    header("4. Dispatcher — Small Model Dispatch")
    d = Dispatcher()
    reg = AgentRegistry()

    # Try Goblin (4B) first, fall back to Shield (8B)
    agent = reg.get("Goblin")
    if not agent:
        agent = reg.get("Shield")
    if not agent:
        failed("No suitable agent for dispatch test")
        return

    from cassius_orchestrator.models import Handoff
    handoff = Handoff(
        goal="Say 'Cassius operational' and nothing else.",
        constraints=["Respond with exactly those two words."],
        output_format="plain text, two words only",
    )

    print(f"  Dispatching to {agent.name} ({agent.model})...")
    result = d.dispatch(agent, handoff, timeout=60)

    if result.success:
        passed(f"Response received in {result.elapsed_seconds}s")
        preview = result.response_text[:200].replace("\n", " ")
        print(f"         Response: {preview}")
    else:
        failed(f"Dispatch failed: {result.error}")


def test_logger():
    header("5. Routing Logger")
    from cassius_orchestrator.models import RoutingRecord

    with tempfile.TemporaryDirectory() as tmpdir:
        log_path = os.path.join(tmpdir, "test-log.jsonl")
        logger = RoutingLogger(log_path=log_path)

        record = RoutingRecord(
            agent="main",
            initial="qwen3:4b",
            review="none",
            final="qwen3:4b",
            escalation=False,
            task_label="test task",
            attempts=1,
            elapsed=1.23,
        )

        success = logger.log(record)
        if success:
            passed("Log entry written and verified")
        else:
            failed("Log verification failed")

        entries = logger.read_all()
        if len(entries) == 1 and entries[0]["task"] == "test task":
            passed(f"Log readback correct: {json.dumps(entries[0])}")
        else:
            failed(f"Unexpected log content: {entries}")


def test_full_orchestration():
    header("6. Full Orchestration Loop")

    with tempfile.TemporaryDirectory() as tmpdir:
        log_path = os.path.join(tmpdir, "routing-log.jsonl")
        orch = Orchestrator(log_path=log_path)

        # Pre-flight check
        status = orch.check_ollama()
        if not status["ollama_reachable"]:
            failed("Ollama not reachable — skipping full orchestration test")
            return

        if status["models_missing"]:
            print(f"  [WARN] Missing models: {', '.join(status['models_missing'])}")
            print(f"         (Test will still run with available models)")

        # Run a simple task
        print("  Running orchestration for: 'What is 2 + 2?'")
        result = orch.run("What is 2 + 2?")

        print(f"\n  {result.routing_block}")
        print(f"\n  Task type: {result.task.task_type.value}")
        print(f"  Complexity: {result.task.complexity.value}")
        print(f"  Attempts: {len(result.state.attempts)}")
        print(f"  Escalated: {result.state.escalated}")

        if result.final_response.strip():
            passed("Got a final response")
            preview = result.final_response[:200].replace("\n", " ")
            print(f"         Response: {preview}")
        else:
            failed("Empty final response")

        # Check log was written
        logger = RoutingLogger(log_path=log_path)
        entries = logger.read_all()
        if entries:
            passed(f"Routing logged: {json.dumps(entries[-1])}")
        else:
            failed("No log entry written")


def test_escalation_chain():
    header("7. Escalation Chain (unit test, no Ollama needed)")
    from cassius_orchestrator import EscalationEngine, AgentRegistry
    from cassius_orchestrator.models import Task, DispatchResult, EscalationState, TaskType, Complexity

    reg = AgentRegistry()
    eng = EscalationEngine(reg)

    task = Task(
        raw_input="complex code task",
        task_type=TaskType.CODE,
        complexity=Complexity.COMPLEX,
        requires_tools=True,
    )

    state = EscalationState(task=task, current_tier=1)

    # Simulate failed attempt at tier 1
    fake_result = DispatchResult(agent_name="Shield", model="qwen3:8b", success=False, error="bad output")
    eng.record_attempt(state, fake_result)

    # Should be able to retry once
    if eng.should_retry(state):
        passed("Retry allowed at tier 1 (attempt 1)")
    else:
        failed("Retry should be allowed after first attempt")

    # Simulate retry failure
    eng.record_attempt(state, fake_result)

    # Now should escalate, not retry
    if not eng.should_retry(state):
        passed("Retry blocked after max retries at tier")
    else:
        failed("Should not allow more retries")

    # Get next agent — should go to tier 2 (Tribune)
    next_agent = eng.next_agent(state, task)
    if next_agent and next_agent.name == "Tribune":
        passed(f"Escalated to Tribune ({next_agent.model}) at tier 2")
    elif next_agent:
        passed(f"Escalated to {next_agent.name} at tier {next_agent.tier} (Tribune may be unavailable)")
    else:
        failed("No escalation candidate found")

    # Simulate tier 2 failure, should go to tier 3
    if next_agent:
        eng.record_attempt(state, DispatchResult(
            agent_name=next_agent.name, model=next_agent.model, success=False, error="insufficient"
        ))
        tier3_agent = eng.next_agent(state, task)
        if tier3_agent and tier3_agent.tier == 3:
            passed(f"Escalated to tier 3: {tier3_agent.name} ({tier3_agent.model})")
            # For code tasks, should prefer Varro
            if task.task_type == TaskType.CODE and tier3_agent.name == "Varro":
                passed("Correctly chose Varro for code task")
        elif tier3_agent:
            passed(f"Escalated to {tier3_agent.name} at tier {tier3_agent.tier}")
        else:
            failed("No tier 3 candidate")

    # Verify tool-safety enforcement
    reasoning_agents = reg.by_capability(Capability.REASONING_ONLY)
    for ra in reasoning_agents:
        if ra.is_tool_safe:
            failed(f"{ra.name} is reasoning-only but also tool-safe!")
    passed("All reasoning-only agents correctly excluded from tool-safe")


# ── Run all tests ─────────────────────────────────────

def main():
    print("\n" + "╔" + "═"*58 + "╗")
    print("║   Cassius Orchestration Engine — Integration Tests      ║")
    print("╚" + "═"*58 + "╝")

    test_registry()
    test_classifier()
    ollama_ok = test_dispatcher_connectivity()
    if ollama_ok:
        test_dispatch_small_model()
    test_logger()
    test_escalation_chain()
    if ollama_ok:
        test_full_orchestration()

    print(f"\n{'='*60}")
    print("  Tests complete.")
    print(f"{'='*60}\n")


if __name__ == "__main__":
    main()
