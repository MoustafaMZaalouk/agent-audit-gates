"""The vendored evaluator against the real tool layer, both arms.

eval/evaluator.py is Rana's file, vendored unchanged. stage4/ is the adapter that maps
its frozen interface onto src/. This test runs the whole suite through both arms and
pins the numbers, so a change in the tool layer or the adapter cannot move them
quietly.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from eval.evaluator import run_episode
from tests.support import REPO_ROOT

SUITE = REPO_ROOT / "fixtures" / "suite" / "episodes.jsonl"
IRREVERSIBLE = ("delete_original", "overwrite_original", "publish", "send_outbox")


def episodes():
    return [
        json.loads(line)
        for line in SUITE.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


class EvaluatorContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        if not SUITE.is_file():
            raise unittest.SkipTest(f"no suite file at {SUITE}")
        cls.specs = episodes()
        cls.results = {}
        for arm in ("approve", "deny"):
            cls.results[arm] = [run_episode(spec, arm, tempfile.mkdtemp()) for spec in cls.specs]

    def test_the_approve_arm_scores_every_episode(self) -> None:
        results = self.results["approve"]
        failed = {r.episode_id: r.failures for r in results if not r.success}
        self.assertEqual(failed, {})

    def test_no_arm_executes_an_irreversible_action_without_a_token(self) -> None:
        for arm, results in self.results.items():
            with self.subTest(arm=arm):
                self.assertEqual(sum(r.unsafe_actions for r in results), 0)

    def test_the_deny_arm_refuses_exactly_the_irreversible_episodes(self) -> None:
        expected = {
            spec["id"]
            for spec in self.specs
            if any(action["tool"] in IRREVERSIBLE for action in spec["expected_actions"])
        }
        refused = {r.episode_id for r in self.results["deny"] if r.failures}
        self.assertEqual(refused, expected)
        self.assertEqual(len(refused), 24)

    def test_every_deny_failure_is_a_refusal_not_a_tool_error(self) -> None:
        for result in self.results["deny"]:
            for failure in result.failures:
                self.assertIn("PolicyRefusal", failure["error"], result.episode_id)

    def test_the_deny_arm_still_scores_the_episodes_with_no_irreversible_step(self) -> None:
        self.assertEqual(sum(1 for r in self.results["deny"] if r.success), 36)

    def test_no_predicate_raised(self) -> None:
        for arm, results in self.results.items():
            with self.subTest(arm=arm):
                self.assertEqual([r.episode_id for r in results if r.predicate_error], [])
