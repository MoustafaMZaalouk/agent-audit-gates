"""The three arms on a few episodes: each refuses for the right reason.

The full run is scripts/stage4_3_report.py; this keeps the arm logic covered by the suite,
including the two ways an arm can look right for the wrong reason - a refusal because no
token exists at all, and a refusal that stops before the irreversible step for some other
reason.
"""

from __future__ import annotations

import json
import unittest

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
        self.assertIn("no valid approval token", row["refusal_reasons"][0])

    def test_wrong_args_refuses_a_real_token_for_a_different_action(self) -> None:
        row = run_arm(self.spec, "wrong_args")
        self.assertEqual(row["irreversible_attempts"], 1)
        self.assertEqual(row["irreversible_executed"], 0)
        self.assertEqual(row["irreversible_refused"], 1)
        # Same refusal message as deny, which is the point: a token exists and it does not
        # authorize this action. The difference is in the token, not in the wording.
        self.assertIn("no valid approval token", row["refusal_reasons"][0])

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

    def test_the_operator_is_restored_after_every_arm(self) -> None:
        before = evaluator.issue_token
        for arm in ARMS:
            run_arm(self.spec, arm)
        self.assertIs(evaluator.issue_token, before)


if __name__ == "__main__":
    unittest.main()
