"""Path and read errors, under the names the evaluator expects."""

from __future__ import annotations

from src.tools.errors import PathNotFound, PathRejected, ToolError


class ReadNotFound(ToolError):
    """A read target that is in neither the jail nor the fixture root."""


__all__ = ["ReadNotFound", "PathNotFound", "PathRejected", "ToolError"]
