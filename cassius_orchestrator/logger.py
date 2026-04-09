"""Routing logger — appends structured JSONL after every completed task.

Creates directory and file if they don't exist.
Never claims success without verifying the write.
"""

from __future__ import annotations
import json
import os
from .models import RoutingRecord
from . import config


class RoutingLogger:
    """Append-only JSONL routing logger."""

    def __init__(self, log_path: str | None = None):
        self.log_path = log_path or config.LOG_FILE

    def log(self, record: RoutingRecord) -> bool:
        """Write a single routing record. Returns True on verified success."""
        try:
            # Ensure directory exists
            log_dir = os.path.dirname(self.log_path)
            if log_dir:
                os.makedirs(log_dir, exist_ok=True)

            # Build the JSON line
            entry = {
                "time": record.time,
                "agent": record.agent,
                "initial": record.initial,
                "review": record.review,
                "final": record.final,
                "escalation": "yes" if record.escalation else "no",
                "task": record.task_label,
                "attempts": record.attempts,
                "elapsed": record.elapsed,
            }
            line = json.dumps(entry, ensure_ascii=False) + "\n"

            # Append
            with open(self.log_path, "a", encoding="utf-8") as f:
                f.write(line)

            # Verify: read back the last line
            return self._verify_last_line(entry)

        except Exception:
            return False

    def _verify_last_line(self, expected: dict) -> bool:
        """Verify the last line of the log matches what we wrote."""
        try:
            with open(self.log_path, "r", encoding="utf-8") as f:
                lines = f.readlines()
            if not lines:
                return False
            last = json.loads(lines[-1].strip())
            return last.get("time") == expected.get("time") and last.get("task") == expected.get("task")
        except Exception:
            return False

    def read_all(self) -> list[dict]:
        """Read all log entries. Useful for diagnostics."""
        entries = []
        try:
            with open(self.log_path, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line:
                        entries.append(json.loads(line))
        except FileNotFoundError:
            pass
        return entries
