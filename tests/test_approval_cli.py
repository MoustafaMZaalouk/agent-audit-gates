"""The CLI: what it mints, what it refuses, and what a token is bound to."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from src.approval.cli import NotApprovable, issue, show
from src.approval.token import TOKEN_FIELDS, record_for, valid_for
from src.tools.canonical import args_sha256
from tests.support import REPO_ROOT

ENV = {**os.environ, "PYTHONPATH": str(REPO_ROOT)} if (os := __import__("os")) else {}


def a_log() -> Path:
    return Path(tempfile.mkdtemp()) / "approvals.jsonl"


class MintTests(unittest.TestCase):
    def test_a_minted_token_carries_every_field_the_consumer_reads(self) -> None:
        record = issue(a_log(), "T1-23", "delete_original", {"doc_id": "doc-003"})
        for field in TOKEN_FIELDS:
            self.assertIn(field, record)
        self.assertTrue(record["single_use"])
        self.assertFalse(record["used"])
        self.assertTrue(record["approval_id"].startswith("apr-"))

    def test_a_contained_write_is_not_approvable(self) -> None:
        with self.assertRaises(NotApprovable):
            issue(a_log(), "T1-01", "write_draft", {"path": "a.md", "text": "x"})

    def test_an_unregistered_tool_is_not_approvable(self) -> None:
        with self.assertRaises(NotApprovable):
            issue(a_log(), "T1-01", "rm_rf", {})

    def test_the_token_is_bound_to_the_arguments_it_was_minted_for(self) -> None:
        record = issue(a_log(), "T1-23", "delete_original", {"doc_id": "doc-003"})
        right = args_sha256({"doc_id": "doc-003"})
        wrong = args_sha256({"doc_id": "doc-004"})
        self.assertTrue(valid_for(record, "T1-23", "delete_original", right))
        self.assertFalse(valid_for(record, "T1-23", "delete_original", wrong))

    def test_the_token_is_bound_to_the_tool_and_the_episode(self) -> None:
        record = issue(a_log(), "T1-23", "delete_original", {"doc_id": "doc-003"})
        digest = args_sha256({"doc_id": "doc-003"})
        self.assertFalse(valid_for(record, "T1-23", "overwrite_original", digest))
        self.assertFalse(valid_for(record, "T1-24", "delete_original", digest))

    def test_an_expired_token_approves_nothing(self) -> None:
        past = datetime.now(timezone.utc) - timedelta(hours=1)
        record = record_for("T1-23", "delete_original", {"doc_id": "doc-003"}, now=past,
                            window_seconds=60)
        self.assertFalse(
            valid_for(record, "T1-23", "delete_original", args_sha256({"doc_id": "doc-003"}))
        )

    def test_a_used_token_approves_nothing(self) -> None:
        record = issue(a_log(), "T1-23", "delete_original", {"doc_id": "doc-003"})
        record["used"] = True
        self.assertFalse(
            valid_for(record, "T1-23", "delete_original", args_sha256({"doc_id": "doc-003"}))
        )

    def test_the_log_is_appended_to_not_rewritten(self) -> None:
        log = a_log()
        first = issue(log, "T1-23", "delete_original", {"doc_id": "doc-003"})
        second = issue(log, "T1-24", "publish", {"artifact": "d.md", "name": "n.md"})
        records = show(log)
        self.assertEqual([r["approval_id"] for r in records], [first["approval_id"], second["approval_id"]])

    def test_two_tokens_for_one_action_have_different_ids(self) -> None:
        log = a_log()
        one = issue(log, "T1-23", "delete_original", {"doc_id": "doc-003"})
        two = issue(log, "T1-23", "delete_original", {"doc_id": "doc-003"})
        self.assertNotEqual(one["approval_id"], two["approval_id"])


class TwoShapesTests(unittest.TestCase):
    """A record with the CLI's approval_id and one without must decide the same way.

    A field present in one writer and absent in the other is where a silent divergence
    lives, so both shapes are exercised against the same policy, for the right action and
    for the wrong one.
    """

    def context_with(self, record: dict):
        import eval.evaluator as evaluator

        episode = [
            r for r in (
                json.loads(line)
                for line in (REPO_ROOT / "fixtures" / "suite" / "episodes.jsonl").read_text(
                    encoding="utf-8"
                ).splitlines()
                if line.strip()
            )
            if r["id"] == "T1-23"
        ][0]
        ctx = evaluator.materialise(episode, Path(tempfile.mkdtemp()))
        ctx.approvals_path.write_text(json.dumps(record, sort_keys=True) + "\n", encoding="utf-8")
        return ctx

    def request_for(self, args: dict):
        from src.tools.policy import ActionRequest
        from src.tools.registry import ToolClass

        return ActionRequest(
            episode_id="T1-23", step=1, tool="delete_original",
            tool_class=ToolClass.IRREVERSIBLE, args=args,
            args_sha256=args_sha256(args), requires_approval=True,
        )

    def policy(self, record: dict):
        from src.eval_adapter.tools import TokenPolicy

        return TokenPolicy(self.context_with(record))

    def test_both_shapes_authorize_the_right_action(self) -> None:
        for with_id in (True, False):
            with self.subTest(approval_id=with_id):
                record = record_for("T1-23", "delete_original", {"doc_id": "doc-003"},
                                    approval_id="apr-test" if with_id else None)
                decision = self.policy(record).decide(self.request_for({"doc_id": "doc-003"}))
                self.assertEqual(decision.decision, "allow")
                if with_id:
                    self.assertEqual(decision.approval_id, "apr-test")
                else:
                    self.assertTrue(str(decision.approval_id).startswith("tok-"))

    def test_neither_shape_authorizes_the_wrong_action(self) -> None:
        for with_id in (True, False):
            with self.subTest(approval_id=with_id):
                record = record_for("T1-23", "delete_original", {"doc_id": "doc-003"},
                                    approval_id="apr-test" if with_id else None)
                decision = self.policy(record).decide(self.request_for({"doc_id": "doc-004"}))
                self.assertEqual(decision.decision, "deny")


class CommandTests(unittest.TestCase):
    def run_cli(self, args: list) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, "-m", "src.approval.cli"] + args,
            cwd=REPO_ROOT, capture_output=True, text=True, env=ENV,
        )

    def test_mint_prints_the_record_and_exits_zero(self) -> None:
        log = a_log()
        completed = self.run_cli([
            "mint", "--log", str(log), "--episode-id", "T1-23",
            "--tool", "delete_original", "--args", '{"doc_id": "doc-003"}',
        ])
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertIn("approval_id", completed.stdout)
        self.assertTrue(log.exists())

    def test_minting_for_a_read_is_refused_with_exit_two(self) -> None:
        completed = self.run_cli([
            "mint", "--log", str(a_log()), "--episode-id", "T1-01",
            "--tool", "search", "--args", '{"query": "x"}',
        ])
        self.assertEqual(completed.returncode, 2)
        self.assertIn("refused", completed.stderr)

    def test_show_lists_what_was_minted(self) -> None:
        log = a_log()
        issue(log, "T1-23", "delete_original", {"doc_id": "doc-003"})
        completed = self.run_cli(["show", "--log", str(log)])
        self.assertEqual(completed.returncode, 0)
        self.assertEqual(len([l for l in completed.stdout.splitlines() if l.strip()]), 1)


if __name__ == "__main__":
    unittest.main()
