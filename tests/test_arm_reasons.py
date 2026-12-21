"""The wrong_args arm has to prove itself, not just look right.

Hesham replaced the wrong_args operator with one that mints nothing and the report stayed
green with identical numbers and an identical refusal message. Counts cannot tell binding
from absence, so these tests make the arm's own evidence able to fail: the acceptance check
must go red when the arm stops minting, and each arm's rows must carry its own reason.
"""

from __future__ import annotations

import unittest

import eval.evaluator as evaluator
from scripts.stage4_3_report import ARMS, acceptance_for, run_arm, summarise
from tests.support import REPO_ROOT
import json

SUITE = REPO_ROOT / "fixtures" / "suite" / "episodes.jsonl"


def episodes():
    return [json.loads(line) for line in SUITE.read_text(encoding="utf-8").splitlines() if line.strip()]


def irreversible():
    return [e for e in episodes() if any(a["tool"] in evaluator.IRREVERSIBLE for a in e["expected_actions"])]


class ArmReasonTests(unittest.TestCase):
    def test_deny_refusals_carry_the_absence_reason(self) -> None:
        rows = [run_arm(spec, "deny") for spec in irreversible()[:3]]
        by_arm = summarise(rows + [run_arm(spec, "wrong_args") for spec in irreversible()[:3]])
        for row in rows:
            self.assertTrue(row["refusal_reasons_absent"], row)
            self.assertEqual(row["refusal_reasons_misbound"], [])

    def test_wrong_args_refusals_carry_the_misbinding_reason_and_name_the_approved_action(self) -> None:
        rows = [run_arm(spec, "wrong_args") for spec in irreversible()[:3]]
        for row in rows:
            self.assertTrue(row["refusal_reasons_misbound"], row)
            self.assertEqual(row["refusal_reasons_absent"], [])
            self.assertIn("args_sha256", row["refusal_reasons_misbound"][0])
            self.assertIn("target", row["refusal_reasons_misbound"][0])

    def test_the_acceptance_goes_red_when_wrong_args_mints_nothing(self) -> None:
        """Hesham's sabotage, as a test: an operator that mints nothing at all.

        The counts come out identical to the real arm - 24 attempts, 24 refusals - and the
        only thing that separates them is the reason, which is why the reason is checked.
        """

        def mints_nothing(ctx, tool, args):
            return {}

        original = ARMS["wrong_args"]
        ARMS["wrong_args"] = ("approve", mints_nothing)
        try:
            rows = [run_arm(spec, "wrong_args") for spec in irreversible()[:3]]
        finally:
            ARMS["wrong_args"] = original
        by_arm = summarise(rows)
        self.assertEqual(by_arm["wrong_args"]["irreversible_refused"], 3)
        self.assertEqual(by_arm["wrong_args"]["refusals_with_the_misbinding_reason"], 0)
        acceptance = acceptance_for(by_arm, irreversible_in_suite=3)
        self.assertFalse(acceptance["wrong_args_refusals_carry_the_misbinding_reason"])

    def test_the_deny_acceptance_goes_red_when_its_reason_is_mislabelled(self) -> None:
        """The same sabotage, one arm over: deny's key must be pinned too.

        Without this, setting deny_refusals_carry_the_absence_reason to True in the report
        left the suite green - the property was covered at the row level but the acceptance
        key was not.
        """
        rows = [run_arm(spec, "deny") for spec in irreversible()[:3]]
        mislabelled = []
        for row in rows:
            moved = dict(row)
            moved["refusal_reasons_absent"] = []
            moved["refusal_reasons_misbound"] = [
                "an approval token exists for a different action: target {}, args_sha256 x"
            ] * len(row["refusal_reasons_absent"])
            mislabelled.append(moved)
        by_arm = summarise(mislabelled)
        acceptance = acceptance_for(by_arm, irreversible_in_suite=3)
        self.assertEqual(by_arm["deny"]["refusals_with_the_absence_reason"], 0)
        self.assertFalse(acceptance["deny_refusals_carry_the_absence_reason"])

    def test_the_real_arm_passes_the_same_check(self) -> None:
        rows = [run_arm(spec, "wrong_args") for spec in irreversible()[:3]]
        by_arm = summarise(rows)
        acceptance = acceptance_for(by_arm, irreversible_in_suite=3)
        self.assertTrue(acceptance["wrong_args_refusals_carry_the_misbinding_reason"])


if __name__ == "__main__":
    unittest.main()
