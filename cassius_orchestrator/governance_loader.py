"""
governance_loader.py — Auto-loads governance docs into agent system prompts.

Reads SOUL.md, USER.md, and optionally BOOTSTRAP.md from the workspace root
and builds a system prompt preamble that gets prepended to every agent dispatch.

Zero external dependencies. Pure local file I/O.
"""

import os
import logging

logger = logging.getLogger("cassius.governance")

# Default workspace root — override via CASSIUS_WORKSPACE env var
DEFAULT_WORKSPACE = os.path.expanduser(r"~\.openclaw\workspace")

# Governance docs to load, in order. Each tuple is (filename, required).
# Required docs cause a startup warning if missing. Optional ones are silent.
GOVERNANCE_DOCS = [
    ("SOUL.md", True),
    ("USER.md", True),
    ("BOOTSTRAP.md", False),
    ("IDENTITY.md", False),
]

# Separator between docs in the assembled prompt
DOC_SEPARATOR = "\n\n---\n\n"


class GovernanceLoader:
    """Loads governance markdown files and assembles a system prompt preamble."""

    def __init__(self, workspace: str = None):
        self.workspace = workspace or os.environ.get("CASSIUS_WORKSPACE", DEFAULT_WORKSPACE)
        self._cache: dict[str, str] = {}
        self._preamble: str = ""
        self._loaded = False

    def load(self, force_reload: bool = False) -> str:
        """
        Read all governance docs from disk and assemble the preamble.
        Caches result — call with force_reload=True to re-read files.
        Returns the assembled preamble string.
        """
        if self._loaded and not force_reload:
            return self._preamble

        self._cache.clear()
        sections = []

        for filename, required in GOVERNANCE_DOCS:
            filepath = os.path.join(self.workspace, filename)
            if not os.path.isfile(filepath):
                if required:
                    logger.warning(f"Required governance doc missing: {filepath}")
                continue

            try:
                with open(filepath, "r", encoding="utf-8") as f:
                    content = f.read().strip()
                if content:
                    self._cache[filename] = content
                    sections.append(f"# [{filename}]\n\n{content}")
                    logger.info(f"Loaded governance doc: {filename} ({len(content)} chars)")
                else:
                    logger.warning(f"Governance doc is empty: {filename}")
            except Exception as e:
                logger.error(f"Failed to read {filename}: {e}")
                if required:
                    logger.warning(f"Startup will proceed without required doc: {filename}")

        self._preamble = DOC_SEPARATOR.join(sections)
        self._loaded = True
        logger.info(
            f"Governance preamble assembled: {len(sections)} docs, "
            f"{len(self._preamble)} chars total"
        )
        return self._preamble

    def get_preamble(self) -> str:
        """Return cached preamble, loading if needed."""
        if not self._loaded:
            self.load()
        return self._preamble

    def get_doc(self, filename: str) -> str | None:
        """Return a single cached governance doc by filename."""
        if not self._loaded:
            self.load()
        return self._cache.get(filename)

    def build_system_prompt(self, agent_name: str, agent_role: str = "") -> str:
        """
        Build a full system prompt for a specific agent.
        Prepends governance preamble, then adds agent identity.
        """
        preamble = self.get_preamble()
        parts = []

        if preamble:
            parts.append(preamble)

        # Agent-specific identity block
        agent_block = f"# [AGENT IDENTITY]\n\nYou are {agent_name}."
        if agent_role:
            agent_block += f" {agent_role}"
        agent_block += (
            "\n\nFollow all governance rules above. "
            "Your outputs must comply with BOOTSTRAP.md constraints. "
            "Log all routing decisions per BOOTSTRAP.md format."
        )
        parts.append(agent_block)

        return DOC_SEPARATOR.join(parts)

    def status(self) -> dict:
        """Return loader status for the dashboard."""
        return {
            "loaded": self._loaded,
            "workspace": self.workspace,
            "docs_loaded": list(self._cache.keys()),
            "preamble_chars": len(self._preamble),
        }


# Module-level singleton for easy import
_default_loader: GovernanceLoader | None = None


def get_loader(workspace: str = None) -> GovernanceLoader:
    """Get or create the default GovernanceLoader singleton."""
    global _default_loader
    if _default_loader is None or workspace:
        _default_loader = GovernanceLoader(workspace)
    return _default_loader


def load_governance(workspace: str = None) -> str:
    """Convenience: load governance and return preamble."""
    return get_loader(workspace).load()


def build_system_prompt(agent_name: str, agent_role: str = "", workspace: str = None) -> str:
    """Convenience: build a full system prompt for an agent."""
    return get_loader(workspace).build_system_prompt(agent_name, agent_role)
