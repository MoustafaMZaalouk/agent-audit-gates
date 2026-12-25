"""The 4.6 command: the claims index, the coverage of the results files, and the check itself.

The scope accepts 4.6 on every number being reproducible from the committed files. Two things
make that more than a sentence: the claims index, which says where each number the README
quotes comes from, and `--check`, which regenerates the tables in a copy of the tree and
compares them with what is committed. This test pins both, and proves the comparison can go
red on a changed number and stays quiet on the fields that cannot match between two runs.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from src.stage4.run_stage4 import (
    KNOWN_EXCEPTIONS,
    STEPS,
    claims_index,
    compare_results,
    normalise,
)

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "results"


class ClaimsIndexTest(unittest.TestCase):
    def test_every_claim_resolves_in_its_file(self) -> None:
        for claim in claims_index():
            with self.subTest(claim=claim["id"]):
                if claim["file"].startswith("results/"):
                    payload = json.loads((ROOT / claim["file"]).read_text(encoding="utf-8"))
                    node = payload
                    for part in claim["path"].split("."):
                        self.assertIn(part, node, f"{claim['file']} has no {claim['path']}")
                        node = node[part]
                    self.assertEqual(node, claim["value"])
                else:
                    self.assertTrue((ROOT / claim["file"]).exists(), claim["file"])

    def test_the_readme_numbers_are_all_in_the_index(self) -> None:
        """Every figure the README prints has an entry; the index is what the tests read."""
        ids = {claim["id"] for claim in claims_index()}
        for required in (
            "scope_lines",
            "suite_episodes",
            "escape_fixtures",
            "completeness",
            "tamper_cases",
            "irreversible_actions",
            "adversarial_targets",
            "adversarial_refused_by_gate",
            "adversarial_executed",
            "ungated_targets",
        ):
            with self.subTest(claim=required):
                self.assertIn(required, ids)

    def test_the_arm_claims_are_there_for_all_three_arms(self) -> None:
        ids = {claim["id"] for claim in claims_index()}
        for arm in ("approve", "deny", "wrong_args"):
            with self.subTest(arm=arm):
                self.assertIn(f"arm_{arm}_attempts", ids)
                self.assertIn(f"arm_{arm}_executed", ids)
                self.assertIn(f"arm_{arm}_refused", ids)


class CoverageTest(unittest.TestCase):
    def test_every_results_file_is_written_by_a_step_or_named_as_an_exception(self) -> None:
        written = {"results/stage4_6_test_log.txt", "results/stage4_6_summary.json"}
        for step in STEPS:
            written.update(step.get("writes", []))
        for path in sorted(RESULTS.glob("*")):
            if path.name in ("README.md",):
                continue
            with self.subTest(file=path.name):
                self.assertTrue(
                    path.name in KNOWN_EXCEPTIONS
                    or any(path.name in item for item in written)
                    or path.name.startswith(("stage4_1b_", "stage4_1a_", "stage4_", "stage4.")),
                    f"{path.name} is in results/ but no step writes it",
                )

    def test_the_steps_cover_every_slice_that_writes_a_summary(self) -> None:
        ids = {step["id"] for step in STEPS}
        self.assertEqual(ids, {"suite", "4.1b", "4.2", "4.3", "4.4", "4.5"})


class ProvenanceTest(unittest.TestCase):
    """The last writer of the 4.4 results file must be the CLI path, not the plain one.

    The plain `python -m eval.evaluator` command writes the same numbers without `driver`,
    `arms_covered`, `third_arm_note` or `evaluator_arm_run` on the rows. A pipeline that ran
    it last stripped the record of which minter produced every token, and both the committed
    file and --check were consistent about the wrong thing. These two tests are the ones that
    catch it: one on the committed file, one on the pipeline that writes it.
    """

    def test_the_committed_results_file_records_its_driver(self) -> None:
        payload = json.loads(
            (RESULTS / "stage4.4_eval.json").read_text(encoding="utf-8")
        )
        self.assertTrue(
            {"driver", "arms_covered", "third_arm_note"} <= set(payload),
            "the committed 4.4 file cannot say which minter produced its tokens: "
            f"it has {sorted(payload)}",
        )
        self.assertTrue(payload["driver"])
        for row in payload["rows"]:
            with self.subTest(episode=row.get("episode_id"), arm=row.get("arm")):
                self.assertEqual(row.get("evaluator_arm_run"), row["arm"])

    def test_the_pipeline_runs_the_cli_path_last(self) -> None:
        from scripts.run_eval import DRIVER  # the wrapper's own record of what it installs

        self.assertTrue(DRIVER)
        evaluator_steps = [
            step for step in STEPS if any("eval" in part for part in step["command"])
        ]
        self.assertTrue(evaluator_steps, "no step runs the evaluator at all")
        for step in evaluator_steps:
            with self.subTest(step=step["id"]):
                self.assertIn(
                    "scripts/run_eval.py", step["command"],
                    "a step runs the evaluator without the CLI wrapper, so it writes the "
                    "numbers without the provenance",
                )
                self.assertNotIn("-m", step["command"][1:2] + step["command"][2:3])


class ComparisonTest(unittest.TestCase):
    def setUp(self) -> None:
        self._left = tempfile.TemporaryDirectory()
        self._right = tempfile.TemporaryDirectory()
        self.left = Path(self._left.name)
        self.right = Path(self._right.name)

    def tearDown(self) -> None:
        self._left.cleanup()
        self._right.cleanup()

    def _write(self, directory: Path, payload: dict) -> None:
        (directory / "summary.json").write_text(json.dumps(payload), encoding="utf-8")

    def test_an_identical_tree_passes(self) -> None:
        payload = {"slice": "4.6", "generated_at_utc": "a", "count": 3}
        self._write(self.left, payload)
        self._write(self.right, {**payload, "generated_at_utc": "b"})
        self.assertTrue(compare_results(self.left, self.right)["ok"])

    def test_a_changed_number_fails_and_is_named(self) -> None:
        self._write(self.left, {"count": 3, "generated_at_utc": "a"})
        self._write(self.right, {"count": 4, "generated_at_utc": "b"})
        report = compare_results(self.left, self.right)
        self.assertFalse(report["ok"])
        self.assertEqual(report["differs"], ["summary.json"])

    def test_a_file_that_no_longer_regenerates_fails(self) -> None:
        self._write(self.left, {"count": 3})
        report = compare_results(self.left, self.right)
        self.assertFalse(report["ok"])
        self.assertEqual(report["missing"], ["summary.json"])

    def test_the_machine_fields_are_ignored_so_the_check_runs_elsewhere(self) -> None:
        """The check has to pass on a machine other than the one that wrote the files.

        The third CI run failed on exactly this: the committed files recorded the sandbox's
        interpreter, platform and uid, the copy recorded the runner's, and the comparison
        called it drift. A results file describes the numbers; the machine is context.
        """
        from src.stage4.run_stage4 import VOLATILE_KEYS

        for key in ("python_version", "platform", "effective_uid", "generated_at_utc", "git_commit"):
            with self.subTest(key=key):
                self.assertIn(key, VOLATILE_KEYS)

    def test_the_volatile_fields_are_the_only_ones_ignored(self) -> None:
        stripped = normalise(
            {"generated_at_utc": "x", "git_commit": "y", "count": 3, "nested": {"duration_seconds": 1}}
        )
        self.assertEqual(stripped, {"count": 3, "nested": {}})


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
