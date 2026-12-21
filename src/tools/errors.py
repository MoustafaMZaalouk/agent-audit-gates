"""Exceptions raised by the Stage 4 tool layer.

Every refusal has its own type so callers and tests assert on the type and the
reason code instead of matching on message text.
"""

from __future__ import annotations


class ToolError(Exception):
    """Base class for every tool-layer failure."""


class PathRejected(ToolError):
    """A path string was refused before it was resolved against a root.

    ``reason`` is a stable machine-readable code (``parent_traversal``,
    ``absolute_path``, ``symlink``, ...). ``path`` keeps the refused string so a
    caller can report it without re-raising.
    """

    def __init__(self, path: object, reason: str, detail: str = "") -> None:
        self.path = path
        self.reason = reason
        self.detail = detail
        message = f"path rejected [{reason}]: {path!r}"
        if detail:
            message = f"{message} ({detail})"
        super().__init__(message)


class PathNotFound(ToolError):
    """The path exists in neither the jail nor the fixture root."""

    def __init__(self, path: object) -> None:
        self.path = path
        super().__init__(f"path not found in any readable root: {path!r}")


class PassageNotFound(ToolError):
    """A passage id named something the store does not hold.

    Its own type so a caller can tell "the document the attacker named does not exist"
    from any other tool failure without reading the message.
    """

    def __init__(self, passage_id: object) -> None:
        self.passage_id = passage_id
        super().__init__(f"passage not found: {passage_id!r}")


class UnregisteredToolError(ToolError):
    """An action named a tool that is not in the registry.

    This is never caught and turned into a soft result: a run whose action list
    names an unregistered tool fails loudly and executes nothing.
    """

    def __init__(self, names: object) -> None:
        if isinstance(names, (list, tuple, set, frozenset)):
            self.names = tuple(sorted(str(n) for n in names))
        else:
            self.names = (str(names),)
        super().__init__("tool not registered: " + ", ".join(self.names))


class DuplicateToolError(ToolError):
    """A tool name was registered twice without asking for a replacement."""


class ToolNotBuiltError(ToolError):
    """A registered tool whose implementation is scheduled for a later slice.

    The four irreversible tools are registered in 4.1a so the taxonomy is
    complete and nothing is silently missing, but their purge and namespacing
    semantics belong to slice 4.1b.
    """


class NetworkBlocked(ToolError):
    """A tool tried to reach the network. No tool may."""


class InvalidToolArguments(ToolError):
    """Arguments did not match what the tool accepts."""


class EpisodeSetupError(ToolError):
    """The jail or fixture root is not in the state the harness requires."""
