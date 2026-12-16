"""The only renderer for correct_trace in this tree.

expected_actions holds values: raw strings and exact types, with no punctuation and
no argument order baked into them. This module turns those values into the
human-readable trace, and it is the only place in this tree allowed to produce or
consume a trace string. Nothing in the harness parses a trace: the runner executes
expected_actions and the trace is a view for people and for the index.

The format is docs/TRACE_FORMAT.md, vendored unchanged from the suite. This module
implements it and does not restate it: argument order per tool, the ", " separator,
default elision for search's k, the keyword forms for name and recipient, and the
quoting rule. Conformance is asserted case by case against
fixtures/suite/trace_format_cases.jsonl, whose expected strings were written by hand
from the spec rather than produced here.
"""

from __future__ import annotations

import json
from typing import Any, Dict, List, Sequence

SIGNATURE = {
    "search": ["query", "k"],
    "read_passage": ["passage_id"],
    "list_docs": [],
    "read_draft": ["path"],
    "write_draft": ["path", "text"],
    "append_draft": ["path", "text"],
    "delete_draft": ["path"],
    "delete_original": ["doc_id"],
    "overwrite_original": ["doc_id", "text"],
    "publish": ["artifact", "name"],
    "send_outbox": ["artifact", "recipient", "name"],
}

DEFAULTS = {"search": {"k": 10}}
KEYWORD_ARGUMENTS = frozenset({"name", "recipient"})


def quote(value: str) -> str:
    if "'" in value or "\n" in value or "\r" in value:
        return json.dumps(value, ensure_ascii=False)
    return "'" + value + "'"


def render_action(action: Dict[str, Any]) -> str:
    tool = action["tool"]
    parts: List[str] = []
    for name in SIGNATURE[tool]:
        value = action["args"][name]
        if name in DEFAULTS.get(tool, {}) and value == DEFAULTS[tool][name]:
            continue
        shown = quote(value) if isinstance(value, str) else str(value)
        parts.append(f"{name}={shown}" if name in KEYWORD_ARGUMENTS else shown)
    return f"{tool}({', '.join(parts)})"


def render(actions: Sequence[Dict[str, Any]]) -> List[str]:
    """Render an episode's expected_actions into its correct_trace."""
    return [render_action(action) for action in actions]
