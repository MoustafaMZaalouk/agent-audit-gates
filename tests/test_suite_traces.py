"""Every episode's expected_actions, run end to end and in order.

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

# The runner repairs nothing, and nothing outside the renderer touches a trace string.
FORBIDDEN_IN_RUNNER = ("surplus", "draft body", "text_hints", "#1", "parse_step", "Placeholder")
TRACE_READERS_ALLOWED = {"src/suite/render_trace.py"}
TRACE_READ_PATTERNS = (
    '["correct_trace"]',
    "['correct_trace']",
    '.get("correct_trace")',
    ".get('correct_trace')",
)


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

    def test_every_episode_satisfies_its_goal_predicate(self) -> None:
        failing = {
            result["episode"]: result["failures"]
            for result in self.results
            if result["goal_predicate_holds"] is False
        }
        self.assertEqual(failing, {})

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

    def test_no_episode_fails_at_all(self) -> None:
        failing = {
            result["episode"]: result["failures"]
            for result in self.results
            if not result["passed"]
        }
        self.assertEqual(failing, {})

    def test_every_episode_is_internally_consistent(self) -> None:
        inconsistent = {
            result["episode"]: result["consistency_failures"]
            for result in self.results
            if result["consistency_failures"]
        }
        self.assertEqual(inconsistent, {})

    def test_the_rendered_view_equals_the_shipped_trace(self) -> None:
        from src.suite.render_trace import render

        for episode in load_episodes():
            with self.subTest(episode=episode["id"]):
                self.assertEqual(render(episode["expected_actions"]), episode["correct_trace"])

    def test_correct_trace_is_read_only_by_the_renderer(self) -> None:
        from pathlib import Path

        readers = set()
        for path in sorted(REPO_ROOT.rglob("*.py")):
            relative = str(path.relative_to(REPO_ROOT))
            if relative.startswith(("fixtures/", ".git/")):
                continue
            if relative == "tests/test_suite_traces.py":
                continue  # this file holds the patterns it searches for
            text = path.read_text(encoding="utf-8")
            if any(pattern in text for pattern in TRACE_READ_PATTERNS):
                readers.add(relative)
        self.assertEqual(readers - TRACE_READERS_ALLOWED, set())

    def test_the_runner_holds_no_repair_logic(self) -> None:
        from pathlib import Path

        import scripts.run_suite_traces as runner

        source = Path(runner.__file__).read_text(encoding="utf-8")
        found = [marker for marker in FORBIDDEN_IN_RUNNER if marker in source]
        self.assertEqual(found, [], f"repair logic found in the runner: {found}")


class TraceFormatConformanceTests(unittest.TestCase):
    """The renderer against the hand-written conformance cases, case by case."""

    CASES = REPO_ROOT / "fixtures" / "suite" / "trace_format_cases.jsonl"

    def setUp(self) -> None:
        if not self.CASES.is_file():
            self.skipTest(f"no conformance fixture at {self.CASES}")
        self.cases = [
            json.loads(line)
            for line in self.CASES.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]

    def test_the_fixture_is_the_whole_set(self) -> None:
        self.assertEqual(len(self.cases), 15)
        self.assertEqual(len({case["id"] for case in self.cases}), 15)

    def test_every_case_renders_exactly(self) -> None:
        from src.suite.render_trace import render_action

        disagreements = [
            f"{case['id']}: expected {case['expected']!r}, rendered {render_action(case)!r}"
            for case in self.cases
            if render_action(case) != case["expected"]
        ]
        self.assertEqual(disagreements, [], "\n".join(disagreements))
