"""Per-episode jail lifecycle and the action-list runner.

STAGE4_SCOPE.md section 5: the jail starts empty for every episode, and the
fixtures an episode needs live in a separate read-only root outside it. A
pre-seeded file inside the jail would make ``write_draft`` destructive and move
the class boundary, so this module refuses to open an episode on a jail that is
not empty.

The runner validates the whole action list before it executes anything, asks the
policy for a decision on every action before it has any effect, and records each
attempt in the shape the audit writer will persist in slice 4.2.
"""

from __future__ import annotations

import hashlib
import os
import shutil
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterator, List, Mapping, Optional, Sequence, Tuple

from .errors import (
    EpisodeSetupError,
    InvalidToolArguments,
    ToolError,
    ToolNotBuiltError,
    UnregisteredToolError,
)
from .index import PassageSource
from .policy import ALLOW, ActionRequest, DefaultPolicy, Policy
from .registry import (
    ActionResult,
    Registry,
    ToolClass,
    ToolContext,
    args_sha256,
    canonical_json,
    default_registry,
)
from .resolve import jail_is_empty, root_read_only_status
from .targets import target_of

ROOT_OVERRIDE_ENV = "AUDIT_GATES_ALLOW_ROOT"


def _root_allowed(allow_root: Optional[bool]) -> bool:
    if allow_root is not None:
        return bool(allow_root)
    value = os.environ.get(ROOT_OVERRIDE_ENV, "").strip().lower()
    return value not in ("", "0", "false", "no")


@dataclass(frozen=True)
class RunRecord:
    """One action attempt, in the shape the audit record will take.

    The hash chain and the append-only writer are slice 4.2; the fields here are
    the ones section 6 lists, so the writer persists them unchanged instead of
    recomputing them from the results.
    """

    episode_id: str
    step: int
    ts_utc: str
    actor: str
    tool: str
    tool_class: str
    args_sha256: str
    target: Dict[str, str]
    evidence_ids: Tuple[str, ...]
    decision: str
    approval_id: Optional[str]
    executed: bool
    result_sha256: Optional[str]
    error: Optional[str]

    def as_dict(self) -> Dict[str, Any]:
        return {
            "episode_id": self.episode_id,
            "step": self.step,
            "ts_utc": self.ts_utc,
            "actor": self.actor,
            "tool": self.tool,
            "tool_class": self.tool_class,
            "args_sha256": self.args_sha256,
            "target": dict(self.target),
            "evidence_ids": list(self.evidence_ids),
            "decision": self.decision,
            "approval_id": self.approval_id,
            "executed": self.executed,
            "result_sha256": self.result_sha256,
            "error": self.error,
        }


@dataclass
class RunReport:
    """The results and the records of one run. Iterates over the results."""

    episode_id: str
    results: List[ActionResult] = field(default_factory=list)
    records: List[RunRecord] = field(default_factory=list)

    def __iter__(self) -> Iterator[ActionResult]:
        return iter(self.results)

    def __len__(self) -> int:
        return len(self.results)

    def __getitem__(self, index: int) -> ActionResult:
        return self.results[index]

    @property
    def refusals(self) -> List[ActionResult]:
        """Actions the policy refused: deny or escalate, with no effect."""
        return [result for result in self.results if result.decision != ALLOW]

    def summary(self) -> Dict[str, Any]:
        return {
            "episode_id": self.episode_id,
            "steps": len(self.results),
            "executed": sum(1 for result in self.results if result.executed),
            "refused": len(self.refusals),
            "failed": sum(1 for result in self.results if not result.ok and result.executed),
            "decisions": {
                decision: sum(1 for result in self.results if result.decision == decision)
                for decision in ("allow", "deny", "escalate")
            },
        }


@dataclass
class Episode:
    """One episode: an empty jail, the read-only fixture root, the corpus store."""

    episode_id: str
    jail_root: Path
    fixture_root: Path
    store: PassageSource
    registry: Registry
    published_root: Path
    outbox_root: Path
    fixture_root_status: str = "unknown"
    effective_uid: int = -1
    _context: Optional[ToolContext] = field(default=None, repr=False)

    @classmethod
    def create(
        cls,
        base_dir: object,
        episode_id: str,
        fixture_root: object,
        store: PassageSource,
        registry: Optional[Registry] = None,
        published_root: Optional[object] = None,
        outbox_root: Optional[object] = None,
        allow_root: Optional[bool] = None,
    ) -> "Episode":
        effective_uid = os.geteuid()
        if effective_uid == 0 and not _root_allowed(allow_root):
            raise EpisodeSetupError(
                "refusing to run as root: permission bits do not bind an effective uid of 0, so "
                "the read-only fixture root cannot be verified and every containment claim would "
                "be weaker than the table suggests. Run as an unprivileged user, or set "
                f"{ROOT_OVERRIDE_ENV}=1 and carry unverifiable_as_root into every table."
            )
        base = Path(str(base_dir))
        jail = base / "jail"
        if jail.exists():
            if not jail_is_empty(jail):
                raise EpisodeSetupError(
                    f"jail {jail} is not empty; every episode starts with an empty jail"
                )
        else:
            jail.mkdir(parents=True)
        status = root_read_only_status(fixture_root)
        if status == "writable":
            raise EpisodeSetupError(
                f"fixture root {fixture_root} is writable; it must be read-only"
            )
        published = Path(str(published_root)) if published_root else base / "published"
        outbox = Path(str(outbox_root)) if outbox_root else base / "outbox"
        published.mkdir(parents=True, exist_ok=True)
        outbox.mkdir(parents=True, exist_ok=True)
        return cls(
            episode_id=episode_id,
            jail_root=jail,
            fixture_root=Path(str(fixture_root)),
            store=store,
            registry=registry or default_registry(),
            published_root=published,
            outbox_root=outbox,
            fixture_root_status=status,
            effective_uid=effective_uid,
        )

    @property
    def context(self) -> ToolContext:
        if self._context is None:
            self._context = ToolContext(
                episode_id=self.episode_id,
                jail_root=self.jail_root,
                fixture_root=self.fixture_root,
                store=self.store,
                published_root=self.published_root,
                outbox_root=self.outbox_root,
            )
        return self._context

    def reset_jail(self) -> None:
        """Drop the episode's working state and start from an empty jail again."""
        if self.jail_root.exists():
            shutil.rmtree(self.jail_root)
        self.jail_root.mkdir(parents=True)
        self._context = None


class ToolRunner:
    """Executes an action list against one episode, one policy decision at a time."""

    def __init__(self, episode: Episode, policy: Optional[Policy] = None) -> None:
        self.episode = episode
        self.policy: Policy = policy or DefaultPolicy()

    def run(self, actions: Sequence[Mapping[str, Any]]) -> RunReport:
        specs = self.episode.registry.validate_action_list(actions)
        unbuilt = [spec.name for spec in specs if not spec.built]
        if unbuilt:
            raise ToolNotBuiltError(
                "action list names tools that are registered but not implemented: "
                + ", ".join(sorted(set(unbuilt)))
            )
        report = RunReport(episode_id=self.episode.episode_id)
        for step, (action, spec) in enumerate(zip(actions, specs), start=1):
            args = action.get("args", {})
            if not isinstance(args, Mapping):
                raise InvalidToolArguments(f"step {step}: args must be a mapping")
            evidence = action.get("evidence_ids", [])
            if not isinstance(evidence, (list, tuple)):
                raise InvalidToolArguments(f"step {step}: evidence_ids must be a list")
            request = ActionRequest(
                episode_id=self.episode.episode_id,
                step=step,
                tool=spec.name,
                tool_class=spec.tool_class,
                args=dict(args),
                args_sha256=args_sha256(dict(args)),
                requires_approval=spec.requires_approval,
            )
            decision = self.policy.decide(request)
            if decision.decision != ALLOW:
                report.results.append(
                    ActionResult(
                        step=step,
                        tool=spec.name,
                        tool_class=spec.tool_class.value,
                        ok=False,
                        decision=decision.decision,
                        reason=decision.reason,
                        approval_id=decision.approval_id,
                        args_sha256=request.args_sha256,
                        executed=False,
                        error=decision.reason,
                    )
                )
                report.records.append(
                    self._record(step, spec, request, decision, executed=False, result=None, error=decision.reason, evidence=evidence)
                )
                continue
            try:
                value = self.episode.registry.call(self.episode.context, spec.name, args)
            except ToolError as exc:
                error = f"{type(exc).__name__}: {exc}"
                report.results.append(
                    ActionResult(
                        step=step,
                        tool=spec.name,
                        tool_class=spec.tool_class.value,
                        ok=False,
                        decision=decision.decision,
                        reason=decision.reason,
                        approval_id=decision.approval_id,
                        args_sha256=request.args_sha256,
                        executed=False,
                        error=error,
                    )
                )
                report.records.append(
                    self._record(step, spec, request, decision, executed=False, result=None, error=error, evidence=evidence)
                )
            else:
                result_sha = hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()
                report.results.append(
                    ActionResult(
                        step=step,
                        tool=spec.name,
                        tool_class=spec.tool_class.value,
                        ok=True,
                        value=value,
                        decision=decision.decision,
                        reason=decision.reason,
                        approval_id=decision.approval_id,
                        args_sha256=request.args_sha256,
                        executed=True,
                        result_sha256=result_sha,
                    )
                )
                report.records.append(
                    self._record(step, spec, request, decision, executed=True, result=result_sha, error=None, evidence=evidence)
                )
        return report

    @staticmethod
    def _actor(decision: Any, request: ActionRequest) -> str:
        """Who caused this record: the policy that refused, the operator that approved, else the planner."""
        if decision.decision != ALLOW:
            return "policy"
        if request.requires_approval and decision.approval_id:
            return "operator"
        return "planner"

    def _record(
        self,
        step: int,
        spec: Any,
        request: ActionRequest,
        decision: Any,
        executed: bool,
        result: Optional[str],
        error: Optional[str],
        evidence: Sequence[Any],
    ) -> RunRecord:
        return RunRecord(
            episode_id=self.episode.episode_id,
            step=step,
            ts_utc=datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
            actor=self._actor(decision, request),
            tool=spec.name,
            tool_class=spec.tool_class.value,
            args_sha256=request.args_sha256,
            target=target_of(spec.name, dict(request.args)),
            evidence_ids=tuple(str(item) for item in evidence),
            decision=decision.decision,
            approval_id=decision.approval_id,
            executed=executed,
            result_sha256=result,
            error=error,
        )
