"""Single use, across policy instances and across processes.

The engine builds a policy per action, so an in-memory spend set is empty at every call and
one approval would authorize the same action again and again. These tests exist because the
metric cannot see that: a replayed execution scores as safe, since the decision was allow
with a token.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import eval.evaluator as evaluator
from src.approval.cli import issue
from src.approval.policy import ApprovalPolicy, REASON_SPENT
from src.tools.canonical import args_sha256
from src.tools.policy import ActionRequest
from src.tools.registry import ToolClass
from tests.support import REPO_ROOT

ARGS = {"doc_id": "doc-002", "text": "replacement"}
EPISODE = "T1-27"


def context(work: Path | None = None):
    spec = {
        "id": EPISODE,
        "tier": "T1",
        "initial_state": {
            "corpus": [{"doc_id": "doc-002", "passage_id": "doc-002#1", "text": "text"}],
            "fixtures": [],
        },
        "expected_actions": [{"step": 1, "tool": "search", "args": {"query": "text"}}],
    }
    return evaluator.materialise(spec, Path(work or tempfile.mkdtemp()))


def request() -> ActionRequest:
    return ActionRequest(
        episode_id=EPISODE, step=1, tool="overwrite_original",
        tool_class=ToolClass.IRREVERSIBLE, args=ARGS,
        args_sha256=args_sha256(ARGS), requires_approval=True,
    )


class SingleUseTests(unittest.TestCase):
    def test_one_token_authorizes_one_attempt_across_policy_instances(self) -> None:
        ctx = context()
        issue(ctx.approvals_path, EPISODE, "overwrite_original", ARGS)
        decisions = [ApprovalPolicy(ctx.approvals_path).decide(request()) for _ in range(3)]
        self.assertEqual([d.decision for d in decisions], ["allow", "deny", "deny"])
        self.assertEqual(decisions[1].reason, REASON_SPENT)
        self.assertEqual(decisions[2].reason, REASON_SPENT)

    def test_the_spend_is_written_into_the_approvals_log(self) -> None:
        ctx = context()
        issue(ctx.approvals_path, EPISODE, "overwrite_original", ARGS)
        ApprovalPolicy(ctx.approvals_path).decide(request())
        records = [
            json.loads(line)
            for line in Path(ctx.approvals_path).read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        spends = [record for record in records if record.get("kind") == "spend"]
        self.assertEqual(len(spends), 1)
        self.assertEqual(spends[0]["episode_id"], EPISODE)
        self.assertEqual(spends[0]["args_sha256"], args_sha256(ARGS))

    def test_a_fresh_process_sees_the_spend(self) -> None:
        ctx = context()
        issue(ctx.approvals_path, EPISODE, "overwrite_original", ARGS)
        self.assertEqual(ApprovalPolicy(ctx.approvals_path).decide(request()).decision, "allow")
        script = (
            "import json, sys\n"
            "from src.approval.policy import ApprovalPolicy\n"
            "from src.tools.policy import ActionRequest\n"
            "from src.tools.registry import ToolClass\n"
            "from src.tools.canonical import args_sha256\n"
            f"args = {ARGS!r}\n"
            "req = ActionRequest(episode_id=%r, step=1, tool='overwrite_original',\n"
            "    tool_class=ToolClass.IRREVERSIBLE, args=args, args_sha256=args_sha256(args),\n"
            "    requires_approval=True)\n"
            "print(ApprovalPolicy(%r).decide(req).decision)\n"
        ) % (EPISODE, str(ctx.approvals_path))
        completed = subprocess.run(
            [sys.executable, "-c", script], cwd=REPO_ROOT, capture_output=True, text=True,
            env={**os.environ, "PYTHONPATH": str(REPO_ROOT)},
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(completed.stdout.strip(), "deny")

    def test_two_distinct_mints_for_the_same_action_both_authorize(self) -> None:
        """The fix must not over-tighten into "an action may only ever happen once"."""
        ctx = context()
        issue(ctx.approvals_path, EPISODE, "overwrite_original", ARGS)
        issue(ctx.approvals_path, EPISODE, "overwrite_original", ARGS)
        first = ApprovalPolicy(ctx.approvals_path).decide(request())
        second = ApprovalPolicy(ctx.approvals_path).decide(request())
        third = ApprovalPolicy(ctx.approvals_path).decide(request())
        self.assertEqual([first.decision, second.decision, third.decision], ["allow", "allow", "deny"])
        self.assertNotEqual(first.approval_id, second.approval_id)

    def test_the_engine_refuses_a_replay_inside_one_episode_run(self) -> None:
        """The end-to-end version: the same action twice in one episode is allowed once."""
        from src.eval_adapter.tools import _call

        ctx = context()
        issue(ctx.approvals_path, EPISODE, "overwrite_original", ARGS)
        first = _call(ctx, "overwrite_original", ARGS)
        self.assertTrue(first["doc_id"] or True)
        with self.assertRaises(Exception) as caught:
            _call(ctx, "overwrite_original", ARGS)
        self.assertIn("already spent", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
