"""
reviewer.py — LLM-assisted output review via Tribune agent.

Replaces pure rule-based review with a two-stage process:
  1. Fast rule-based pre-check (catches obvious failures immediately)
  2. Tribune LLM evaluation (dispatches to Tribune for quality assessment)

Falls back to rule-based only if Tribune is unavailable (Ollama down, model
not loaded, timeout). This keeps the system resilient — never blocks on
a failed review.

Zero external dependencies. All Ollama calls are local.
"""

import json
import logging
import re
from typing import Any

logger = logging.getLogger("cassius.reviewer")

# Tribune agent config — must match openclaw.json registry
TRIBUNE_AGENT = "Tribune"
TRIBUNE_MODEL = "qwen3:8b"  # Adjust if your Tribune uses a different model
TRIBUNE_ROLE = (
    "You are Tribune, the quality review agent. "
    "Evaluate the output below for correctness, completeness, "
    "compliance with governance rules, and clarity. "
    "You must respond ONLY with a JSON object."
)

# Rule-based thresholds (pre-check, fast)
MIN_RESPONSE_LENGTH = 20  # chars — anything shorter is probably a failure
MAX_RESPONSE_LENGTH = 50000  # chars — sanity cap
REFUSAL_PATTERNS = [
    r"(?i)i('m| am) (not able|unable) to",
    r"(?i)i can('|no)t help with",
    r"(?i)as an ai",
    r"(?i)i don('|o no)t have (access|the ability)",
]


class ReviewResult:
    """Structured review outcome."""

    def __init__(
        self,
        passed: bool,
        method: str,  # "rule-based" | "tribune" | "fallback"
        score: float = 0.0,  # 0.0-1.0
        issues: list[str] = None,
        feedback: str = "",
        raw_tribune_response: str = "",
    ):
        self.passed = passed
        self.method = method
        self.score = score
        self.issues = issues or []
        self.feedback = feedback
        self.raw_tribune_response = raw_tribune_response

    def to_dict(self) -> dict:
        return {
            "passed": self.passed,
            "method": self.method,
            "score": self.score,
            "issues": self.issues,
            "feedback": self.feedback,
        }


def review(
    agent_output: str,
    original_task: str,
    agent_name: str,
    use_tribune: bool = True,
) -> ReviewResult:
    """
    Review an agent's output.
    
    Args:
        agent_output: The text output from the agent
        original_task: The original task/prompt that was dispatched
        agent_name: Which agent produced this output
        use_tribune: Whether to attempt Tribune LLM review
        
    Returns:
        ReviewResult with pass/fail, score, and feedback
    """
    # Stage 1: Fast rule-based pre-check
    precheck = _rule_based_check(agent_output, agent_name)
    if not precheck.passed:
        logger.info(f"[Review] {agent_name} failed rule-based pre-check: {precheck.issues}")
        return precheck

    # Stage 2: Tribune LLM review (if enabled)
    if use_tribune:
        tribune_result = _tribune_review(agent_output, original_task, agent_name)
        if tribune_result is not None:
            return tribune_result
        logger.warning("[Review] Tribune unavailable, falling back to rule-based pass")

    # Fallback: rule-based pass
    precheck.method = "fallback" if use_tribune else "rule-based"
    return precheck


def _rule_based_check(output: str, agent_name: str) -> ReviewResult:
    """
    Fast rule-based pre-check. Catches obvious failures.
    Returns ReviewResult — if passed=True, score is a rough estimate.
    """
    issues = []

    # Empty or too short
    if not output or len(output.strip()) < MIN_RESPONSE_LENGTH:
        issues.append(f"Response too short ({len(output.strip())} chars)")

    # Too long (possible runaway generation)
    if len(output) > MAX_RESPONSE_LENGTH:
        issues.append(f"Response exceeds max length ({len(output)} chars)")

    # Refusal detection
    for pattern in REFUSAL_PATTERNS:
        if re.search(pattern, output[:500]):  # Check first 500 chars
            issues.append("Response appears to be a refusal/inability statement")
            break

    # Empty code blocks (common failure mode)
    if "```" in output:
        code_blocks = re.findall(r"```[\w]*\n(.*?)```", output, re.DOTALL)
        empty_blocks = [b for b in code_blocks if not b.strip()]
        if empty_blocks:
            issues.append(f"{len(empty_blocks)} empty code block(s)")

    if issues:
        return ReviewResult(
            passed=False,
            method="rule-based",
            score=0.2,
            issues=issues,
            feedback=f"Pre-check failed: {'; '.join(issues)}",
        )

    # Rough quality score based on length and structure
    score = _estimate_quality_score(output)
    return ReviewResult(
        passed=True,
        method="rule-based",
        score=score,
        feedback="Passed rule-based pre-check",
    )


def _tribune_review(output: str, task: str, agent_name: str) -> ReviewResult | None:
    """
    Dispatch to Tribune for LLM-assisted quality review.
    Returns ReviewResult or None if Tribune is unavailable.
    """
    # Import dispatcher here to avoid circular imports
    from dispatcher import dispatch

    # Build the review prompt
    review_prompt = f"""Review this agent output for quality.

ORIGINAL TASK:
{task[:2000]}

AGENT: {agent_name}

AGENT OUTPUT:
{output[:4000]}

Evaluate on these criteria:
1. CORRECTNESS: Does the output address the task accurately?
2. COMPLETENESS: Does it cover all aspects of the task?
3. GOVERNANCE: Does it follow output constraints (no preamble fluff, structured, actionable)?
4. CLARITY: Is it clear and well-organized?

Respond ONLY with this JSON (no markdown, no backticks, no other text):
{{"passed": true/false, "score": 0.0-1.0, "issues": ["issue1", "issue2"], "feedback": "one sentence summary"}}
"""

    try:
        result = dispatch(
            agent_name=TRIBUNE_AGENT,
            agent_model=TRIBUNE_MODEL,
            prompt=review_prompt,
            agent_role=TRIBUNE_ROLE,
            timeout=90,
            temperature=0.3,  # Low temp for consistent evaluation
        )

        if not result["success"]:
            logger.warning(f"[Tribune] Dispatch failed: {result['error']}")
            return None

        # Parse Tribune's JSON response
        return _parse_tribune_response(result["response"])

    except Exception as e:
        logger.error(f"[Tribune] Review error: {e}")
        return None


def _parse_tribune_response(response: str) -> ReviewResult | None:
    """Parse Tribune's JSON response into a ReviewResult."""
    # Strip markdown fences if present
    clean = response.strip()
    clean = re.sub(r"^```(?:json)?\s*", "", clean)
    clean = re.sub(r"\s*```$", "", clean)
    clean = clean.strip()

    try:
        data = json.loads(clean)
        return ReviewResult(
            passed=bool(data.get("passed", False)),
            method="tribune",
            score=float(data.get("score", 0.5)),
            issues=data.get("issues", []),
            feedback=data.get("feedback", ""),
            raw_tribune_response=response,
        )
    except (json.JSONDecodeError, ValueError) as e:
        logger.warning(f"[Tribune] Could not parse response as JSON: {e}")
        logger.debug(f"[Tribune] Raw response: {response[:500]}")

        # Try to salvage — if Tribune said "pass" or gave a high score in text
        if any(word in response.lower() for word in ["passed", "looks good", "acceptable"]):
            return ReviewResult(
                passed=True,
                method="tribune",
                score=0.7,
                feedback="Tribune approved (parsed from text)",
                raw_tribune_response=response,
            )

        return None


def _estimate_quality_score(output: str) -> float:
    """Rough heuristic quality score for rule-based fallback."""
    score = 0.5

    # Length bonus (up to +0.2)
    length = len(output.strip())
    if length > 200:
        score += 0.1
    if length > 500:
        score += 0.1

    # Structure bonus (headings, lists, code blocks)
    if re.search(r"^#+\s", output, re.MULTILINE):
        score += 0.05
    if re.search(r"^[-*]\s", output, re.MULTILINE):
        score += 0.05
    if "```" in output:
        score += 0.05

    return min(score, 1.0)
