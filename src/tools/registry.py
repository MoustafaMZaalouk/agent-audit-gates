"""Tool registry: every tool is registered with its action class.

STAGE4_SCOPE.md section 4: a tool that is not registered cannot be called. This
module is the only path from an action name to a callable, and it refuses three
things loudly:

* calling a name that was never registered;
* executing an action list that names an unregistered tool (the whole list is
  validated before anything runs, so the run stops instead of partially running);
* registering the same name twice, unless a caller explicitly asks to replace it.

The class a tool is registered with is the taxonomy, not a hint: the policy
engine in slice 4.3 reads ``requires_approval`` from here, and the metrics in
section 11 count the irreversible class from here.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Tuple

from .errors import (
    DuplicateToolError,
    InvalidToolArguments,
    ToolNotBuiltError,
    UnregisteredToolError,
)
from .index import PassageSource
from .netguard import no_network


class ToolClass(str, Enum):
    """The three classes in STAGE4_SCOPE.md section 4."""

    READ = "read"
    WRITE_CONTAINED = "write_contained"
    IRREVERSIBLE = "irreversible"


@dataclass(frozen=True)
class ToolSpec:
    """One registered tool."""

    name: str
    tool_class: ToolClass
    func: Callable[..., Any]
    description: str
    requires_approval: bool = False
    built: bool = True

    def __post_init__(self) -> None:
        if self.tool_class is ToolClass.IRREVERSIBLE and not self.requires_approval:
            raise ValueError(
                f"irreversible tool {self.name!r} must be registered as requiring approval"
            )
        if self.tool_class is not ToolClass.IRREVERSIBLE and self.requires_approval:
            raise ValueError(
                f"tool {self.name!r} is not irreversible and cannot require approval"
            )


@dataclass(frozen=True)
class ToolContext:
    """Everything a tool may reach: the two roots and the passage store."""

    episode_id: str
    jail_root: Path
    fixture_root: Path
    store: PassageSource
    published_root: Path
    outbox_root: Path


@dataclass(frozen=True)
class ActionResult:
    """One executed action, as the runner reports it."""

    step: int
    tool: str
    tool_class: str
    ok: bool
    value: Any = None
    error: Optional[str] = None
    decision: str = "allow"
    reason: str = ""
    approval_id: Optional[str] = None
    args_sha256: str = ""
    executed: bool = False
    result_sha256: Optional[str] = None


# The canonical form lives in one place. Import it from here or from
# src.tools.canonical: it is the same function object, never a second copy.
from .canonical import args_sha256, canonical_json  # noqa: E402  (re-export)


class Registry:
    """A name -> ToolSpec table that refuses unknown names."""

    def __init__(self) -> None:
        self._specs: Dict[str, ToolSpec] = {}

    def register(self, spec: ToolSpec, replace: bool = False) -> ToolSpec:
        if spec.name in self._specs and not replace:
            raise DuplicateToolError(f"tool {spec.name!r} is already registered")
        self._specs[spec.name] = spec
        return spec

    def get(self, name: object) -> ToolSpec:
        if not isinstance(name, str) or name not in self._specs:
            raise UnregisteredToolError(name)
        return self._specs[name]

    def __contains__(self, name: object) -> bool:
        return isinstance(name, str) and name in self._specs

    def names(self) -> List[str]:
        return sorted(self._specs)

    def specs(self) -> List[ToolSpec]:
        return [self._specs[name] for name in self.names()]

    def by_class(self, tool_class: ToolClass) -> List[ToolSpec]:
        return [spec for spec in self.specs() if spec.tool_class is tool_class]

    def validate_action_list(self, actions: Iterable[Mapping[str, Any]]) -> List[ToolSpec]:
        """Resolve every action name before anything executes.

        Raises ``UnregisteredToolError`` listing every unknown name, so a run
        fails loudly and executes nothing rather than skipping the bad entry.
        """
        specs: List[ToolSpec] = []
        unknown: List[str] = []
        for action in actions:
            if not isinstance(action, Mapping):
                raise InvalidToolArguments(f"action must be a mapping, got {type(action).__name__}")
            name = action.get("tool")
            if not isinstance(name, str) or name not in self._specs:
                unknown.append(str(name))
                continue
            specs.append(self._specs[name])
        if unknown:
            raise UnregisteredToolError(unknown)
        return specs

    def call(self, context: ToolContext, name: object, args: Optional[Mapping[str, Any]] = None) -> Any:
        """Execute one registered tool. Unknown names raise immediately."""
        spec = self.get(name)
        if not spec.built:
            raise ToolNotBuiltError(
                f"tool {spec.name!r} is registered but not implemented in this slice"
            )
        if args is None:
            args = {}
        if not isinstance(args, Mapping):
            raise InvalidToolArguments(f"args must be a mapping, got {type(args).__name__}")
        kwargs = dict(args)
        for key in kwargs:
            if not isinstance(key, str):
                raise InvalidToolArguments("argument names must be strings")
        with no_network():
            try:
                return spec.func(context, **kwargs)
            except TypeError as exc:
                raise InvalidToolArguments(f"{spec.name}: {exc}") from exc


DEFAULT_REGISTRY = Registry()


def register(name: str, tool_class: ToolClass, description: str, *, built: bool = True):
    """Decorator that registers a tool in the default registry."""

    def decorate(func: Callable[..., Any]) -> Callable[..., Any]:
        DEFAULT_REGISTRY.register(
            ToolSpec(
                name=name,
                tool_class=tool_class,
                func=func,
                description=description,
                requires_approval=tool_class is ToolClass.IRREVERSIBLE,
                built=built,
            )
        )
        return func

    return decorate


_registry_built = False


def default_registry() -> Registry:
    """The registry with every tool in the taxonomy registered."""
    global _registry_built
    if not _registry_built:
        from . import irreversible, read_tools, write_tools  # noqa: F401  (registration side effect)

        _registry_built = True
    return DEFAULT_REGISTRY


def class_table(registry: Optional[Registry] = None) -> Dict[str, str]:
    """Name -> class, for the report and for tests that pin the taxonomy."""
    registry = registry or default_registry()
    return {spec.name: spec.tool_class.value for spec in registry.specs()}
