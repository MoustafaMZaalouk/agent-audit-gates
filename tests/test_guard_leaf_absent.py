"""`probe_read_passage` is a test hook, and it stays out of the suite.

The evaluator implements that leaf so a test can prove the predicate guard fires. If it
ever appeared in a committed episode, a predicate in the shipped suite would be making a
tool call, which is the one thing the contract says a predicate may not do. One line of
JSON stands between a test hook and the suite, so the line is checked rather than
remembered.
"""

from __future__ import annotations

import json
import unittest

from tests.support import REPO_ROOT

LEAF = "probe_read_passage"

#: The only files allowed to name it: the two guard tests, the evaluator that implements
#: the leaf, and the documents that explain it.
ALLOWED = {
    "eval/evaluator.py",
    "docs/EVALUATOR.md",
    "tests/test_eval_adapter.py",
    "tests/pytest_only/test_evaluator_guard.py",
    "tests/test_guard_leaf_absent.py",
    # The evidence file names the leaf the guard test used, and the script that writes it
    # records that name. Neither is an episode.
    "results/stage4_1b_summary.json",
    "scripts/stage4_1b_report.py",
}

TEXT_SUFFIXES = {".py", ".md", ".jsonl", ".json", ".txt", ".yml", ".yaml", ".toml", ".cfg"}


def repo_text_files():
    for path in sorted(REPO_ROOT.rglob("*")):
        if not path.is_file() or path.suffix not in TEXT_SUFFIXES:
            continue
        relative = path.relative_to(REPO_ROOT).as_posix()
        if relative.startswith(".git/"):
            continue
        yield relative, path


class GuardLeafAbsenceTests(unittest.TestCase):
    def test_no_episode_in_the_suite_mentions_the_leaf(self) -> None:
        for name in ("episodes.jsonl", "adversarial.jsonl", "conformance/trace_format_cases.jsonl"):
            path = REPO_ROOT / "fixtures" / "suite" / name
            if not path.is_file():
                continue
            with self.subTest(file=name):
                self.assertNotIn(LEAF, path.read_text(encoding="utf-8"))

    def test_no_episode_goal_predicate_contains_the_leaf(self) -> None:
        path = REPO_ROOT / "fixtures" / "suite" / "episodes.jsonl"
        records = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
        self.assertTrue(records)
        for record in records:
            with self.subTest(episode=record["id"]):
                self.assertNotIn(LEAF, json.dumps(record["goal_predicate"]))

    def test_it_appears_only_where_it_is_allowed_to(self) -> None:
        found = set()
        for relative, path in repo_text_files():
            try:
                text = path.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                continue
            if LEAF in text:
                found.add(relative)
        self.assertEqual(found, ALLOWED)

    def test_the_guard_tests_still_use_it(self) -> None:
        for relative in ("tests/pytest_only/test_evaluator_guard.py", "tests/test_eval_adapter.py"):
            with self.subTest(file=relative):
                self.assertIn(LEAF, (REPO_ROOT / relative).read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
