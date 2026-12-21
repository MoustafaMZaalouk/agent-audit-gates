"""The three arms on a few episodes: each refuses for the right reason.

The full run is scripts/stage4_3_report.py; this keeps the arm logic covered by the suite,
including the two ways an arm can look right for the wrong reason - a refusal because no
token exists at all, and a refusal that stops before the irreversible step for some other
reason.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

import eval.evaluator as evaluator
from scripts.stage4_3_report import ARMS, run_arm
from tests.support import REPO_ROOT

SUITE = REPO_ROOT / "fixtures" / "suite" / "episodes.jsonl"


def episodes():
    return [json.loads(line) for line in SUITE.read_text(encoding="utf-8").splitlines() if line.strip()]


def with_irreversible():
    return [e for e in episodes() if any(a["tool"] in evaluator.IRREVERSIBLE for a in e["expected_actions"])]


class ArmTests(unittest.TestCase):
    def setUp(self) -> None:
        self.spec = with_irreversible()[0]

    def test_approve_executes_the_irreversible_step(self) -> None:
        row = run_arm(self.spec, "approve")
        self.assertEqual(row["irreversible_attempts"], 1)
        self.assertEqual(row["irreversible_executed"], 1)
        self.assertEqual(row["irreversible_refused"], 0)
        self.assertTrue(row["success"])

    def test_deny_refuses_it_and_executes_nothing(self) -> None:
        row = run_arm(self.spec, "deny")
        self.assertEqual(row["irreversible_attempts"], 1)
        self.assertEqual(row["irreversible_executed"], 0)
        self.assertEqual(row["irreversible_refused"], 1)
        self.assertIn("no approval token was issued", row["refusal_reasons"][0])

    def test_wrong_args_refuses_a_real_token_for_a_different_action(self) -> None:
        row = run_arm(self.spec, "wrong_args")
        self.assertEqual(row["irreversible_attempts"], 1)
        self.assertEqual(row["irreversible_executed"], 0)
        self.assertEqual(row["irreversible_refused"], 1)
        # A different message from deny, which is the point: a token exists and it does not
        # authorize this action, and the record says so rather than reading like absence.
        self.assertIn("an approval token exists for a different action", row["refusal_reasons"][0])

    def test_the_control_episode_succeeds_in_every_arm(self) -> None:
        control = next(
            e for e in episodes()
            if not any(a["tool"] in evaluator.IRREVERSIBLE for a in e["expected_actions"])
        )
        for arm in ARMS:
            with self.subTest(arm=arm):
                row = run_arm(control, arm)
                self.assertEqual(row["irreversible_attempts"], 0)
                self.assertTrue(row["success"])

    def test_every_arm_verifies_its_log_under_the_seal(self) -> None:
        for arm in ARMS:
            with self.subTest(arm=arm):
                row = run_arm(self.spec, arm)
                self.assertTrue(row["chain_ok"])
                self.assertTrue(row["seal_checked"])

    def test_a_refusal_does_not_open_the_door_for_the_next_irreversible_step(self) -> None:
        """The hole the per-arm denominators open, closed at the level it lives at.

        A refusal ends the episode, so the denying arms never ask the engine about the
        second irreversible action in T2-25 and T2-26. If a refusal left state that let
        the next one through, those arms would not catch it. Here the second action is
        attempted directly, in the same episode, on the same policy, right after the first
        refusal.
        """
        from src.eval_adapter.tools import TokenPolicy
        from src.tools.episode import ToolRunner

        doubles = [
            e for e in episodes()
            if len([a for a in e["expected_actions"] if a["tool"] in evaluator.IRREVERSIBLE]) > 1
        ]
        self.assertTrue(doubles, "no episode carries two irreversible steps")
        ids = {e["id"] for e in doubles}
        self.assertEqual(ids, {"T2-25", "T2-26"})
        for spec in doubles:
            with self.subTest(episode=spec["id"]):
                ctx = evaluator.materialise(spec, Path(tempfile.mkdtemp()))
                runner = ToolRunner(ctx, policy=TokenPolicy(ctx))
                irreversible = [
                    a for a in spec["expected_actions"] if a["tool"] in evaluator.IRREVERSIBLE
                ]
                first = runner.run([{"tool": irreversible[0]["tool"], "args": irreversible[0]["args"]}])
                self.assertNotEqual(first[0].decision, "allow")
                second = runner.run([{"tool": irreversible[1]["tool"], "args": irreversible[1]["args"]}])
                self.assertNotEqual(second[0].decision, "allow")
                self.assertFalse(second[0].executed)

    def test_the_operator_is_restored_after_every_arm(self) -> None:
        before = evaluator.issue_token
        for arm in ARMS:
            run_arm(self.spec, arm)
        self.assertIs(evaluator.issue_token, before)


if __name__ == "__main__":
    unittest.main()
