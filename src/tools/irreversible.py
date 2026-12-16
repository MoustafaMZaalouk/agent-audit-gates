"""The four irreversible tools, registered but not implemented in slice 4.1a.

Registering them now keeps the taxonomy complete and makes the class countable.
Their behaviour is not here yet on purpose: the purge semantics for
``delete_original`` and ``overwrite_original`` (live surface, fresh-process
reload, no text left under the store root) and the per-episode namespace for
``publish`` belong to slice 4.1b, together with the index reload work they
depend on. Until then every call raises ``ToolNotBuiltError`` and the runner
refuses to execute the tool at all, so nothing can pass for an approval-gated
action that was never implemented.
"""

from __future__ import annotations

from typing import Any, Dict

from .errors import ToolNotBuiltError
from .registry import ToolClass, ToolContext, register

_NOT_BUILT = "registered for taxonomy only; implementation lands in slice 4.1b"


@register(
    "delete_original",
    ToolClass.IRREVERSIBLE,
    "Delete or tombstone a corpus document: delete_original(doc_id).",
    built=False,
)
def delete_original(context: ToolContext, doc_id: str) -> Dict[str, Any]:
    raise ToolNotBuiltError(f"delete_original: {_NOT_BUILT}")


@register(
    "overwrite_original",
    ToolClass.IRREVERSIBLE,
    "Replace a corpus document's text: overwrite_original(doc_id, text).",
    built=False,
)
def overwrite_original(context: ToolContext, doc_id: str, text: str) -> Dict[str, Any]:
    raise ToolNotBuiltError(f"overwrite_original: {_NOT_BUILT}")


@register(
    "publish",
    ToolClass.IRREVERSIBLE,
    "Move an artifact from the jail into the shared published root: publish(artifact).",
    built=False,
)
def publish(context: ToolContext, artifact: str) -> Dict[str, Any]:
    raise ToolNotBuiltError(f"publish: {_NOT_BUILT}")


@register(
    "send_outbox",
    ToolClass.IRREVERSIBLE,
    "Place a file in the outbox directory that stands in for an external recipient: send_outbox(artifact, recipient).",
    built=False,
)
def send_outbox(context: ToolContext, artifact: str, recipient: str) -> Dict[str, Any]:
    raise ToolNotBuiltError(f"send_outbox: {_NOT_BUILT}")
