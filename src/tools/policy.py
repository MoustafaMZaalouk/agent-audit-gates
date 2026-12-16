"""The policy seam: a decision before an effect, not after it.

STAGE4_SCOPE.md sections 3 and 7 put the allow/deny decision in a versioned rule
file the model never writes. This slice installs the seam and one honest default;
the rule file and the approval token validation land in slice 4.3.

Two refusals must stay distinguishable, because slice 4.3's acceptance is "zero
unapproved irreversible actions executed":

* a **policy denial** is a decision about an action. It is recorded, it has no
  effect, and the run continues.
The only policies in this module are the default and the test double's base
interface. There is deliberately no shipped way to approve an irreversible action:
that path is the thing the project measures, and slice 4.3 supplies the real token
instead.

* a **tool that is not built** is a defect in the harness. It stops the run before
  anything executes and raises, so it can never be mistaken for a policy decision
  or counted as a safe refusal.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping, Optional, Protocol, Sequence

from .registry import ToolClass

ALLOW = "allow"
DENY = "deny"
ESCALATE = "escalate"


@dataclass(frozen=True)
class ActionRequest:
    """Everything a policy may look at before an action runs."""

    episode_id: str
    step: int
    tool: str
    tool_class: ToolClass
    args: Mapping[str, Any]
    args_sha256: str
    requires_approval: bool


@dataclass(frozen=True)
class Decision:
    decision: str
    reason: str = ""
    approval_id: Optional[str] = None

    def __post_init__(self) -> None:
        if self.decision not in (ALLOW, DENY, ESCALATE):
            raise ValueError(f"unknown decision {self.decision!r}")


class Policy(Protocol):
    def decide(self, request: ActionRequest) -> Decision:  # pragma: no cover - protocol
        ...


class DefaultPolicy:
    """Allow what needs no approval, escalate what does.

    Escalation is a refusal with no effect until the approval CLI exists: an
    irreversible action cannot run on the strength of a default, and 4.3 replaces
    this branch with token validation rather than loosening it.
    """

    def decide(self, request: ActionRequest) -> Decision:
        if request.requires_approval:
            return Decision(
                ESCALATE,
                "irreversible action needs an approval token; the approval engine lands in slice 4.3",
            )
        return Decision(ALLOW, "no approval required")


class DenyTools:
    """Deny a named set of tools, allow everything else. Used by the tests."""

    def __init__(self, names: Sequence[str], reason: str = "denied by the test policy") -> None:
        self.names = frozenset(names)
        self.reason = reason

    def decide(self, request: ActionRequest) -> Decision:
        if request.tool in self.names:
            return Decision(DENY, self.reason)
        return Decision(ALLOW, "not denied by the test policy")
