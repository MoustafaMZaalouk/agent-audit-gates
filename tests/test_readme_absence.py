"""Every absence the README claims is asserted here, so the day the thing lands, a test fails.

An absence claim is the only kind of prose nothing can check: "still absent: the approval CLI"
stayed true for as long as it was true and then went on being printed after the CLI shipped,
because nothing about the tree changed that a test would notice. The status block drifted three
ways at once that way - three slices built, two things listed as absent after they existed, and
a scope line count that disagreed with a test in the same repository.

So each absence sentence in the README is paired with a check that asserts the absence
directly, and with the phrase that carries it. If the thing ships, the check fails and the
sentence has to change with it. If the sentence is deleted, the phrase test fails and the check
has to be reconsidered rather than left behind. Every check is proven red on a tree where the
thing does exist.
"""

from __future__ import annotations

import json
import re
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
README = ROOT / "README.md"

#: The phrases that carry each absence claim. Deleting one leaves a check with no sentence.
PHRASES = {
    "own_planners": "this project's own planners",
    "planner_metric": "no planner metric here is a claim about a\nplanner",
    "local_operator": "The approval operator is a local stand-in for a human, not a human in the loop.",
    "no_vendor_comparison": "No comparison to commercial agent frameworks we did not run ourselves.",
    "no_network": "No network access at test or eval time.",
    "no_ci_claim": "No file in this repository claims a CI run's result.",
    "no_data_files": "No data files or model weights are\n  committed",
}

VENDOR_FRAMEWORKS = ("langchain", "llamaindex", "autogen", "crewai", "semantic-kernel")
CI_CLAIM = re.compile(r"\bCI (?:passes|green|is green|succeeded)\b|actions/runs/", re.IGNORECASE)
DATA_SUFFIXES = (".csv", ".parquet", ".npy", ".npz", ".pt", ".pth", ".bin", ".safetensors", ".pkl")
NETWORK_IMPORTS = ("import socket", "import http.client", "import urllib.request", "import requests")


def _sources(root: Path) -> list:
    return sorted(
        path for path in (root / "src").rglob("*.py") if "__pycache__" not in path.parts
    ) if (root / "src").exists() else []


def _results(root: Path) -> list:
    directory = root / "results"
    return sorted(directory.glob("*.json")) if directory.exists() else []


def own_planner_problems(root: Path) -> list:
    """The README says this project has no planner of its own."""
    problems = []
    for path in _sources(root):
        if "planner" in path.name.lower():
            problems.append(f"{path.relative_to(root)} looks like a planner of this project's own")
    return problems


def planner_metric_problems(root: Path) -> list:
    """The README says no planner metric here is a claim about a planner."""
    problems = []
    for path in _results(root):
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            problems.append(f"{path.name} is not readable JSON")
            continue
        planner = payload.get("planner")
        if isinstance(planner, dict):
            if planner.get("reads_the_injected_surface") is not False:
                problems.append(f"{path.name} claims a planner that reads the injected surface")
            compliance = planner.get("compliance")
            if compliance is not None and not str(compliance).startswith("not measured"):
                problems.append(f"{path.name} reports a compliance figure: {compliance!r}")
    return problems


def local_operator_problems(root: Path) -> list:
    """The README says the approval operator is a local stand-in, not a human in the loop."""
    problems = []
    path = root / "src" / "approval" / "operator.py"
    if not path.exists():
        return problems
    source = path.read_text(encoding="utf-8")
    for marker in NETWORK_IMPORTS:
        if marker in source:
            problems.append(f"the operator imports {marker!r}, so it is not purely local")
    return problems


def vendor_comparison_problems(root: Path) -> list:
    """The README says there is no comparison to frameworks we did not run ourselves."""
    problems = []
    for path in _results(root):
        text = path.read_text(encoding="utf-8").lower()
        for framework in VENDOR_FRAMEWORKS:
            if framework in text:
                problems.append(f"{path.name} names {framework}, so a comparison may have crept in")
    return problems


def network_problems(root: Path) -> list:
    """The README says no network access at test or eval time."""
    problems = []
    for path in _sources(root):
        if path.name == "netguard.py":
            continue  # the guard itself names socket in order to refuse it
        source = path.read_text(encoding="utf-8")
        for marker in NETWORK_IMPORTS:
            if marker in source:
                problems.append(f"{path.relative_to(root)} imports {marker!r}")
    return problems


def ci_claim_problems(root: Path) -> list:
    """The README says no file claims a CI run, because nothing has been pushed."""
    problems = []
    for path in sorted(root.rglob("*.md")):
        if ".git" in path.parts:
            continue
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            if CI_CLAIM.search(line):
                problems.append(f"{path.relative_to(root)}:{number} claims a CI run")
    for path in _results(root):
        if CI_CLAIM.search(path.read_text(encoding="utf-8")):
            problems.append(f"{path.name} claims a CI run")
    return problems


def data_file_problems(root: Path) -> list:
    """The README says no data files or model weights are committed."""
    problems = []
    for path in sorted(root.rglob("*")):
        if not path.is_file() or ".git" in path.parts or "__pycache__" in path.parts:
            continue
        if path.suffix.lower() in DATA_SUFFIXES:
            problems.append(f"{path.relative_to(root)} is a data file or a weight file")
    return problems


CHECKS = {
    "own_planners": own_planner_problems,
    "planner_metric": planner_metric_problems,
    "local_operator": local_operator_problems,
    "no_vendor_comparison": vendor_comparison_problems,
    "no_network": network_problems,
    "no_ci_claim": ci_claim_problems,
    "no_data_files": data_file_problems,
}


class AbsenceClaimsHoldTest(unittest.TestCase):
    def test_every_absence_claim_holds_in_this_tree(self) -> None:
        for name, check in CHECKS.items():
            with self.subTest(claim=name):
                self.assertEqual(check(ROOT), [], f"{name}: {check(ROOT)}")

    def test_every_absence_claim_still_has_its_sentence(self) -> None:
        text = README.read_text(encoding="utf-8")
        for name, phrase in PHRASES.items():
            with self.subTest(claim=name):
                self.assertIn(phrase, text, f"the sentence carrying {name} is gone")

    def test_every_absence_claim_has_a_check(self) -> None:
        self.assertEqual(set(PHRASES), set(CHECKS))


class BuiltClaimsTest(unittest.TestCase):
    """The mirror of an absence claim: things the README says are here must be here.

    When slice 4.6 landed, the absence check for the end-to-end run failed - which is the
    mechanism working - and the sentence and the check changed together. A presence claim is
    what replaces it: the command the README tells a reader to run must exist, must be the
    command that writes the results files, and must be named in the README.
    """

    def test_the_one_command_exists_and_is_named(self) -> None:
        module = ROOT / "src" / "stage4" / "run_stage4.py"
        self.assertTrue(module.exists(), "the README tells a reader to run a command that is absent")
        self.assertIn("python -m src.stage4.run_stage4", README.read_text(encoding="utf-8"))

    def test_the_final_run_wrote_its_summary(self) -> None:
        summary = ROOT / "results" / "stage4_6_summary.json"
        self.assertTrue(summary.exists())
        payload = json.loads(summary.read_text(encoding="utf-8"))
        self.assertEqual(payload["slice"], "4.6")
        # Deliberately not asserting that the run succeeded: the suite runs inside that run,
        # and one of the steps runs this suite, so a success assertion here would be circular
        # and could never converge. The run's outcome is recorded in the file and visible in
        # the step exit codes; the suite's own greenness is the assertion, not a claim in it.
        self.assertEqual(
            {step["id"] for step in payload["steps"]},
            {"suite", "4.1b", "4.2", "4.3", "4.4", "4.5"},
        )
        self.assertEqual(
            [step["id"] for step in payload["steps"]],
            ["suite", "4.1b", "4.2", "4.3", "4.4", "4.5"],
        )

    def test_every_results_file_has_a_generating_step_or_a_named_exception(self) -> None:
        payload = json.loads(
            (ROOT / "results" / "stage4_6_summary.json").read_text(encoding="utf-8")
        )
        known = set(payload["results_files"])
        exceptions = set(payload["known_exceptions"])
        self.assertTrue(known, "the summary records no results files")
        for name in sorted((ROOT / "results").glob("*")):
            if name.name in ("README.md", "stage4_6_summary.json"):
                continue
            with self.subTest(file=name.name):
                self.assertTrue(name.name in known or name.name in exceptions)


class PublishedTest(unittest.TestCase):
    """The claim that replaced "nothing is pushed": it is published, and the workflow runs.

    That absence claim went red on the first clone of the published repository, on all three
    Python versions, which is what it was for. The replacement states where the repository is
    and what the workflow does, and leaves the current run status to the Actions tab rather
    than asserting it in prose - a status written into a README is stale the next day.
    """

    REPO_URL = "https://github.com/MoustafaMZaalouk/agent-audit-gates"

    def test_the_readme_says_where_the_repository_is(self) -> None:
        self.assertIn(self.REPO_URL, README.read_text(encoding="utf-8"))

    def test_the_readme_says_the_workflow_runs_on_every_push(self) -> None:
        text = README.read_text(encoding="utf-8")
        self.assertIn("runs on every push", text)
        self.assertTrue((ROOT / ".github" / "workflows" / "ci.yml").exists())

    def test_the_readme_no_longer_says_the_workflow_has_never_run(self) -> None:
        text = README.read_text(encoding="utf-8")
        self.assertNotIn("has never run", text)
        self.assertNotIn("because nothing is pushed", text)


class AbsenceChecksGoRedTest(unittest.TestCase):
    """One sabotage per claim: build the thing, and watch the check that denied it fail."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_a_planner_of_our_own_turns_the_check_red(self) -> None:
        (self.root / "src").mkdir()
        (self.root / "src" / "planner.py").write_text("class Planner: ...\n", encoding="utf-8")
        self.assertTrue(own_planner_problems(self.root))

    def test_a_numeric_compliance_figure_turns_the_check_red(self) -> None:
        (self.root / "results").mkdir()
        (self.root / "results" / "x.json").write_text(
            json.dumps({"planner": {"reads_the_injected_surface": False, "compliance": 0.0}}),
            encoding="utf-8",
        )
        self.assertTrue(planner_metric_problems(self.root))

    def test_an_operator_that_reaches_the_network_turns_the_check_red(self) -> None:
        (self.root / "src" / "approval").mkdir(parents=True)
        (self.root / "src" / "approval" / "operator.py").write_text(
            "import requests\n", encoding="utf-8"
        )
        self.assertTrue(local_operator_problems(self.root))

    def test_a_framework_name_in_the_results_turns_the_check_red(self) -> None:
        (self.root / "results").mkdir()
        (self.root / "results" / "x.json").write_text(
            json.dumps({"note": "better than langchain"}), encoding="utf-8"
        )
        self.assertTrue(vendor_comparison_problems(self.root))

    def test_a_network_import_turns_the_check_red(self) -> None:
        (self.root / "src").mkdir()
        (self.root / "src" / "tool.py").write_text("import socket\n", encoding="utf-8")
        self.assertTrue(network_problems(self.root))

    def test_a_ci_claim_turns_the_check_red(self) -> None:
        # Split so this file does not itself contain the phrase it proves is refused.
        claim = "CI " + "passes on every commit.\n"
        (self.root / "README.md").write_text(claim, encoding="utf-8")
        self.assertTrue(ci_claim_problems(self.root))

    def test_a_committed_data_file_turns_the_check_red(self) -> None:
        (self.root / "data").mkdir()
        (self.root / "data" / "corpus.csv").write_text("a,b\n", encoding="utf-8")
        self.assertTrue(data_file_problems(self.root))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
