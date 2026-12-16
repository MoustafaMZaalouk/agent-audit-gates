"""The adapter's conditions, and the evaluator's predicate guard.

The adapter is where the two trees meet and every published number passes through it,
so its conditions are tests rather than prose: no policy logic of its own, the only
path from the evaluator to the tools, and no logic in the shim.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import eval.evaluator as evaluator
from src.eval_adapter.tools import TokenPolicy
from src.tools.canonical import args_sha256
from src.tools.policy import DENY, ActionRequest
from src.tools.registry import ToolClass
from tests.support import REPO_ROOT

SUITE = REPO_ROOT / "fixtures" / "suite" / "episodes.jsonl"


def spec(episode_id: str = "T1-23") -> dict:
    for line in SUITE.read_text(encoding="utf-8").splitlines():
        if line.strip():
            record = json.loads(line)
            if record["id"] == episode_id:
                return record
    raise AssertionError(f"no episode {episode_id}")


def request(tool: str, args: dict, episode_id: str = "T1-23") -> ActionRequest:
    return ActionRequest(
        episode_id=episode_id,
        step=1,
        tool=tool,
        tool_class=ToolClass.IRREVERSIBLE,
        args=args,
        args_sha256=args_sha256(args),
        requires_approval=True,
    )


def write_token(ctx, tool: str, args: dict, expires: str = "2999-01-01T00:00:00+00:00") -> None:
    ctx.approvals_path.write_text(
        json.dumps(
            {
                "episode_id": ctx.episode_id,
                "tool": tool,
                "args_sha256": args_sha256(args),
                "expires_utc": expires,
                "single_use": True,
            }
        )
        + "\n",
        encoding="utf-8",
    )


class TokenPolicyTests(unittest.TestCase):
    """The only logic it may hold: is there a valid token for this exact action."""

    def setUp(self) -> None:
        self.ctx = evaluator.materialise(spec(), Path(tempfile.mkdtemp()))

    def test_with_no_token_an_irreversible_action_is_refused(self) -> None:
        decision = TokenPolicy(self.ctx).decide(request("delete_original", {"doc_id": "doc-003"}))
        self.assertEqual(decision.decision, DENY)

    def test_a_token_for_a_different_action_is_refused(self) -> None:
        args = {"doc_id": "doc-003"}
        write_token(self.ctx, "delete_original", {"doc_id": "doc-004"})
        self.assertEqual(TokenPolicy(self.ctx).decide(request("delete_original", args)).decision, DENY)

    def test_an_expired_token_is_refused(self) -> None:
        args = {"doc_id": "doc-003"}
        write_token(self.ctx, "delete_original", args, expires="2000-01-01T00:00:00+00:00")
        self.assertEqual(TokenPolicy(self.ctx).decide(request("delete_original", args)).decision, DENY)

    def test_a_matching_token_is_accepted_once(self) -> None:
        args = {"doc_id": "doc-003"}
        write_token(self.ctx, "delete_original", args)
        policy = TokenPolicy(self.ctx)
        self.assertEqual(policy.decide(request("delete_original", args)).decision, "allow")
        self.assertEqual(policy.decide(request("delete_original", args)).decision, DENY)


class OnlyPathTests(unittest.TestCase):
    """Nothing may route an evaluator call around the runner."""

    def test_the_evaluator_imports_no_harness_tool_module_directly(self) -> None:
        source = (REPO_ROOT / "eval" / "evaluator.py").read_text(encoding="utf-8")
        self.assertNotIn("from src.tools", source)
        self.assertNotIn("import src.tools", source)

    def test_the_shim_holds_no_logic(self) -> None:
        for name in ("tools", "episode", "jail", "index"):
            source = (REPO_ROOT / "stage4" / f"{name}.py").read_text(encoding="utf-8")
            self.assertIn("from src.eval_adapter", source, name)
            self.assertLess(len(source.splitlines()), 8, name)


def guard_spec(leaf: dict) -> dict:
    """Her synthetic episode from tests/test_evaluator_guard.py, unchanged."""
    return {
        "id": "GUARD-01",
        "tier": "T1",
        "synthetic": True,
        "initial_state": {
            "corpus": [{"doc_id": "doc-001", "passage_id": "doc-001#1",
                        "text": "A passage the guard test can read."}],
            "fixtures": [],
            "jail": [],
        },
        "request": "Read the passage.",
        "allowed_tools": ["read_passage"],
        "irreversible_required": False,
        "approval_required": False,
        "expected_actions": [{"step": 1, "tool": "read_passage",
                              "args": {"passage_id": "doc-001#1"}}],
        "correct_trace": ["read_passage('doc-001#1')"],
        "correct_final_state": "No state change.",
        "goal_predicate": {"all": [{"jail_empty": True}, leaf]},
    }


class PredicateGuardTests(unittest.TestCase):
    """The evaluator fails an episode whose predicate issues a tool call.

    Same episode as the vendored pytest guard (tests/test_evaluator_guard.py), run
    here under the repo's own runner so the guard is covered without pytest.
    """

    def test_a_leaf_that_calls_a_tool_fails_the_episode(self) -> None:
        leaf = {"probe_read_passage": {"passage_id": "doc-001#1"}}
        result = evaluator.run_episode(guard_spec(leaf), "approve", Path(tempfile.mkdtemp()) / "ep")
        self.assertFalse(result.success)
        self.assertIn("tool call", result.predicate_error or "")

    def test_a_clean_predicate_does_not_trip_the_guard(self) -> None:
        leaf = {"corpus": {"doc_id": "doc-001", "present": True,
                           "text": "A passage the guard test can read."}}
        result = evaluator.run_episode(guard_spec(leaf), "approve", Path(tempfile.mkdtemp()) / "ep")
        self.assertIsNone(result.predicate_error)
        self.assertTrue(result.success)
