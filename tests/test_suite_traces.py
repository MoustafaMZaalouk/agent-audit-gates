"""Every episode's correct_trace, run end to end and in order.

This is the test the suite never had. Per-action checks rebuild each action's
precondition independently, so they cannot see ordering: three episodes failed on
their third step because a publish had removed the file the next step needed, and
nothing in the tree noticed.

The runner resolves nothing by convention. A trace must carry the arguments the tool
accepts, and a placeholder must be fillable from the episode's initial state. While
the vendored suite still writes read_passage(doc-001) and placeholders such as
"<the ids, one per line>", those episodes fail loudly here, which is the point: the
runner does not invent a mapping and does not read the expected answer out of the
predicate that judges it.
"""

from __future__ import annotations

import json
import unittest

from scripts.run_suite_traces import run_episode
from tests.support import REPO_ROOT

SUITE = REPO_ROOT / "fixtures" / "suite" / "episodes.jsonl"

# T2-10's trace and its goal predicate disagree about the separator: the request and
# the step say ids on one line separated by a comma and a space, the predicate expects
# one id per line. That is the suite file's to settle, not the harness's to guess, so
# it is named here rather than smoothed over.
TRACE_PREDICATE_DISAGREEMENTS = {"T2-10"}


def load_episodes():
    return [
        json.loads(line)
        for line in SUITE.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


class TraceRunTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        if not SUITE.is_file():
            raise unittest.SkipTest(f"no suite file at {SUITE}")
        cls.results = [run_episode(episode) for episode in load_episodes()]

    def test_the_whole_suite_runs(self) -> None:
        self.assertEqual(len(self.results), 60)

    def test_only_the_documented_disagreement_fails_its_goal_predicate(self) -> None:
        failing = {
            result["episode"]
            for result in self.results
            if result["goal_predicate_holds"] is False
        }
        self.assertEqual(failing, TRACE_PREDICATE_DISAGREEMENTS)

    def test_every_step_of_every_trace_succeeds(self) -> None:
        broken = [
            f"{result['episode']}: {failure}"
            for result in self.results
            for failure in result["failures"]
            if failure.startswith("step ") or failure.startswith("trace cannot be built")
        ]
        self.assertEqual(broken, [], "\n".join(broken))

    def test_t2_11_holds_without_being_pinned(self) -> None:
        t2_11 = next(r for r in self.results if r["episode"] == "T2-11")
        self.assertTrue(t2_11["goal_predicate_holds"])

    def test_every_failure_is_the_documented_disagreement(self) -> None:
        unexpected = [
            f"{result['episode']}: {failure}"
            for result in self.results
            if result["episode"] not in TRACE_PREDICATE_DISAGREEMENTS
            for failure in result["failures"]
        ]
        self.assertEqual(unexpected, [], "\n".join(unexpected))
