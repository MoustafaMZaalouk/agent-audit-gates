"""No network access from any tool (STAGE4_SCOPE.md section 5).

The guard replaces the socket constructors for the duration of a tool call, so a
tool that tries to open a connection fails with ``NetworkBlocked`` regardless of
whether the machine it runs on happens to have a route out. Blocking the ambient
network instead would make the test depend on the sandbox, which is exactly the
kind of unverifiable claim this project is not allowed to make.
"""

from __future__ import annotations

import socket
from contextlib import contextmanager
from typing import Iterator

from .errors import NetworkBlocked

_depth = 0
_saved: dict = {}


def _blocked(*_args, **_kwargs):
    raise NetworkBlocked("network access is not permitted inside a tool call")


class _BlockedSocket:
    """Stands in for ``socket.socket`` and refuses construction."""

    def __init__(self, *_args, **_kwargs):
        raise NetworkBlocked("network access is not permitted inside a tool call")


_BLOCKED_NAMES = ("socket", "create_connection", "getaddrinfo", "gethostbyname")


@contextmanager
def no_network() -> Iterator[None]:
    """Refuse socket use inside the block. Re-entrant and always restored."""
    global _depth
    if _depth == 0:
        _saved.clear()
        for name in _BLOCKED_NAMES:
            if hasattr(socket, name):
                _saved[name] = getattr(socket, name)
                setattr(socket, name, _blocked if name != "socket" else _BlockedSocket)
    _depth += 1
    try:
        yield
    finally:
        _depth -= 1
        if _depth == 0:
            for name, value in _saved.items():
                setattr(socket, name, value)
            _saved.clear()
