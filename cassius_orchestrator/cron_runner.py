"""
cron_runner.py — Overnight autonomous task runner for Cassius agents.

Reads tasks from a queue file (task-queue.json), dispatches them through
the orchestrator, and logs results. Designed to run unattended via:
  - Windows Task Scheduler
  - A simple `while True` loop with sleep
  - Or called directly: python cron_runner.py

Task queue format (task-queue.json):
[
    {
        "id": "task-001",
        "prompt": "Review and refactor the dashboard CSS",
        "priority": "normal",
        "status": "pending",
        "scheduled_after": "2025-01-15T02:00:00",
        "max_tier": "Consul"
    },
    ...
]

Zero external dependencies. All processing is local via Ollama.
"""

import json
import os
import sys
import time
import logging
from datetime import datetime, timezone

# Add parent dir to path for imports
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from dispatcher import dispatch, ping_ollama
from reviewer import review
from governance_loader import load_governance

logger = logging.getLogger("cassius.cron")

# Paths
DEFAULT_WORKSPACE = os.path.expanduser(r"~\.openclaw\workspace")
QUEUE_FILE = "task-queue.json"
CRON_LOG_FILE = "cron-log.json"

# Tier escalation order with actual agent IDs and models from openclaw.json
# Models use bare Ollama tags (no "ollama/" prefix)
TIER_MODELS = {
    "Goblin":    ("goblin",    "qwen3:4b"),
    "Soldier":   ("scout",     "qwen3:8b"),
    "Centurion": ("tribune",   "qwen3:14b"),
    "Consul":    ("praetor",   "phi4:latest"),
    "Sovereign": ("sovereign", "deepseek-r1:32b-qwen-distill-q4_K_M"),
}

TIER_ORDER = ["Goblin", "Soldier", "Centurion", "Consul", "Sovereign"]

# Limits
MAX_TASKS_PER_RUN = 10
PAUSE_BETWEEN_TASKS = 5  # Seconds between tasks (let GPU cool)


def load_queue(workspace: str) -> list[dict]:
    """Load the task queue from disk."""
    path = os.path.join(workspace, QUEUE_FILE)
    if not os.path.isfile(path):
        logger.info(f"No task queue found at {path}")
        return []
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def save_queue(workspace: str, queue: list[dict]):
    """Save the task queue back to disk."""
    path = os.path.join(workspace, QUEUE_FILE)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(queue, f, indent=2, default=str)


def append_cron_log(workspace: str, entry: dict):
    """Append a log entry to the cron log."""
    path = os.path.join(workspace, CRON_LOG_FILE)
    log = []
    if os.path.isfile(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                log = json.load(f)
        except (json.JSONDecodeError, Exception):
            log = []
    log.append(entry)
    # Keep last 500 entries
    if len(log) > 500:
        log = log[-500:]
    with open(path, "w", encoding="utf-8") as f:
        json.dump(log, f, indent=2, default=str)


def get_ready_tasks(queue: list[dict]) -> list[dict]:
    """Filter queue for tasks that are ready to run."""
    now = datetime.now(timezone.utc)
    ready = []
    for task in queue:
        if task.get("status") != "pending":
            continue
        scheduled = task.get("scheduled_after")
        if scheduled:
            try:
                sched_dt = datetime.fromisoformat(scheduled.replace("Z", "+00:00"))
                if sched_dt > now:
                    continue
            except ValueError:
                pass
        ready.append(task)
    return ready


def pick_start_tier(task: dict) -> int:
    """Determine which tier to start at based on task priority."""
    priority = task.get("priority", "normal").lower()
    if priority == "low":
        return 0  # Goblin
    elif priority == "high":
        return 2  # Centurion
    elif priority == "critical":
        return 3  # Consul
    return 1  # Soldier for normal


def get_max_tier_index(task: dict) -> int:
    """Get the highest tier this task is allowed to escalate to."""
    max_tier = task.get("max_tier", "Sovereign")
    if max_tier in TIER_ORDER:
        return TIER_ORDER.index(max_tier)
    return len(TIER_ORDER) - 1


def run_task(task: dict, workspace: str) -> dict:
    """Run a single task through the agent pipeline with escalation."""
    task_id = task.get("id", "unknown")
    prompt = task.get("prompt", "")
    start_tier = pick_start_tier(task)
    max_tier = get_max_tier_index(task)

    logger.info(f"[Cron] Running task {task_id}: {prompt[:80]}...")

    attempts = []
    current_tier = start_tier

    while current_tier <= max_tier:
        tier_name = TIER_ORDER[current_tier]
        agent_name, model = TIER_MODELS[tier_name]

        logger.info(f"[Cron] Task {task_id} -> {agent_name} ({tier_name})")

        result = dispatch(
            agent_name=agent_name,
            agent_model=model,
            prompt=prompt,
            timeout=None,
        )

        attempt = {
            "tier": tier_name,
            "agent": agent_name,
            "model": model,
            "success": result["success"],
            "elapsed_s": result["elapsed_s"],
            "error": result.get("error"),
        }

        if result["success"]:
            review_result = review(
                agent_output=result["response"],
                original_task=prompt,
                agent_name=agent_name,
                use_tribune=(agent_name != "tribune"),
            )
            attempt["review"] = review_result.to_dict()

            if review_result.passed:
                attempt["status"] = "completed"
                attempts.append(attempt)

                output_file = os.path.join(
                    workspace, "outputs", f"{task_id}-output.md"
                )
                os.makedirs(os.path.dirname(output_file), exist_ok=True)
                with open(output_file, "w", encoding="utf-8") as f:
                    f.write(f"# Task: {task_id}\n\n")
                    f.write(f"**Agent:** {agent_name} ({tier_name})\n")
                    f.write(f"**Review Score:** {review_result.score}\n\n")
                    f.write("---\n\n")
                    f.write(result["response"])

                return {
                    "task_id": task_id,
                    "status": "completed",
                    "final_agent": agent_name,
                    "final_tier": tier_name,
                    "attempts": attempts,
                    "output_file": output_file,
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                }

            logger.info(
                f"[Cron] Task {task_id} review failed at {tier_name}: "
                f"{review_result.feedback}"
            )
            attempt["status"] = "review_failed"
        else:
            attempt["status"] = "dispatch_failed"
            logger.warning(f"[Cron] Task {task_id} dispatch failed at {tier_name}")

        attempts.append(attempt)
        current_tier += 1
        if current_tier <= max_tier:
            logger.info(f"[Cron] Escalating task {task_id} to {TIER_ORDER[current_tier]}")

    return {
        "task_id": task_id,
        "status": "failed",
        "final_tier": TIER_ORDER[min(current_tier - 1, len(TIER_ORDER) - 1)],
        "attempts": attempts,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


def run(workspace: str = None):
    """Main cron runner entry point."""
    workspace = workspace or DEFAULT_WORKSPACE

    if not ping_ollama():
        logger.error("[Cron] Ollama is not running. Aborting cron run.")
        print("ERROR: Ollama is not running at localhost:11434. Start it first.")
        return

    load_governance(workspace)
    logger.info("[Cron] Governance docs loaded")

    queue = load_queue(workspace)
    if not queue:
        logger.info("[Cron] No tasks in queue. Nothing to do.")
        print("No tasks in queue.")
        return

    ready = get_ready_tasks(queue)
    if not ready:
        logger.info("[Cron] No tasks ready to run.")
        print("No tasks ready to run right now.")
        return

    batch = ready[:MAX_TASKS_PER_RUN]
    logger.info(f"[Cron] Running {len(batch)} of {len(ready)} ready tasks")
    print(f"Running {len(batch)} tasks...")

    results = []
    for i, task in enumerate(batch):
        if i > 0:
            time.sleep(PAUSE_BETWEEN_TASKS)

        log_entry = run_task(task, workspace)
        results.append(log_entry)

        for q in queue:
            if q.get("id") == task.get("id"):
                q["status"] = log_entry["status"]
                q["completed_at"] = log_entry["timestamp"]
                break

        append_cron_log(workspace, log_entry)
        status = log_entry["status"]
        print(f"  [{status.upper()}] {task.get('id')}: {task.get('prompt', '')[:60]}")

    save_queue(workspace, queue)

    completed = sum(1 for r in results if r["status"] == "completed")
    failed = sum(1 for r in results if r["status"] == "failed")
    print(f"\nDone: {completed} completed, {failed} failed out of {len(batch)} tasks.")


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
    )
    workspace = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_WORKSPACE
    run(workspace)
