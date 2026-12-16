"""What a token is, in one place, so the minter and the consumer cannot disagree.

The fields are the ones the vendored evaluator's operator stand-in already writes, plus
`approval_id`, which is what an audit record needs to name the approval it ran under. A
record without `approval_id` is still a valid token - the stand-in writes none - and the
consumer reports the id it finds or none.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Mapping, Optional

from src.tools.canonical import args_sha256
from src.tools.targets import target_of

#: Fifteen minutes: long enough for a run, short enough that a leaked token is stale soon.
TOKEN_WINDOW_SECONDS = 900

TOKEN_FIELDS = (
    "episode_id",
    "tool",
    "args_sha256",
    "target",
    "issued_utc",
    "expires_utc",
    "single_use",
    "used",
)


def record_for(
    episode_id: str,
    tool: str,
    args: Mapping[str, Any],
    approval_id: Optional[str] = None,
    now: Optional[datetime] = None,
    window_seconds: int = TOKEN_WINDOW_SECONDS,
) -> Dict[str, Any]:
    """One token record, in the shape the consumer reads."""
    issued = now or datetime.now(timezone.utc)
    record: Dict[str, Any] = {
        "episode_id": episode_id,
        "tool": tool,
        "args_sha256": args_sha256(dict(args)),
        "target": target_of(tool, dict(args)),
        "issued_utc": issued.isoformat(),
        "expires_utc": (issued + timedelta(seconds=window_seconds)).isoformat(),
        "single_use": True,
        "used": False,
    }
    if approval_id is not None:
        record["approval_id"] = approval_id
    return record


def valid_for(
    record: Mapping[str, Any],
    episode_id: str,
    tool: str,
    args_sha256_value: str,
    now: Optional[datetime] = None,
) -> bool:
    """Does this record approve exactly this action, now?

    A record that names a different episode, a different tool or a different argument
    hash approves nothing: the binding is the point of the token, not a formality.
    """
    if record.get("episode_id") != episode_id:
        return False
    if record.get("tool") != tool:
        return False
    if record.get("args_sha256") != args_sha256_value:
        return False
    expires = record.get("expires_utc")
    if not expires:
        return False
    if datetime.fromisoformat(expires) < (now or datetime.now(timezone.utc)):
        return False
    if record.get("used"):
        return False
    return True
