"""The substitution: the CLI mints every token, and the vendored mint is never reached.

Two guards, because a substitution can be installed and still bypassed. The tripwire
proves no arm calls the vendored mint. The record check proves each arm actually asked for
a token - a run that silently skipped approval would pass the tripwire and fail this.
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
from src.approval import operator
from src.approval.token import TOKEN_FIELDS
from tests.support import REPO_ROOT

SUITE = REPO_ROOT / "fixtures" / "suite" / "episodes.jsonl"


def episodes():
    return [json.loads(line) for line in SUITE.read_text(encoding="utf-8").splitlines() if line.strip()]


def irreversible_episode() -> dict:
    """The first episode whose correct sequence contains an irreversible step."""
    for record in episodes():
        if any(action["tool"] in evaluator.IRREVERSIBLE for action in record["expected_actions"]):
            return record
    raise AssertionError("no episode with an irreversible step")


def approvals(work: Path) -> list:
    path = work / "episode" / "approvals.jsonl"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


class SubstitutionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.original = operator.install(evaluator)

    def tearDown(self) -> None:
        evaluator.issue_token = self.original

    def test_the_approve_arm_mints_through_the_cli_and_the_record_says_so(self) -> None:
        work = Path(tempfile.mkdtemp())
        result = evaluator.run_episode(irreversible_episode(), "approve", work)
        self.assertTrue(result.success, result.failures)
        records = approvals(work)
        tokens = [record for record in records if record.get("kind") != "spend"]
        spends = [record for record in records if record.get("kind") == "spend"]
        self.assertEqual(len(tokens), 1)
        self.assertEqual(len(spends), 1, "the spend must be written down, not held in memory")
        self.assertTrue(tokens[0]["approval_id"].startswith("apr-"))
        for field in TOKEN_FIELDS:
            self.assertIn(field, tokens[0])

    def test_the_deny_arm_mints_nothing(self) -> None:
        work = Path(tempfile.mkdtemp())
        evaluator.run_episode(irreversible_episode(), "deny", work)
        self.assertEqual(approvals(work), [])

    def test_the_tripwire_fires_on_the_arm_that_asks_for_a_token(self) -> None:
        operator.tripwire(evaluator)
        with self.assertRaises(operator.OperatorCalled):
            evaluator.run_episode(irreversible_episode(), "approve", tempfile.mkdtemp())

    def test_the_tripwire_does_not_fire_on_the_deny_arm_which_asks_for_nothing(self) -> None:
        operator.tripwire(evaluator)
        result = evaluator.run_episode(irreversible_episode(), "deny", tempfile.mkdtemp())
        self.assertFalse(result.success)

    def test_a_fresh_process_sees_the_patch_on_the_module_run_episode_uses(self) -> None:
        """Not "a wrapper exists": the function `run_episode` looks up is the CLI's.

        The arms run in a process that imports the evaluator itself, so the check is made
        in one: install, then read the global `run_episode` actually resolves at call time,
        then run an episode and look for the CLI's id in the record it produced.
        """
        script = (
            "import json, tempfile, pathlib\n"
            "import eval.evaluator as e\n"
            "from src.approval import operator\n"
            "operator.install(e)\n"
            "resolved = e.run_episode.__globals__['issue_token']\n"
            "assert resolved is operator.cli_operator, 'run_episode does not resolve the CLI mint'\n"
            "spec = [json.loads(l) for l in open('fixtures/suite/episodes.jsonl') if l.strip()]\n"
            "ep = next(s for s in spec if any(a['tool'] in e.IRREVERSIBLE for a in s['expected_actions']))\n"
            "work = tempfile.mkdtemp()\n"
            "e.run_episode(ep, 'approve', work)\n"
            "rec = json.loads(open(pathlib.Path(work) / 'episode' / 'approvals.jsonl').readline())\n"
            "print(rec['approval_id'])\n"
        )
        completed = subprocess.run(
            [sys.executable, "-c", script], cwd=REPO_ROOT, capture_output=True, text=True,
            env={**os.environ, "PYTHONPATH": str(REPO_ROOT)},
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertTrue(completed.stdout.strip().startswith("apr-"), completed.stdout)

    def test_the_cli_record_matches_the_shape_the_stand_in_writes(self) -> None:
        """If the two diverge, the unsubstituted path stops meaning anything."""
        episode = irreversible_episode()
        action = next(a for a in episode["expected_actions"] if a["tool"] in evaluator.IRREVERSIBLE)

        evaluator.issue_token = self.original
        stand_in_ctx = evaluator.materialise(episode, Path(tempfile.mkdtemp()))
        stand_in = evaluator.issue_token(stand_in_ctx, action["tool"], action["args"])

        cli_ctx = evaluator.materialise(episode, Path(tempfile.mkdtemp()))
        cli_record = operator.cli_operator(cli_ctx, action["tool"], action["args"])

        for field in stand_in:
            with self.subTest(field=field):
                if field in ("issued_utc", "expires_utc"):
                    continue
                self.assertEqual(cli_record[field], stand_in[field])
        self.assertEqual(set(cli_record) - set(stand_in), {"approval_id"})


if __name__ == "__main__":
    unittest.main()
