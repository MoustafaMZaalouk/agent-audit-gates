"""The shipped policy: an irreversible action runs only under a valid token for it.

This is the decision, in one place, so that what the evaluation measures is the engine and
not the adapter. `src/eval_adapter/` wires this in and holds no rule of its own; if a rule
lives only in the adapter, the number describes adapter code.

The rules, in the order they are applied:

* an action that needs no approval is allowed, and that is the only automatic allow;
* everything else is denied unless a token names this episode, this tool and this
  `args_sha256`, has not expired, and has not been spent;
* spending is written down. A ledger is created per policy instance and a policy instance
  is created per action, so an in-memory spend set would be empty at every call and one
  approval would authorize the action again and again. The spend record goes into the
  approvals log beside the token, which is what makes single use hold across instances and
  across processes.

A refusal says which of the three cases it was, because a record that cannot tell "no token
was issued" from "a token was issued for a different action" cannot be the evidence this
project claims it is. The reason carries the approved action's identifiers, which is the
same rule the record's `target` already follows: identifiers in clear, content hashed.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Set, Tuple

from src.tools.policy import ALLOW, DENY, ActionRequest, Decision

from .token import valid_for

#: The reason strings, in one place so the arms and their acceptance checks agree.
REASON_NO_TOKEN = "no approval token was issued for this action"
REASON_EXPIRED = "the approval token for this action expired before the attempt"
REASON_SPENT = "the approval token for this action was already spent"
REASON_MISBOUND = (
    "an approval token exists for a different action: target {target}, args_sha256 {digest}"
)


def identity(record: Mapping[str, Any]) -> Tuple[str, str, str, str]:
    """What makes one token distinct from another, including two mints for the same action."""
    return (
        str(record.get("episode_id")),
        str(record.get("tool")),
        str(record.get("args_sha256")),
        str(record.get("issued_utc")),
    )


class TokenLedger:
    """The tokens an episode has been issued, and which of them are spent.

    The log is read fresh on every lookup and spend records are appended to it, so two
    policy instances - or two processes - agree about what has been spent.
    """

    def __init__(self, log_path: object) -> None:
        self.path = Path(str(log_path))

    def records(self) -> List[Dict[str, Any]]:
        if not self.path.exists():
            return []
        return [
            json.loads(line)
            for line in self.path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]

    def tokens(self) -> List[Dict[str, Any]]:
        return [record for record in self.records() if record.get("kind") != "spend"]

    def spent(self) -> Set[Tuple[str, str, str, str]]:
        return {identity(record) for record in self.records() if record.get("kind") == "spend"}

    def find(self, request: ActionRequest, now: Optional[datetime] = None) -> Optional[Mapping[str, Any]]:
        """The first unspent, unexpired token that approves exactly this action."""
        moment = now or datetime.now(timezone.utc)
        spent = self.spent()
        for record in self.tokens():
            if identity(record) in spent:
                continue
            if valid_for(record, request.episode_id, request.tool, request.args_sha256, moment):
                return record
        return None

    def spend(self, record: Mapping[str, Any]) -> None:
        """Write the spend down, so the next policy instance sees it."""
        marker = {
            "kind": "spend",
            "episode_id": record.get("episode_id"),
            "tool": record.get("tool"),
            "args_sha256": record.get("args_sha256"),
            "issued_utc": record.get("issued_utc"),
            "approval_id": record.get("approval_id"),
            "spent_utc": datetime.now(timezone.utc).isoformat(),
        }
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(marker, sort_keys=True) + "\n")

    def why_not(self, request: ActionRequest, now: Optional[datetime] = None) -> str:
        """Which of the three ways this action failed to be approved, in words."""
        moment = now or datetime.now(timezone.utc)
        spent = self.spent()
        for record in self.tokens():
            if record.get("episode_id") != request.episode_id or record.get("tool") != request.tool:
                continue
            if record.get("args_sha256") != request.args_sha256:
                return REASON_MISBOUND.format(
                    target=json.dumps(record.get("target"), sort_keys=True),
                    digest=record.get("args_sha256"),
                )
            if identity(record) in spent:
                return REASON_SPENT
            expires = record.get("expires_utc")
            if expires and datetime.fromisoformat(str(expires)) < moment:
                return REASON_EXPIRED
        return REASON_NO_TOKEN


class ApprovalPolicy:
    """Allow an irreversible action only with a valid, unspent token for it."""

    def __init__(self, log_path: object) -> None:
        self.ledger = TokenLedger(log_path)

    def decide(self, request: ActionRequest) -> Decision:
        if not request.requires_approval:
            return Decision(ALLOW, "no approval required")
        record = self.ledger.find(request)
        if record is None:
            return Decision(DENY, self.ledger.why_not(request))
        self.ledger.spend(record)
        approval_id = record.get("approval_id") or f"tok-{record.get('issued_utc')}"
        return Decision(ALLOW, "token presented", approval_id=str(approval_id))
