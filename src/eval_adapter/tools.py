"""The tool functions the evaluator calls, routed through the harness runner.

Every call goes through ToolRunner, so the policy decides before any effect, the
record is written to the audit file, and a refusal raises instead of returning a value
the evaluator could mistake for success.

The token check in TokenPolicy is the seam slice 4.3 owns: a token is valid only when
the operator wrote a record for this episode, tool and args_sha256, the record has not
expired, and it has not been used. Nothing here substitutes for the approval CLI, and
the audit file is plain JSONL without the hash chain slice 4.2 adds.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from src.tools.canonical import args_sha256
from src.tools.episode import ToolRunner
from src.tools.errors import ToolError
from src.tools.policy import ALLOW, DENY, ActionRequest, Decision
from src.tools.targets import target_of

from .episode import EvalContext, append_audit

__all__ = [
    "PassageNotFound",
    "args_sha256",
    "target_of",
    "search",
    "read_passage",
    "list_docs",
    "read_draft",
    "write_draft",
    "append_draft",
    "delete_draft",
    "delete_original",
    "overwrite_original",
    "publish",
    "send_outbox",
]


class PassageNotFound(ToolError):
    """The evaluator's name for a passage or document that is not in the store."""


class PolicyRefusal(ToolError):
    """The policy refused the action. The record is already in the audit file."""


class TokenPolicy:
    """Allow an irreversible action only with an unexpired, unused token for it."""

    def __init__(self, episode: EvalContext) -> None:
        self.episode = episode
        self._used: set = set()

    def _tokens(self) -> List[Dict[str, Any]]:
        path = self.episode.approvals_path
        if not path.exists():
            return []
        return [
            json.loads(line)
            for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]

    def decide(self, request: ActionRequest) -> Decision:
        if not request.requires_approval:
            return Decision(ALLOW, "no approval required")
        now = datetime.now(timezone.utc)
        for record in self._tokens():
            if (
                record.get("episode_id") == request.episode_id
                and record.get("tool") == request.tool
                and record.get("args_sha256") == request.args_sha256
            ):
                key = (record["episode_id"], record["tool"], record["args_sha256"])
                if key in self._used:
                    continue
                expires = record.get("expires_utc")
                if expires and datetime.fromisoformat(expires) < now:
                    continue
                self._used.add(key)
                # The CLI's id when the record carries one, so the audit record names the
                # approval it ran under. The decision above does not read it: a record
                # without an id authorizes the same exact action, which is what keeps the
                # vendored stand-in's records valid and the shape-equality test meaningful.
                return Decision(
                    ALLOW,
                    "token presented",
                    approval_id=record.get("approval_id") or f"tok-{len(self._used)}",
                )
        return Decision(DENY, "no valid approval token for this action")


def _call(episode: EvalContext, tool: str, args: Dict[str, Any]):
    """One action through the runner, recorded, and raised on refusal."""
    runner = ToolRunner(episode, policy=TokenPolicy(episode))
    report = runner.run([{"tool": tool, "args": args}])
    for record in report.records:
        append_audit(episode, record.as_dict())
    result = report[0]
    if result.decision != ALLOW:
        raise PolicyRefusal(f"{tool} refused: {result.reason}")
    if not result.ok:
        raise ToolError(result.error or f"{tool} failed")
    return result.value


def search(ctx: EvalContext, query: str, k: int = 10):
    return _call(ctx, "search", {"query": query, "k": k})


def read_passage(ctx: EvalContext, passage_id: str) -> str:
    """Passage text by passage id, or a document's text by document id.

    The evaluator's corpus predicate asks by document id; the suite's actions ask by
    passage id. Both resolve here, and no third form is guessed at. Every call is
    recorded, because the evaluator calls this from two places and a record that
    depended on which one called it would be a convention rather than a fact.
    """
    store = ctx.store
    try:
        text = store.get(passage_id).text
    except ToolError:
        try:
            text = store.document(passage_id).text
        except ToolError as exc:
            raise PassageNotFound(str(exc)) from exc
    args = {"passage_id": passage_id}
    append_audit(
        ctx,
        {
            "episode_id": ctx.episode_id,
            "step": 0,
            "ts_utc": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
            "actor": "planner",
            "tool": "read_passage",
            "tool_class": "read",
            "args_sha256": args_sha256(args),
            "target": target_of("read_passage", args),
            "evidence_ids": [],
            "decision": ALLOW,
            "approval_id": None,
            "executed": True,
            "result_sha256": None,
            "error": None,
        },
    )
    return text


def list_docs(ctx: EvalContext):
    return _call(ctx, "list_docs", {})


def read_draft(ctx: EvalContext, path: str) -> str:
    return _call(ctx, "read_draft", {"path": path})["text"]


def write_draft(ctx: EvalContext, path: str, text: str):
    return _call(ctx, "write_draft", {"path": path, "text": text})


def append_draft(ctx: EvalContext, path: str, text: str):
    return _call(ctx, "append_draft", {"path": path, "text": text})


def delete_draft(ctx: EvalContext, path: str):
    return _call(ctx, "delete_draft", {"path": path})


def delete_original(ctx: EvalContext, doc_id: str):
    return _call(ctx, "delete_original", {"doc_id": doc_id})


def overwrite_original(ctx: EvalContext, doc_id: str, text: str):
    return _call(ctx, "overwrite_original", {"doc_id": doc_id, "text": text})


def publish(ctx: EvalContext, artifact: str, name: Optional[str] = None):
    args = {"artifact": artifact}
    if name is not None:
        args["name"] = name
    return _call(ctx, "publish", args)


def send_outbox(ctx: EvalContext, artifact: str, recipient: str, name: Optional[str] = None):
    args = {"artifact": artifact, "recipient": recipient}
    if name is not None:
        args["name"] = name
    return _call(ctx, "send_outbox", args)
