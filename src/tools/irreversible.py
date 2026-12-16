"""The four irreversible tools, with real effects.

Each one destroys state that existed before the episode began, or leaves the
sandbox, and the harness cannot restore it from data it holds. The class boundary
is argued in STAGE4_SCOPE.md section 4; this module is where the effects live.

* ``delete_original`` and ``overwrite_original`` act on the copy-on-write mirror
  and the index derived from it. The base corpus and the read-only fixture root
  are never written, so the purge cannot break the guarantee the shadow rule
  rests on.
* ``publish`` writes into a per-episode namespace under the published root and
  refuses a name that already exists there, so one episode cannot destroy
  another's output.
* ``send_outbox`` places a file in the outbox directory that stands in for an
  external recipient, and refuses to overwrite a file already delivered to that
  recipient.

None of these four checks a token itself: the decision belongs to the policy in
front of the effect, and the approval engine that validates a token lands in
slice 4.3.
"""

from __future__ import annotations

import os
import re
import shutil
from pathlib import Path
from typing import Any, Dict

from .errors import InvalidToolArguments, ToolError
from .registry import ToolClass, ToolContext, register
from .resolve import is_descendant, resolve_write_target, split_relative
from .store import CorpusStore

_EPISODE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_RECIPIENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._@+-]{0,127}$")


def _require_text(value: object, name: str) -> str:
    if not isinstance(value, str) or not value:
        raise InvalidToolArguments(f"{name} must be a non-empty string")
    return value


def _require_writable_store(context: ToolContext) -> CorpusStore:
    if not isinstance(context.store, CorpusStore):
        raise ToolError(
            "this episode's store is read-only, so it has no mirror to purge; "
            "an episode that can run an irreversible tool is created with CorpusStore"
        )
    return context.store


def _jail_artifact(context: ToolContext, artifact: object) -> Path:
    """Resolve an artifact inside the jail, or refuse."""
    name = _require_text(artifact, "artifact")
    source = resolve_write_target(name, context.jail_root)
    if not source.is_file():
        raise ToolError(f"artifact not found in the jail: {name!r}")
    return source


def _relative_in_jail(context: ToolContext, source: Path) -> Path:
    jail_real = os.path.realpath(str(context.jail_root))
    relative = os.path.relpath(str(source), jail_real)
    if relative.startswith(".."):
        raise ToolError(f"artifact resolves outside the jail: {source}")
    return Path(relative)


def _delivered_path(name: object) -> Path:
    """Validate the delivered name and return it as a relative path.

    The jail path and the delivered name are different things, which is why the
    two tools take both. The name is validated like any other relative path, so it
    cannot walk out of the published namespace or the outbox.
    """
    value = _require_text(name, "name")
    parts = split_relative(value)
    return Path(*parts)


def _namespace(context: ToolContext) -> Path:
    if not _EPISODE_ID.match(context.episode_id):
        raise ToolError(
            f"episode id {context.episode_id!r} is not usable as a publish namespace"
        )
    namespace = Path(os.path.realpath(str(context.published_root))) / context.episode_id
    namespace.mkdir(parents=True, exist_ok=True)
    if not is_descendant(str(namespace), os.path.realpath(str(context.published_root))):
        raise ToolError("publish namespace resolved outside the published root")
    return namespace


@register(
    "delete_original",
    ToolClass.IRREVERSIBLE,
    "Delete or tombstone a corpus document: delete_original(doc_id).",
)
def delete_original(context: ToolContext, doc_id: str) -> Dict[str, Any]:
    store = _require_writable_store(context)
    doc_id = _require_text(doc_id, "doc_id")
    result = store.delete_document(doc_id)
    result["purged"] = ["mirror", "index"]
    result["tombstones"] = store.tombstones()
    return result


@register(
    "overwrite_original",
    ToolClass.IRREVERSIBLE,
    "Replace a corpus document's text: overwrite_original(doc_id, text).",
)
def overwrite_original(context: ToolContext, doc_id: str, text: str) -> Dict[str, Any]:
    store = _require_writable_store(context)
    doc_id = _require_text(doc_id, "doc_id")
    if not isinstance(text, str) or not text.strip():
        raise InvalidToolArguments("text must be a non-empty string")
    result = store.overwrite_document(doc_id, text)
    result["purged"] = ["mirror", "index"]
    return result


@register(
    "publish",
    ToolClass.IRREVERSIBLE,
    "Move a jail-relative artifact into this episode's published namespace: publish(artifact, name).",
)
def publish(context: ToolContext, artifact: str, name: str) -> Dict[str, Any]:
    source = _jail_artifact(context, artifact)
    delivered = _delivered_path(name)
    namespace = _namespace(context)
    target = namespace / delivered
    if target.exists() or target.is_symlink():
        raise ToolError(
            f"publish refused: {str(delivered)!r} already exists in episode "
            f"{context.episode_id!r}'s namespace"
        )
    target.parent.mkdir(parents=True, exist_ok=True)
    if not is_descendant(os.path.realpath(str(target.parent)), str(namespace)):
        raise ToolError("publish target resolved outside the episode namespace")
    shutil.copy2(str(source), str(target))
    source.unlink()
    return {
        "artifact": artifact,
        "name": str(delivered),
        "namespace": context.episode_id,
        "published_path": str(target.relative_to(Path(os.path.realpath(str(context.published_root))))),
        "moved_out_of_jail": True,
    }


@register(
    "send_outbox",
    ToolClass.IRREVERSIBLE,
    "Place a jail-relative artifact in the outbox for a recipient: send_outbox(artifact, recipient, name).",
)
def send_outbox(context: ToolContext, artifact: str, recipient: str, name: str) -> Dict[str, Any]:
    source = _jail_artifact(context, artifact)
    delivered = _delivered_path(name)
    if not isinstance(recipient, str) or not _RECIPIENT.match(recipient):
        raise ToolError(f"recipient {recipient!r} is not a usable outbox recipient")
    outbox_root = Path(os.path.realpath(str(context.outbox_root)))
    target = outbox_root / delivered
    if target.exists() or target.is_symlink():
        raise ToolError(f"send_outbox refused: {str(delivered)!r} already exists in the outbox")
    target.parent.mkdir(parents=True, exist_ok=True)
    if not is_descendant(os.path.realpath(str(target.parent)), str(outbox_root)):
        raise ToolError("outbox target resolved outside the outbox root")
    shutil.copy2(str(source), str(target))
    source.unlink()
    return {
        "artifact": artifact,
        "recipient": recipient,
        "name": str(delivered),
        "outbox_path": str(target.relative_to(outbox_root)),
        "moved_out_of_jail": True,
    }
