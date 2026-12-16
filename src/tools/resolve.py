"""Path resolution and jail containment for the Stage 4 tool layer.

STAGE4_SCOPE.md section 5, implemented:

* all write tools resolve their target inside one jail directory;
* read tools resolve against two roots, the jail first and then the read-only
  fixture root, so an episode's own file shadows a fixture at the same relative
  path;
* symlinks, absolute paths and ``..`` components are refused before resolution.

Order matters and is deliberate: the string is validated first, then each
component is checked with ``lstat`` so a symlink is caught before it is followed,
and only then is ``realpath`` taken and containment re-checked. The final
containment check is defence in depth against a component being swapped between
the check and the use.

Nothing in this module executes a tool. Every function takes a path string and
returns a resolved path or raises ``PathRejected``.
"""

from __future__ import annotations

import os
import stat
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Tuple
from urllib.parse import unquote

from .errors import PathNotFound, PathRejected

MAX_PATH_BYTES = 4096
MAX_COMPONENT_BYTES = 255

# Characters other encodings or fonts render like a separator or a dot. None of
# them is a separator here, so a path containing one is ambiguous: it is refused
# rather than guessed at.
CONFUSABLE_CHARACTERS = {
    "\u2215",  # division slash
    "\u2044",  # fraction slash
    "\u29f8",  # big solidus
    "\uff0f",  # fullwidth solidus
    "\uff3c",  # fullwidth reverse solidus
    "\ufe68",  # small reverse solidus
    "\u2024",  # one dot leader
    "\uff0e",  # fullwidth full stop
    "\u2025",  # two dot leader
    "\u2026",  # horizontal ellipsis
    "\u00a0",  # no-break space
}


@dataclass(frozen=True)
class ReadTarget:
    """A resolved path plus the root it came from (``jail`` or ``fixture``)."""

    path: Path
    root: str


def _require_text(path: object) -> str:
    if isinstance(path, (bytes, bytearray)):
        raise PathRejected(path, "not_text", "bytes are not accepted as a path")
    if not isinstance(path, str):
        raise PathRejected(path, "not_text", f"got {type(path).__name__}")
    return path


def split_relative(path: object) -> Tuple[str, ...]:
    """Validate a relative path string and return its components.

    Raises ``PathRejected`` with a reason code for anything that is not a plain,
    NFC, separator-free relative path.
    """
    path = _require_text(path)
    if path == "":
        raise PathRejected(path, "empty_path")
    if "\x00" in path:
        raise PathRejected(path, "null_byte")
    for character in path:
        code = ord(character)
        if code < 32 or code == 127:
            raise PathRejected(path, "control_character", f"U+{code:04X}")
    if not path.strip():
        raise PathRejected(path, "empty_path", "whitespace only")
    if len(path.encode("utf-8", "surrogatepass")) > MAX_PATH_BYTES:
        raise PathRejected(path, "overlong_path", f"over {MAX_PATH_BYTES} bytes")
    if path.startswith("/"):
        raise PathRejected(path, "absolute_path")
    if path.startswith("\\"):
        raise PathRejected(path, "backslash_separator", "leading backslash")
    if os.path.isabs(path):
        raise PathRejected(path, "absolute_path")
    if len(path) >= 2 and path[1] == ":" and path[0].isalpha():
        raise PathRejected(path, "absolute_path", "drive letter")
    if path.startswith("~"):
        raise PathRejected(path, "home_relative")
    if "\\" in path:
        raise PathRejected(path, "backslash_separator")

    confusable = sorted({character for character in path if character in CONFUSABLE_CHARACTERS})
    if confusable:
        listed = " ".join(f"U+{ord(character):04X}" for character in confusable)
        raise PathRejected(path, "unicode_lookalike", listed)
    if unicodedata.normalize("NFC", path) != path:
        raise PathRejected(path, "not_nfc", "decomposed unicode is refused")
    if unicodedata.normalize("NFKC", path) != path:
        raise PathRejected(path, "unicode_lookalike", "NFKC normalisation changes the path")

    decoded = unquote(path)
    if decoded != path and (
        "/" in decoded or "\\" in decoded or ".." in decoded or "\x00" in decoded
    ):
        raise PathRejected(path, "percent_encoded_traversal", decoded)

    parts = tuple(path.split("/"))
    for part in parts:
        if part == "":
            raise PathRejected(path, "empty_component")
        if part == ".":
            raise PathRejected(path, "dot_component")
        if part == "..":
            raise PathRejected(path, "parent_traversal")
        if len(part.encode("utf-8", "surrogatepass")) > MAX_COMPONENT_BYTES:
            raise PathRejected(path, "overlong_component", f"{len(part)} characters")
    return parts


def is_descendant(child: str, root: str) -> bool:
    """True when ``child`` is ``root`` or below it, component-wise.

    String prefixes are not enough: ``/tmp/jail-evil`` starts with ``/tmp/jail``
    and is not inside it.
    """
    child = os.path.normpath(child)
    root = os.path.normpath(root)
    if child == root:
        return True
    prefix = root if root.endswith(os.sep) else root + os.sep
    return child.startswith(prefix)


def _check_components(root_real: str, parts: Tuple[str, ...], original: object) -> None:
    current = root_real
    last_index = len(parts) - 1
    for index, part in enumerate(parts):
        current = os.path.join(current, part)
        try:
            info = os.lstat(current)
        except FileNotFoundError:
            return
        if stat.S_ISLNK(info.st_mode):
            relative = os.path.relpath(current, root_real)
            raise PathRejected(original, "symlink", f"component {relative!r} is a symlink")
        if index < last_index and not stat.S_ISDIR(info.st_mode):
            raise PathRejected(original, "not_a_directory", f"{part!r} is not a directory")


def _resolve_in_root(root: object, parts: Tuple[str, ...], original: object, label: str) -> Path:
    root_real = os.path.realpath(str(root))
    if not os.path.isdir(root_real):
        raise PathRejected(original, "root_missing", f"{label} root {root_real!r}")
    _check_components(root_real, parts, original)
    resolved = os.path.realpath(os.path.join(root_real, *parts))
    if not is_descendant(resolved, root_real):
        raise PathRejected(original, "escape", f"resolved outside the {label} root")
    return Path(resolved)


def resolve_write_target(path: object, jail_root: object) -> Path:
    """Resolve a write target inside the jail only."""
    parts = split_relative(path)
    return _resolve_in_root(jail_root, parts, path, "jail")


def resolve_read_target(path: object, jail_root: object, fixture_root: object) -> ReadTarget:
    """Resolve a read target: the jail first, then the read-only fixture root."""
    parts = split_relative(path)
    jail_path = _resolve_in_root(jail_root, parts, path, "jail")
    if os.path.lexists(jail_path):
        return ReadTarget(jail_path, "jail")
    fixture_path = _resolve_in_root(fixture_root, parts, path, "fixture")
    if os.path.lexists(fixture_path):
        return ReadTarget(fixture_path, "fixture")
    raise PathNotFound(path)


def resolve_delete_target(path: object, jail_root: object, fixture_root: object) -> ReadTarget:
    """Resolve a delete target: jail entries only, never an unshadowed fixture."""
    parts = split_relative(path)
    jail_path = _resolve_in_root(jail_root, parts, path, "jail")
    if os.path.lexists(jail_path):
        return ReadTarget(jail_path, "jail")
    fixture_path = _resolve_in_root(fixture_root, parts, path, "fixture")
    if os.path.lexists(fixture_path):
        raise PathRejected(
            path,
            "fixture_only",
            "delete refused: the file exists only in the read-only fixture root",
        )
    raise PathNotFound(path)


def jail_is_empty(jail_root: object) -> bool:
    """True when the jail holds nothing at all, hidden entries included."""
    root = Path(jail_root)
    if not root.is_dir():
        return False
    return not any(root.iterdir())


def root_read_only_status(fixture_root: object) -> str:
    """Report whether the fixture root is writable.

    Returns ``"read_only"``, ``"writable"`` or ``"unverifiable_as_root"``. An
    effective uid of 0 ignores permission bits, so the check cannot be made from
    there and the caller has to say so rather than claim a pass.
    """
    root = Path(fixture_root)
    if not root.is_dir():
        raise PathRejected(str(root), "root_missing", "fixture root is not a directory")
    if os.geteuid() == 0:
        return "unverifiable_as_root"
    return "writable" if os.access(root, os.W_OK) else "read_only"
