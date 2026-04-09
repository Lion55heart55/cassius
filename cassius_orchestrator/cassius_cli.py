#!/usr/bin/env python3
"""
cassius — CLI entry point for the Cassius agent system.
 
Usage:
    cassius "fix the bug in server.py"
    cassius --file server.py "find the bug"
    cassius --file src/*.py "review all these files"
    cassius --chain "smith>tribune" "write a sorting algorithm"
    cassius --agent tribune "review this output"
    cassius --recall "vendor pitch"
    cassius --status
 
Zero external dependencies. Talks to local Ollama only.
"""
 
import argparse
import glob
import json
import os
import sys
import logging
from datetime import datetime, timezone
 
# Resolve imports — script might be called from anywhere
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, SCRIPT_DIR)
 
from dispatcher import dispatch, ping_ollama, list_local_models
from reviewer import review
from governance_loader import load_governance, get_loader
from memory_manager import recall, save_session, load_recent_context
from chain_dispatcher import chain_dispatch, auto_chain, ChainStep
 
# Default paths
DEFAULT_WORKSPACE = os.path.expanduser(r"~\.openclaw\workspace")
OPENCLAW_ROOT = os.path.expanduser(r"~\.openclaw")
REGISTRY_FILE = "openclaw.json"
 
# Tier defaults
TIER_DEFAULTS = {
    "Goblin":    ("goblin",    "qwen3:4b"),
    "Soldier":   ("scout",     "qwen3:8b"),
    "Centurion": ("tribune",   "qwen3:14b"),
    "Consul":    ("praetor",   "phi4:latest"),
    "Sovereign": ("sovereign", "deepseek-r1:32b-qwen-distill-q4_K_M"),
}
 
DEFAULT_TIER = "Centurion"
 
# File reading limits
MAX_FILE_CHARS = 6000       # Max chars per file to inject
MAX_TOTAL_FILE_CHARS = 15000 # Max total chars across all files
SUPPORTED_EXTENSIONS = {
    ".py", ".js", ".ts", ".jsx", ".tsx", ".rs", ".go", ".java", ".c", ".cpp",
    ".h", ".cs", ".rb", ".php", ".swift", ".kt", ".r", ".R", ".sql", ".sh",
    ".bat", ".ps1", ".yaml", ".yml", ".toml", ".json", ".xml", ".html",
    ".css", ".md", ".txt", ".cfg", ".ini", ".env", ".dockerfile", ".gitignore",
}
 
 
# ── File reading ───────────────────────────────────────
 
def read_files(file_patterns: list[str]) -> str:
    """
    Read files matching the given patterns and format them for injection
    into an agent prompt. Handles globs, truncation, and binary detection.
    """
    resolved_paths = []
    for pattern in file_patterns:
        # Expand globs
        matches = glob.glob(pattern, recursive=True)
        if matches:
            resolved_paths.extend(matches)
        elif os.path.isfile(pattern):
            resolved_paths.append(pattern)
        else:
            print(f"  Warning: '{pattern}' not found, skipping")
 
    if not resolved_paths:
        print("ERROR: No files found matching the given patterns.")
        sys.exit(1)
 
    # Deduplicate and filter
    seen = set()
    unique_paths = []
    for p in resolved_paths:
        abs_p = os.path.abspath(p)
        if abs_p not in seen:
            seen.add(abs_p)
            unique_paths.append(p)
 
    file_blocks = []
    total_chars = 0
 
    for filepath in unique_paths:
        if total_chars >= MAX_TOTAL_FILE_CHARS:
            remaining = len(unique_paths) - len(file_blocks)
            file_blocks.append(f"\n[... {remaining} more file(s) truncated due to size limit ...]")
            break
 
        basename = os.path.basename(filepath)
        ext = os.path.splitext(basename)[1].lower()
 
        # Check if supported
        if ext not in SUPPORTED_EXTENSIONS and ext:
            print(f"  Skipping binary/unsupported: {basename}")
            continue
 
        # Read file
        try:
            with open(filepath, "r", encoding="utf-8", errors="replace") as f:
                content = f.read()
        except Exception as e:
            file_blocks.append(f"\n--- {filepath} ---\n[Error reading file: {e}]")
            continue
 
        # Get file size info
        line_count = content.count("\n") + 1
        char_count = len(content)
 
        # Truncate if needed
        budget = min(MAX_FILE_CHARS, MAX_TOTAL_FILE_CHARS - total_chars)
        if char_count > budget:
            content = content[:budget]
            content += f"\n\n[... truncated at {budget} chars, full file is {char_count} chars / {line_count} lines ...]"
 
        file_blocks.append(
            f"\n--- {filepath} ({line_count} lines) ---\n"
            f"```{ext.lstrip('.')}\n{content}\n```"
        )
        total_chars += len(content)
        print(f"  Loaded: {filepath} ({line_count} lines, {char_count} chars)")
 
    return "\n".join(file_blocks)
 
 
def build_file_prompt(task: str, file_content: str) -> str:
    """Build a prompt that includes file content and the user's task."""
    return (
        f"## Files\n\n"
        f"The following file(s) have been provided for context:\n"
        f"{file_content}\n\n"
        f"## Task\n\n"
        f"{task}"
    )
 
 
# ── Registry helpers ──────────────────────────────────
 
def load_registry() -> dict:
    path = os.path.join(OPENCLAW_ROOT, REGISTRY_FILE)
    if os.path.isfile(path):
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    return {}
 
 
def find_agent_in_registry(registry: dict, name: str) -> tuple[str, str] | None:
    agents = registry.get("agents", {}).get("list", [])
    for agent in agents:
        if agent.get("id", "").lower() == name.lower():
            model = agent.get("model", "")
            if model.startswith("ollama/"):
                model = model[7:]
            return agent["id"], model
    return None
 
 
def list_registry_agents(registry: dict) -> list[dict]:
    return registry.get("agents", {}).get("list", [])
 
 
# ── Queue ──────────────────────────────────────────────
 
def add_to_queue(workspace: str, prompt: str, priority: str = "normal"):
    queue_path = os.path.join(workspace, "task-queue.json")
    queue = []
    if os.path.isfile(queue_path):
        with open(queue_path, "r", encoding="utf-8") as f:
            queue = json.load(f)
 
    task_id = f"task-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
    task = {
        "id": task_id,
        "prompt": prompt,
        "priority": priority,
        "status": "pending",
        "scheduled_after": None,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    queue.append(task)
 
    with open(queue_path, "w", encoding="utf-8") as f:
        json.dump(queue, f, indent=2, default=str)
 
    print(f"Queued: {task_id} ({priority} priority)")
 
 
# ── Display commands ───────────────────────────────────
 
def show_status(workspace: str):
    print("=== Cassius System Status ===\n")
 
    if ping_ollama():
        models = list_local_models()
        print(f"Ollama: RUNNING ({len(models)} models loaded)")
    else:
        print("Ollama: NOT RUNNING")
        print("  Start with: ollama serve")
        return
 
    loader = get_loader(workspace)
    loader.load()
    status = loader.status()
    print(f"Governance: {len(status['docs_loaded'])} docs loaded ({status['preamble_chars']} chars)")
    for doc in status["docs_loaded"]:
        print(f"  + {doc}")
 
    registry = load_registry()
    agents = list_registry_agents(registry)
    print(f"Registry: {len(agents)} agents")
    if agents:
        for a in agents:
            model = a.get("model", "unknown")
            if model.startswith("ollama/"):
                model = model[7:]
            print(f"  + {a['id']:20s} {model}")
 
    queue_path = os.path.join(workspace, "task-queue.json")
    if os.path.isfile(queue_path):
        with open(queue_path, "r", encoding="utf-8") as f:
            queue = json.load(f)
        pending = sum(1 for t in queue if t.get("status") == "pending")
        completed = sum(1 for t in queue if t.get("status") == "completed")
        print(f"Queue: {pending} pending, {completed} completed, {len(queue)} total")
    else:
        print("Queue: No task queue file")
 
 
def show_models():
    if not ping_ollama():
        print("Ollama is not running. Start with: ollama serve")
        return
    models = list_local_models()
    if models:
        print(f"Local Ollama models ({len(models)}):\n")
        for m in sorted(models):
            print(f"  {m}")
    else:
        print("No models found.")
 
 
def show_agents():
    registry = load_registry()
    agents = list_registry_agents(registry)
    if not agents:
        print("No agents found in registry.")
        return
    print(f"Registered agents ({len(agents)}):\n")
    print(f"  {'ID':20s} {'Model':40s}")
    print(f"  {'-'*20} {'-'*40}")
    for a in agents:
        print(f"  {a['id']:20s} {a.get('model', 'unknown')}")
 
 
# ── Chain execution ────────────────────────────────────
 
def run_chain(prompt: str, chain_spec: str, workspace: str, verbose: bool = False):
    if not ping_ollama():
        print("ERROR: Ollama is not running.")
        sys.exit(1)
 
    load_governance(workspace)
 
    if chain_spec == "auto":
        print(f"[auto-chain] Tribune is planning the task decomposition...")
        result = auto_chain(prompt)
    else:
        agent_ids = [a.strip() for a in chain_spec.split(">") if a.strip()]
        if not agent_ids:
            print("Invalid chain format. Use: agent1>agent2>agent3")
            sys.exit(1)
 
        steps = []
        for i, agent_id in enumerate(agent_ids):
            if i == 0:
                task = prompt
            else:
                task = (
                    f"Continue working on this task based on the previous agent's output.\n\n"
                    f"Original task: {prompt}\n\nPrevious output:\n{{prev}}"
                )
            steps.append(ChainStep(agent=agent_id, task=task))
 
        print(f"[chain] {' > '.join(agent_ids)}")
        print(f"[task] {prompt[:80]}{'...' if len(prompt) > 80 else ''}\n")
        result = chain_dispatch(steps)
 
    print(f"\n{result.summary()}")
    print(f"\n{'='*60}")
    print(result.final_response)
    print(f"{'='*60}")
 
 
# ── Single dispatch ────────────────────────────────────
 
def run_prompt(
    prompt: str,
    workspace: str,
    tier: str = None,
    agent_name: str = None,
    agent_model: str = None,
    no_review: bool = False,
    verbose: bool = False,
    file_content: str = None,
):
    if not ping_ollama():
        print("ERROR: Ollama is not running.")
        sys.exit(1)
 
    load_governance(workspace)
 
    # If files were loaded, build file-aware prompt
    if file_content:
        prompt = build_file_prompt(prompt, file_content)
 
    # Resolve agent
    if agent_name:
        registry = load_registry()
        found = find_agent_in_registry(registry, agent_name)
        if found:
            agent_name, model = found
            if agent_model:
                model = agent_model
        elif agent_model:
            model = agent_model
        else:
            print(f"Agent '{agent_name}' not in registry.")
            sys.exit(1)
    else:
        tier = tier or DEFAULT_TIER
        if tier not in TIER_DEFAULTS:
            print(f"Unknown tier: {tier}")
            sys.exit(1)
        agent_name, model = TIER_DEFAULTS[tier]
 
    if verbose:
        print(f"Agent: {agent_name} ({model})")
        print(f"Prompt length: {len(prompt)} chars")
        print("---")
 
    print(f"[{agent_name}] Working...", end="", flush=True)
    result = dispatch(
        agent_name=agent_name,
        agent_model=model,
        prompt=prompt,
    )
    print(f" done ({result['elapsed_s']}s)")
 
    if not result["success"]:
        print(f"\nERROR: {result['error']}")
        sys.exit(1)
 
    response = result["response"]
 
    review_passed = None
    if not no_review:
        review_result = review(
            agent_output=response,
            original_task=prompt,
            agent_name=agent_name,
            use_tribune=(agent_name != "tribune"),
        )
        review_passed = review_result.passed
        if verbose:
            print(f"\n[Review] {review_result.method}: score={review_result.score:.2f}")
 
    print(f"\n{'='*60}")
    print(response)
    print(f"{'='*60}")
 
    save_session(
        task=prompt[:200],
        agent_name=agent_name,
        response=response,
        success=result["success"],
        elapsed_s=result["elapsed_s"],
        review_passed=review_passed,
    )
 
 
# ── Main ───────────────────────────────────────────────
 
def main():
    parser = argparse.ArgumentParser(
        prog="cassius",
        description="Cassius — Local AI agent system CLI",
    )
    parser.add_argument(
        "prompt",
        nargs="?",
        help="Task prompt to send to agents",
    )
    parser.add_argument(
        "--file", "-f",
        nargs="+",
        help="File(s) to include as context (supports globs: src/*.py)",
    )
    parser.add_argument(
        "--tier", "-t",
        choices=list(TIER_DEFAULTS.keys()),
        default=None,
        help=f"Agent tier (default: {DEFAULT_TIER})",
    )
    parser.add_argument(
        "--agent", "-a",
        help="Specific agent ID (e.g., tribune, sovereign, smith)",
    )
    parser.add_argument(
        "--model", "-m",
        help="Override Ollama model",
    )
    parser.add_argument(
        "--chain", "-c",
        nargs="?",
        const="auto",
        default=None,
        help="Multi-agent chain. Use alone for auto-plan, or specify: smith>tribune",
    )
    parser.add_argument(
        "--queue", "-q",
        action="store_true",
        help="Add to cron queue instead of running now",
    )
    parser.add_argument(
        "--priority",
        choices=["low", "normal", "high", "critical"],
        default="normal",
        help="Task priority (for --queue)",
    )
    parser.add_argument(
        "--status", "-s",
        action="store_true",
        help="Show system status",
    )
    parser.add_argument(
        "--models",
        action="store_true",
        help="List local Ollama models",
    )
    parser.add_argument(
        "--agents",
        action="store_true",
        help="List registered agents",
    )
    parser.add_argument(
        "--no-review",
        action="store_true",
        help="Skip Tribune review",
    )
    parser.add_argument(
        "--recall", "-r",
        help="Search past session memory",
    )
    parser.add_argument(
        "--verbose", "-v",
        action="store_true",
        help="Verbose output",
    )
    parser.add_argument(
        "--workspace", "-w",
        default=DEFAULT_WORKSPACE,
        help="Workspace path",
    )
 
    args = parser.parse_args()
 
    # Info commands
    if args.status:
        show_status(args.workspace)
        return
    if args.models:
        show_models()
        return
    if args.agents:
        show_agents()
        return
    if args.recall:
        print(recall(args.recall))
        return
 
    # Need a prompt for everything below
    if not args.prompt:
        parser.print_help()
        return
 
    # Read files if specified
    file_content = None
    if args.file:
        print(f"Reading {len(args.file)} file pattern(s)...")
        file_content = read_files(args.file)
 
    # Queue mode
    if args.queue:
        add_to_queue(args.workspace, args.prompt, args.priority)
        return
 
    # Chain mode (files get injected into the first step's prompt)
    if args.chain is not None:
        prompt = args.prompt
        if file_content:
            prompt = build_file_prompt(args.prompt, file_content)
        run_chain(prompt, args.chain, args.workspace, args.verbose)
        return
 
    # Single dispatch mode
    run_prompt(
        prompt=args.prompt,
        workspace=args.workspace,
        tier=args.tier,
        agent_name=args.agent,
        agent_model=args.model,
        no_review=args.no_review,
        verbose=args.verbose,
        file_content=file_content,
    )
 
 
if __name__ == "__main__":
    logging.basicConfig(
        level=logging.WARNING,
        format="%(asctime)s %(message)s",
    )
    main()
 
