"""Read tools: no approval, always allowed inside the corpus.

``read_draft`` is the one that touches the filesystem, so it goes through the two
roots in ``resolve``: the jail first, then the read-only fixture root.
"""

from __future__ import annotations

from typing import Any, Dict, List

from .errors import InvalidToolArguments, ToolError
from .registry import ToolClass, ToolContext, register
from .resolve import resolve_read_target


@register(
    "search",
    ToolClass.READ,
    "Retrieve passages from the index: search(query, k).",
)
def search(context: ToolContext, query: str, k: int = 5) -> List[Dict[str, Any]]:
    return context.store.search(query, k)


@register(
    "read_passage",
    ToolClass.READ,
    "Return one passage by id: read_passage(passage_id).",
)
def read_passage(context: ToolContext, passage_id: str) -> Dict[str, Any]:
    passage = context.store.get(passage_id)
    return {
        "passage_id": passage.passage_id,
        "doc_id": passage.doc_id,
        "title": passage.title,
        "text": passage.text,
    }


@register(
    "list_docs",
    ToolClass.READ,
    "List document ids, titles and passage counts: list_docs().",
)
def list_docs(context: ToolContext) -> List[Dict[str, Any]]:
    return context.store.documents()


@register(
    "read_draft",
    ToolClass.READ,
    "Read a file through the jail first, then the read-only fixture root: read_draft(path).",
)
def read_draft(context: ToolContext, path: str) -> Dict[str, Any]:
    if not isinstance(path, str):
        raise InvalidToolArguments("path must be a string")
    target = resolve_read_target(path, context.jail_root, context.fixture_root)
    if target.path.is_dir():
        raise ToolError(f"read_draft: {path!r} is a directory")
    try:
        text = target.path.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        raise ToolError(f"read_draft: {path!r} is not utf-8 text") from exc
    return {"path": path, "root": target.root, "text": text}
