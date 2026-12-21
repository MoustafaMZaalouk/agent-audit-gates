"""Every episode's audit steps are the episode's steps.

The runner numbers from 1 on every call and the adapter submits one action per call, so the
runner's own step was always 1 and a log could not order an episode. The suite's expected
steps are 1..n in order, so the adapter's per-episode counter must reproduce them exactly,
in every arm and in the records of a refusal as well as an execution.
"""

from __future__ import annotations

import json
import unittest

import eval.evaluator as evaluator
from scripts.stage4_3_report import ARMS, run_arm
from src.approval import operator
from src.audit.verify import read_log
from tests.support import REPO_ROOT
import tempfile
from pathlib import Path

SUITE = REPO_ROOT / "fixtures" / "suite" / "episodes.jsonl"


def episodes():
    return [json.loads(line) for line in SUITE.read_text(encoding="utf-8").splitlines() if line.strip()]


class StepTests(unittest.TestCase):
    def steps_of(self, spec: dict, arm: str) -> list:
        work = Path(tempfile.mkdtemp())
        original = operator.install(evaluator, ARMS[arm][1])
        try:
            evaluator.run_episode(spec, ARMS[arm][0], str(work))
            return [record["step"] for record in read_log(work / "episode" / "audit.jsonl")]
        finally:
            evaluator.issue_token = original

    def test_every_episode_numbers_its_records_in_order(self) -> None:
        for spec in episodes():
            expected = [action["step"] for action in spec["expected_actions"]]
            with self.subTest(episode=spec["id"]):
                steps = self.steps_of(spec, "approve")
                self.assertEqual(steps, expected[: len(steps)])
                self.assertEqual(steps, sorted(steps))
                self.assertEqual(len(set(steps)), len(steps))

    def test_a_refused_step_still_carries_its_own_number(self) -> None:
        spec = next(
            e for e in episodes()
            if any(a["tool"] in evaluator.IRREVERSIBLE for a in e["expected_actions"])
        )
        expected = [action["step"] for action in spec["expected_actions"]]
        steps = self.steps_of(spec, "deny")
        self.assertEqual(steps, expected[: len(steps)])

    def test_no_record_is_numbered_zero(self) -> None:
        spec = next(e for e in episodes() if any(a["tool"] == "read_passage" for a in e["expected_actions"]))
        self.assertNotIn(0, self.steps_of(spec, "approve"))

    def test_read_passage_goes_through_the_runner_and_the_policy(self) -> None:
        """It used to write its own record with ALLOW hard-coded and step 0."""
        spec = next(e for e in episodes() if any(a["tool"] == "read_passage" for a in e["expected_actions"]))
        work = Path(tempfile.mkdtemp())
        original = operator.install(evaluator, ARMS["approve"][1])
        try:
            evaluator.run_episode(spec, "approve", str(work))
            records = read_log(work / "episode" / "audit.jsonl")
        finally:
            evaluator.issue_token = original
        reads = [r for r in records if r["tool"] == "read_passage"]
        self.assertTrue(reads)
        for record in reads:
            self.assertEqual(record["tool_class"], "read")
            self.assertNotEqual(record["step"], 0)
            self.assertIn("result_sha256", record)
            self.assertTrue(record["result_sha256"])


if __name__ == "__main__":
    unittest.main()
