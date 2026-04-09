"""
memory_manager.py — Persistent memory system for Cassius agents.
 
Follows MEMORY.md governance rules:
  - Durable system truths live in workspace/MEMORY.md
  - Daily continuity lives in .openclaw/memory/YYYY-MM-DD*.md
  - Prefer compressed working summaries over repeated raw file loads
  - Important failures should be documented so future sessions improve
 
Provides:
  - load_recent_context(): Reads last N days of session logs + MEMORY.md
  - save_session(): Writes a session summary after each CLI interaction
  - search_memory(): Keyword search across all memory files
  - build_memory_prompt(): Builds a memory context block for agent prompts
 
Zero external dependencies. Pure local file I/O.
"""
 
import os
import re
import logging
from datetime import datetime, timezone, timedelta
from glob import glob
 
logger = logging.getLogger("cassius.memory")
 
# Paths
DEFAULT_WORKSPACE = os.path.expanduser(r"~\.openclaw\workspace")
OPENCLAW_ROOT = os.path.expanduser(r"~\.openclaw")
MEMORY_DIR = os.path.join(DEFAULT_WORKSPACE, "memory")
MEMORY_MD = os.path.join(DEFAULT_WORKSPACE, "MEMORY.md")
 
# How many days of session logs to include in context
DEFAULT_LOOKBACK_DAYS = 3
# Max chars of memory context to inject (don't blow up the prompt)
MAX_MEMORY_CONTEXT_CHARS = 4000
# Max chars per individual memory file when building context
MAX_PER_FILE_CHARS = 1500
 
 
def load_durable_truths(workspace: str = None) -> str:
    """Load MEMORY.md — the durable system truths."""
    path = os.path.join(workspace or DEFAULT_WORKSPACE, "MEMORY.md")
    if not os.path.isfile(path):
        logger.warning("MEMORY.md not found")
        return ""
    try:
        with open(path, "r", encoding="utf-8") as f:
            return f.read().strip()
    except Exception as e:
        logger.error(f"Failed to read MEMORY.md: {e}")
        return ""
 
 
def list_memory_files(days: int = DEFAULT_LOOKBACK_DAYS) -> list[str]:
    """
    List memory files from the last N days, newest first.
    Matches files like: 2026-04-05.md, 2026-04-05-session-memory.md, etc.
    """
    if not os.path.isdir(MEMORY_DIR):
        logger.info(f"Memory directory not found: {MEMORY_DIR}")
        return []
 
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    cutoff_str = cutoff.strftime("%Y-%m-%d")
 
    all_files = glob(os.path.join(MEMORY_DIR, "*.md"))
    recent = []
    for f in all_files:
        basename = os.path.basename(f)
        # Extract date prefix (YYYY-MM-DD)
        match = re.match(r"(\d{4}-\d{2}-\d{2})", basename)
        if match:
            file_date = match.group(1)
            if file_date >= cutoff_str:
                recent.append(f)
 
    # Sort newest first
    recent.sort(reverse=True)
    return recent
 
 
def load_recent_context(days: int = DEFAULT_LOOKBACK_DAYS, workspace: str = None) -> str:
    """
    Build a memory context string from recent session logs + durable truths.
    Returns a compressed summary suitable for injection into agent prompts.
    """
    parts = []
    total_chars = 0
 
    # 1. Durable truths first (always included, but compressed)
    truths = load_durable_truths(workspace)
    if truths:
        # Extract just the key sections, skip the header
        compressed = _compress_truths(truths)
        parts.append(f"# [MEMORY — Durable Truths]\n\n{compressed}")
        total_chars += len(compressed)
 
    # 2. Recent session logs
    memory_files = list_memory_files(days)
    if memory_files:
        parts.append(f"# [MEMORY — Recent Sessions ({len(memory_files)} files)]")
 
        for fpath in memory_files:
            if total_chars >= MAX_MEMORY_CONTEXT_CHARS:
                break
 
            basename = os.path.basename(fpath)
            try:
                with open(fpath, "r", encoding="utf-8") as f:
                    content = f.read().strip()
 
                # Compress: take summary sections, skip full conversation logs
                summary = _extract_summary(content, basename)
                if summary and len(summary) > 20:
                    remaining = MAX_MEMORY_CONTEXT_CHARS - total_chars
                    truncated = summary[:min(MAX_PER_FILE_CHARS, remaining)]
                    parts.append(f"\n## {basename}\n{truncated}")
                    total_chars += len(truncated)
            except Exception as e:
                logger.warning(f"Failed to read memory file {basename}: {e}")
 
    if not parts:
        return ""
 
    context = "\n\n".join(parts)
    logger.info(f"Memory context built: {len(context)} chars from {len(memory_files)} files")
    return context
 
 
def _compress_truths(truths: str) -> str:
    """Extract key rules from MEMORY.md without the full markdown structure."""
    lines = []
    for line in truths.split("\n"):
        line = line.strip()
        # Keep bullet points and key rules, skip headers and blank lines
        if line.startswith("- "):
            lines.append(line)
    return "\n".join(lines) if lines else truths[:MAX_PER_FILE_CHARS]
 
 
def _extract_summary(content: str, filename: str) -> str:
    """
    Extract the useful summary from a memory file.
    Looks for Summary sections, Key Discussions, Next Steps.
    Falls back to first N chars if no structure found.
    """
    # Look for structured summary sections
    summary_patterns = [
        r"## (?:Conversation )?Summary\s*\n(.*?)(?=\n##|\Z)",
        r"### Key Discussions\s*\n(.*?)(?=\n###|\n##|\Z)",
        r"### Next Steps\s*\n(.*?)(?=\n###|\n##|\Z)",
        r"### Recommendations\s*\n(.*?)(?=\n###|\n##|\Z)",
    ]
 
    extracted = []
    for pattern in summary_patterns:
        matches = re.findall(pattern, content, re.DOTALL)
        for match in matches:
            text = match.strip()
            if text and len(text) > 10:
                extracted.append(text)
 
    if extracted:
        return "\n".join(extracted)
 
    # No structured sections found — take the first chunk
    # Skip the header lines
    lines = content.split("\n")
    body_start = 0
    for i, line in enumerate(lines):
        if line.strip() and not line.startswith("#") and not line.startswith("-"):
            body_start = i
            break
 
    return "\n".join(lines[body_start:body_start + 20])
 
 
def build_memory_prompt(days: int = DEFAULT_LOOKBACK_DAYS, workspace: str = None) -> str:
    """
    Build a memory context block ready to inject into an agent's system prompt.
    """
    context = load_recent_context(days, workspace)
    if not context:
        return ""
 
    return (
        "# [ACTIVE MEMORY]\n\n"
        "The following is context from recent sessions and durable system truths. "
        "Use this to maintain continuity. Do not re-read files that are summarized here.\n\n"
        f"{context}"
    )
 
 
def save_session(
    task: str,
    agent_name: str,
    response: str,
    success: bool,
    elapsed_s: float = 0,
    review_passed: bool = None,
    workspace: str = None,
) -> str | None:
    """
    Save a session summary to the daily memory file.
    Appends to memory/YYYY-MM-DD.md (or creates it).
    Returns the filepath written, or None on failure.
    """
    if not os.path.isdir(MEMORY_DIR):
        try:
            os.makedirs(MEMORY_DIR, exist_ok=True)
        except Exception as e:
            logger.error(f"Cannot create memory dir: {e}")
            return None
 
    today = datetime.now().strftime("%Y-%m-%d")
    filepath = os.path.join(MEMORY_DIR, f"{today}.md")
 
    # Build the session entry
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    status = "completed" if success else "failed"
    review_str = ""
    if review_passed is not None:
        review_str = f"- **Review**: {'passed' if review_passed else 'failed'}\n"
 
    # Compress the response to a short summary (first 200 chars)
    response_summary = response.strip()[:200].replace("\n", " ")
    if len(response.strip()) > 200:
        response_summary += "..."
 
    entry = (
        f"\n\n### {now} — {agent_name} ({status})\n"
        f"- **Task**: {task[:200]}\n"
        f"- **Agent**: {agent_name}\n"
        f"- **Status**: {status}\n"
        f"- **Time**: {elapsed_s}s\n"
        f"{review_str}"
        f"- **Summary**: {response_summary}\n"
    )
 
    try:
        # Create or append
        if os.path.isfile(filepath):
            with open(filepath, "a", encoding="utf-8") as f:
                f.write(entry)
        else:
            with open(filepath, "w", encoding="utf-8") as f:
                f.write(f"# Session Log — {today}\n")
                f.write(entry)
 
        logger.info(f"Session saved to {filepath}")
        return filepath
    except Exception as e:
        logger.error(f"Failed to save session: {e}")
        return None
 
 
def search_memory(query: str, max_results: int = 5) -> list[dict]:
    """
    Search across all memory files for a keyword/phrase.
    Returns list of {file, date, matches} dicts, newest first.
    """
    if not os.path.isdir(MEMORY_DIR):
        return []
 
    all_files = glob(os.path.join(MEMORY_DIR, "*.md"))
    all_files.sort(reverse=True)  # Newest first
 
    query_lower = query.lower()
    query_words = query_lower.split()
    results = []
 
    for fpath in all_files:
        try:
            with open(fpath, "r", encoding="utf-8") as f:
                content = f.read()
 
            content_lower = content.lower()
 
            # Check if any query words appear
            if not any(w in content_lower for w in query_words):
                continue
 
            # Find matching lines
            matching_lines = []
            for line in content.split("\n"):
                if any(w in line.lower() for w in query_words):
                    matching_lines.append(line.strip())
 
            if matching_lines:
                basename = os.path.basename(fpath)
                date_match = re.match(r"(\d{4}-\d{2}-\d{2})", basename)
                date = date_match.group(1) if date_match else "unknown"
 
                results.append({
                    "file": basename,
                    "date": date,
                    "path": fpath,
                    "matches": matching_lines[:5],  # Top 5 matching lines
                })
 
                if len(results) >= max_results:
                    break
 
        except Exception as e:
            logger.warning(f"Error searching {fpath}: {e}")
 
    return results
 
 
def recall(query: str) -> str:
    """
    Human-friendly recall: search memory and format results for display.
    """
    results = search_memory(query)
    if not results:
        return f"No memories found matching '{query}'."
 
    lines = [f"Found {len(results)} memory file(s) matching '{query}':\n"]
    for r in results:
        lines.append(f"  [{r['date']}] {r['file']}")
        for m in r["matches"][:3]:
            lines.append(f"    > {m[:120]}")
        lines.append("")
 
    return "\n".join(lines)
 
