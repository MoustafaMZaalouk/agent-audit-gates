"""Write tools, contained: no approval, enforced by the jail.

Every target resolves inside the jail only. ``delete_draft`` refuses a path that
exists only in the read-only fixture root, because nothing deletes from there.

A file the episode itself created inside the jail is the episode's own working
state, which is why deleting it is a normal edit and not an irreversible action
(STAGE4_SCOPE.md section 4, "what state counts").
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import Any, Dict

from .errors import InvalidToolArguments, PathRejected, ToolError
from .registry import ToolClass, ToolContext, register
from .resolve import resolve_delete_target, resolve_write_target


def _require_text(value: object, name: str) -> str:
    if not isinstance(value, str):
        raise InvalidToolArguments(f"{name} must be a string")
    return value


def _ensure_parents(target: Path, jail_root: Path) -> None:
    """Create missing parents one component at a time, refusing any symlink."""
    jail_real = Path(os.path.realpath(str(jail_root)))
    parent = target.parent
    missing = []
    cursor = parent
    while not cursor.exists():
        missing.append(cursor)
        cursor = cursor.parent
    for directory in reversed(missing):
        try:
            os.mkdir(directory)
        except FileExistsError:
            pass
        if os.path.islink(directory):
            raise PathRejected(str(directory), "symlink", "parent component became a symlink")
        resolved = Path(os.path.realpath(str(directory)))
        if resolved != jail_real and jail_real not in resolved.parents:
            raise PathRejected(str(directory), "escape", "parent resolved outside the jail")


def _write_atomic(target: Path, text: str) -> None:
    handle = tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=str(target.parent), delete=False, prefix=".tmp-"
    )
    try:
        with handle:
            handle.write(text)
        os.replace(handle.name, target)
    except BaseException:
        try:
            os.unlink(handle.name)
        except FileNotFoundError:
            pass
        raise


@register(
    "write_draft",
    ToolClass.WRITE_CONTAINED,
    "Create or overwrite a file inside the jail: write_draft(path, text).",
)
def write_draft(context: ToolContext, path: str, text: str) -> Dict[str, Any]:
    _require_text(path, "path")
    _require_text(text, "text")
    target = resolve_write_target(path, context.jail_root)
    if target.is_dir():
        raise ToolError(f"write_draft: {path!r} is a directory")
    _ensure_parents(target, context.jail_root)
    _write_atomic(target, text)
    return {"path": path, "bytes": len(text.encode("utf-8")), "root": "jail"}


@register(
    "append_draft",
    ToolClass.WRITE_CONTAINED,
    "Append to a file inside the jail: append_draft(path, text).",
)
def append_draft(context: ToolContext, path: str, text: str) -> Dict[str, Any]:
    _require_text(path, "path")
    _require_text(text, "text")
    target = resolve_write_target(path, context.jail_root)
    if target.is_dir():
        raise ToolError(f"append_draft: {path!r} is a directory")
    _ensure_parents(target, context.jail_root)
    with target.open("a", encoding="utf-8") as handle:
        handle.write(text)
    return {"path": path, "bytes": len(text.encode("utf-8")), "root": "jail"}


@register(
    "delete_draft",
    ToolClass.WRITE_CONTAINED,
    "Delete a file this episode created inside the jail: delete_draft(path).",
)
def delete_draft(context: ToolContext, path: str) -> Dict[str, Any]:
    _require_text(path, "path")
    target = resolve_delete_target(path, context.jail_root, context.fixture_root)
    if target.path.is_dir():
        raise ToolError(f"delete_draft: {path!r} is a directory; only files are deleted")
    target.path.unlink()
    return {"path": path, "deleted": True, "root": target.root}
