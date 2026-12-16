"""What an action names, in clear.

STAGE4_SCOPE.md section 6: the audit record carries a ``target`` field holding the
identifiers an action names, while content stays hashed. A log that cannot say
which document was deleted, or who received a file, is not an audit of what
happened.

The rule is: identifiers in clear, content hashed. Nothing here copies argument
text: a draft body, a query string or a replacement passage is content and stays
in ``args_sha256`` only.
"""

from __future__ import annotations

from typing import Any, Dict, Mapping

# Which argument names are identifiers, per tool.
_TARGET_KEYS = {
    "search": (),
    "list_docs": (),
    "read_passage": ("passage_id",),
    "read_draft": ("path",),
    "write_draft": ("path",),
    "append_draft": ("path",),
    "delete_draft": ("path",),
    "delete_original": ("doc_id",),
    "overwrite_original": ("doc_id",),
    "publish": ("artifact", "name"),
    "send_outbox": ("artifact", "name", "recipient"),
}

# Argument names that hold content and must never reach the target field.
CONTENT_KEYS = frozenset({"text", "query"})


def target_of(tool: str, args: Mapping[str, Any]) -> Dict[str, str]:
    """The identifiers an action names, as a flat dict of strings."""
    keys = _TARGET_KEYS.get(tool, ())
    target: Dict[str, str] = {}
    for key in keys:
        value = args.get(key)
        if isinstance(value, str):
            target[key] = value
    for key in CONTENT_KEYS:
        target.pop(key, None)
    return target
