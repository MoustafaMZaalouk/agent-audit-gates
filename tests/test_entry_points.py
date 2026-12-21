"""The commands the README tells a reader to run, run.

A documented command that does not work is worse than no documentation, so the two
working entry points are executed here, the documented strings are checked against the
READMEs, and the one path that does not work is pinned with the reason it does not.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests.support import REPO_ROOT

DOCUMENTED = "python -m eval.evaluator --suite fixtures/suite/episodes.jsonl --out results"
WRAPPER = "python scripts/run_eval.py"
ENV = {**os.environ, "PYTHONPATH": str(REPO_ROOT)}


def run(args: list, cwd: Path = REPO_ROOT) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable] + args, cwd=cwd, capture_output=True, text=True, env=ENV
    )


class DocumentedCommandTests(unittest.TestCase):
    def test_the_wrapper_is_the_command_both_readmes_tell_a_reader_to_run(self) -> None:
        """The two entry points are not equivalent, so the READMEs must not say they are.

        The wrapper records which minter produced every token; the plain command writes the
        same numbers without that record. Both work, and only one of them leaves evidence.
        """
        for name in ("README.md", "results/README.md"):
            with self.subTest(file=name):
                text = (REPO_ROOT / name).read_text(encoding="utf-8")
                self.assertIn(WRAPPER, text)
                self.assertIn(DOCUMENTED, text, "the vendored entry point must still be documented")
                self.assertIn("provenance", text.lower())

    def test_the_committed_results_file_carries_the_provenance(self) -> None:
        payload = json.loads(
            (REPO_ROOT / "results" / "stage4.4_eval.json").read_text(encoding="utf-8")
        )
        self.assertTrue({"driver", "driver_note", "arms_covered", "third_arm_note"} <= set(payload))
        self.assertTrue(all(row.get("evaluator_arm_run") == row["arm"] for row in payload["rows"]))

    def test_the_documented_command_runs(self) -> None:
        out = Path(tempfile.mkdtemp()) / "out"
        completed = run(
            ["-m", "eval.evaluator", "--suite", "fixtures/suite/episodes.jsonl",
             "--out", str(out), "--limit", "1"]
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        payload = json.loads((out / "stage4.4_eval.json").read_text(encoding="utf-8"))
        self.assertEqual(payload["episodes"], 1)
        self.assertEqual(payload["suite_version"], "v7")

    def test_the_wrapper_needs_no_arguments_beyond_an_output_directory(self) -> None:
        out = Path(tempfile.mkdtemp()) / "out"
        completed = run(["scripts/run_eval.py", "--limit", "1", "--out", str(out)])
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertTrue((out / "stage4.4_eval.json").is_file())

    def test_the_rows_say_which_evaluator_arm_ran(self) -> None:
        out = Path(tempfile.mkdtemp()) / "out"
        completed = run(["scripts/run_eval.py", "--limit", "1", "--out", str(out)])
        self.assertEqual(completed.returncode, 0, completed.stderr)
        payload = json.loads((out / "stage4.4_eval.json").read_text(encoding="utf-8"))
        self.assertEqual(payload["arms_covered"], ["approve", "deny"])
        self.assertTrue(payload["third_arm_note"])
        self.assertTrue(all(row.get("evaluator_arm_run") == row["arm"] for row in payload["rows"]))

    def test_the_wrapper_fills_in_the_suite_it_was_not_given(self) -> None:
        out = Path(tempfile.mkdtemp()) / "out"
        completed = run(["scripts/run_eval.py", "--limit", "1", "--out", str(out)])
        payload = json.loads((out / "stage4.4_eval.json").read_text(encoding="utf-8"))
        self.assertEqual(payload["suite_path"], "fixtures/suite/episodes.jsonl")
        self.assertEqual(completed.returncode, 0)

    def test_running_the_vendored_file_as_a_script_still_fails(self) -> None:
        """Pinned so nobody 'fixes' it quietly and leaves the README describing a ghost.

        The file is vendored byte-identical, so the fix belongs in the entry points that
        are ours. If this test starts failing, the vendored file changed and the pin in
        eval/VENDORED.json has to be re-argued, not just updated.
        """
        completed = subprocess.run(
            [sys.executable, "eval/evaluator.py", "--suite", "fixtures/suite/episodes.jsonl",
             "--limit", "1", "--out", tempfile.mkdtemp()],
            cwd=REPO_ROOT, capture_output=True, text=True,
            env={"PATH": "/usr/bin:/bin", "HOME": os.environ.get("HOME", "/tmp")},
        )
        self.assertNotEqual(completed.returncode, 0)
        self.assertIn("stage4", completed.stderr)

    def test_the_readme_says_which_command_works(self) -> None:
        text = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("python scripts/run_eval.py", text)
        self.assertIn("python eval/evaluator.py", text)


if __name__ == "__main__":
    unittest.main()
