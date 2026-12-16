"""Tool layer for the Stage 4 harness.

Public entry points:

    default_registry()  -> the registry every tool is registered in
    Episode.create(...) -> a per-episode jail plus the read-only fixture root
    ToolRunner          -> executes an action list, refusing unregistered tools
"""

from .episode import Episode, ToolRunner, ActionResult
from .registry import (
    DEFAULT_REGISTRY,
    Registry,
    ToolClass,
    ToolContext,
    ToolSpec,
    default_registry,
)

__all__ = [
    "ActionResult",
    "DEFAULT_REGISTRY",
    "Episode",
    "Registry",
    "ToolClass",
    "ToolContext",
    "ToolRunner",
    "ToolSpec",
    "default_registry",
]
