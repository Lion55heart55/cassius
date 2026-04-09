"""Task classifier for the Cassius orchestration engine.

Uses rule-based heuristics to classify tasks quickly without calling a heavy model.
Falls back to Goblin (4B) for ambiguous cases if needed.
"""

from __future__ import annotations
import re
from .models import Task, TaskType, Complexity


# ── Keyword patterns ───────────────────────────────────

_CODE_KEYWORDS = re.compile(
    r"\b(code|function|class|def |import |bug|debug|refactor|script|compile|syntax|"
    r"error|traceback|exception|implement|api|endpoint|test|unittest|pytest|"
    r"variable|loop|regex|parse|json|yaml|sql|query|database|schema|migration|"
    r"\.py|\.js|\.ts|\.rs|\.go|\.java|\.cpp|\.c\b|\.html|\.css|docker|git)\b",
    re.IGNORECASE,
)

_RESEARCH_KEYWORDS = re.compile(
    r"\b(research|compare|difference|between|vs\.?|versus|pros and cons|"
    r"advantages|disadvantages|review|evaluate|benchmark|survey|find out|"
    r"look up|search for|what is|who is|explain)\b",
    re.IGNORECASE,
)

_PLANNING_KEYWORDS = re.compile(
    r"\b(plan|strategy|roadmap|architecture|design|decompose|break down|"
    r"outline|structure|organize|prioritize|schedule|milestone|phase|"
    r"workflow|pipeline|system design)\b",
    re.IGNORECASE,
)

_WRITING_KEYWORDS = re.compile(
    r"\b(write|draft|compose|essay|article|blog|report|document|"
    r"summarize|summary|rewrite|polish|edit text|proofread|tone|"
    r"email|letter|memo|narrative|story)\b",
    re.IGNORECASE,
)

_VISION_KEYWORDS = re.compile(
    r"\b(screenshot|image|photo|picture|visual|look at|see this|"
    r"diagram|chart|graph|ui|interface|layout|render)\b",
    re.IGNORECASE,
)

_TOOL_KEYWORDS = re.compile(
    r"\b(create file|write file|save|mkdir|run|execute|shell|command|"
    r"install|download|move|copy|delete|rename|edit file|patch|"
    r"read file|list files|cat |ls |grep)\b",
    re.IGNORECASE,
)

# ── Complexity signals ─────────────────────────────────

_COMPLEX_SIGNALS = re.compile(
    r"\b(multi.?file|multi.?step|complex|architecture|redesign|"
    r"entire|whole system|full|comprehensive|deep dive|thorough|"
    r"production|deploy|migrate|overhaul)\b",
    re.IGNORECASE,
)

_TRIVIAL_SIGNALS = re.compile(
    r"\b(quick|simple|small|tiny|minor|one.?liner|just|only|"
    r"format|rename|typo|capitali[sz]e|hello|hi|hey|thanks)\b",
    re.IGNORECASE,
)


# ── Agent routing table ───────────────────────────────

_TYPE_TO_AGENT: dict[TaskType, tuple[str, int]] = {
    TaskType.UTILITY:   ("Goblin", 0),
    TaskType.RESEARCH:  ("Scout", 1),
    TaskType.WRITING:   ("Shield", 1),    # 8B handles most writing, Lysander for polish
    TaskType.CODE:      ("Shield", 1),    # 8B default, escalate to Smith/Architect/Varro as needed
    TaskType.PLANNING:  ("Shield", 1),    # 8B default, escalate to Praetor if complex
    TaskType.REVIEW:    ("Tribune", 2),
    TaskType.VISION:    ("Aegis", 2),
}


# ── Classifier ─────────────────────────────────────────

class TaskClassifier:
    """Rule-based task classification. Fast, no model calls needed."""

    def classify(self, raw_input: str) -> Task:
        task_type = self._detect_type(raw_input)
        complexity = self._detect_complexity(raw_input, task_type)
        requires_tools = bool(_TOOL_KEYWORDS.search(raw_input))
        requires_vision = bool(_VISION_KEYWORDS.search(raw_input))

        agent_name, tier = _TYPE_TO_AGENT.get(task_type, ("Shield", 1))

        # Bump up for complex tasks
        if complexity == Complexity.COMPLEX and tier < 2:
            if task_type == TaskType.CODE:
                agent_name, tier = ("Architect", 2)
            elif task_type == TaskType.PLANNING:
                agent_name, tier = ("Tribune", 2)
            else:
                agent_name, tier = ("Tribune", 2)

        if complexity == Complexity.EXTREME:
            if task_type == TaskType.CODE:
                agent_name, tier = ("Varro", 3)
            else:
                agent_name, tier = ("Reaper", 3)

        # Vision override
        if requires_vision:
            agent_name, tier = ("Aegis", 2)

        return Task(
            raw_input=raw_input,
            task_type=task_type,
            complexity=complexity,
            requires_tools=requires_tools,
            requires_vision=requires_vision,
            suggested_agent=agent_name,
            suggested_tier=tier,
        )

    def _detect_type(self, text: str) -> TaskType:
        """Score each type by keyword hits and pick the strongest."""
        scores: dict[TaskType, int] = {
            TaskType.CODE:     len(_CODE_KEYWORDS.findall(text)),
            TaskType.RESEARCH: len(_RESEARCH_KEYWORDS.findall(text)),
            TaskType.PLANNING: len(_PLANNING_KEYWORDS.findall(text)),
            TaskType.WRITING:  len(_WRITING_KEYWORDS.findall(text)),
            TaskType.VISION:   len(_VISION_KEYWORDS.findall(text)),
        }

        best_type = max(scores, key=scores.get)  # type: ignore
        if scores[best_type] == 0:
            return TaskType.UTILITY

        return best_type

    def _detect_complexity(self, text: str, task_type: TaskType) -> Complexity:
        trivial_hits = len(_TRIVIAL_SIGNALS.findall(text))
        complex_hits = len(_COMPLEX_SIGNALS.findall(text))

        # Length heuristic
        word_count = len(text.split())

        if trivial_hits > complex_hits and word_count < 20:
            return Complexity.TRIVIAL

        if complex_hits >= 2 or word_count > 200:
            return Complexity.COMPLEX

        if complex_hits >= 3 and word_count > 300:
            return Complexity.EXTREME

        return Complexity.NORMAL
