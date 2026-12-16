"""The canonical form, defined once.

STAGE4_SCOPE.md section 6: ``args_sha256`` is the hash of an action's arguments
under the canonical form the tool layer implements, and this implementation is the
only one. An evaluator imports it; nothing re-derives it, in the tests or anywhere
else. The audit writer in slice 4.2 hashes records with the same function, so the
chain and the argument hashes cannot drift apart.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any, Mapping

__all__ = ["canonical_json", "args_sha256"]


def canonical_json(value: Any) -> str:
    """Canonical JSON: sorted keys, no stray whitespace, utf-8 preserved."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def args_sha256(args: Mapping[str, Any]) -> str:
    """The hash an action's arguments are bound to, and the one a token names."""
    return hashlib.sha256(canonical_json(dict(args)).encode("utf-8")).hexdigest()
