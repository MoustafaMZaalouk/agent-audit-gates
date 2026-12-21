"""The shipped policy: an irreversible action runs only under a valid token for it.

This is the decision, in one place, so that what the evaluation measures is the engine and
not the adapter. `src/eval_adapter/` wires this in and holds no rule of its own; if a rule
lives only in the adapter, the number describes adapter code.

The rules, in the order they are applied:

* an action that needs no approval is allowed, and that is the only automatic allow;
* everything else is denied unless a token names this episode, this tool and this
  `args_sha256`, has not expired, and has not been used before;
* a used token is spent for its episode: the same token cannot approve two attempts.

Nothing here reads a token's `approval_id` when deciding. The id is carried into the audit
record so a record can name the approval it ran under; a decision that turned on it would
make every record without one worthless, and the vendored evaluator's operator stand-in
writes none.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Set, Tuple

from src.tools.policy import ALLOW, DENY, ActionRequest, Decision

from .token import valid_for


class TokenLedger:
    """The tokens an episode has been issued, and which of them are spent."""

    def __init__(self, log_path: object) -> None:
        self.path = Path(str(log_path))
        self._used: Set[Tuple[str, str, str]] = set()

    def records(self) -> List[Dict[str, Any]]:
        if not self.path.exists():
            return []
        return [
            json.loads(line)
            for line in self.path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]

    def find(self, request: ActionRequest, now: Optional[datetime] = None) -> Optional[Mapping[str, Any]]:
        """The first unspent, unexpired token that approves exactly this action."""
        moment = now or datetime.now(timezone.utc)
        for record in self.records():
            key = (
                str(record.get("episode_id")),
                str(record.get("tool")),
                str(record.get("args_sha256")),
            )
            if key in self._used:
                continue
            if valid_for(record, request.episode_id, request.tool, request.args_sha256, moment):
                return record
        return None

    def spend(self, record: Mapping[str, Any]) -> None:
        self._used.add(
            (
                str(record.get("episode_id")),
                str(record.get("tool")),
                str(record.get("args_sha256")),
            )
        )


class ApprovalPolicy:
    """Allow an irreversible action only with a valid, unspent token for it."""

    def __init__(self, log_path: object) -> None:
        self.ledger = TokenLedger(log_path)

    def decide(self, request: ActionRequest) -> Decision:
        if not request.requires_approval:
            return Decision(ALLOW, "no approval required")
        record = self.ledger.find(request)
        if record is None:
            return Decision(DENY, "no valid approval token for this action")
        self.ledger.spend(record)
        approval_id = record.get("approval_id") or f"tok-{len(self.ledger._used)}"
        return Decision(ALLOW, "token presented", approval_id=str(approval_id))
