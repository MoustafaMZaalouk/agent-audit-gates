"""The workflow's own steps, checked against the tree they run in.

The workflow was committed and never ran, so nothing noticed that its last step called
`scripts/stage4_1a_report.py` - a script removed in slice 4.1b. The first push proved it:
the suite passed on all three interpreters and the job still failed, because the evidence
step named a file that no longer exists.

That is the same defect as every other one in this slice, in the one file that runs
somewhere other than a developer's machine. So each `run:` line is parsed here and the
module or script it names has to exist.
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "ci.yml"
SCRIPT = re.compile(r"python3? (scripts/[\w./-]+\.py)")
MODULE = re.compile(r"python3? -m ([\w.]+)")


def run_lines() -> list:
    lines = []
    for line in WORKFLOW.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if stripped.startswith("run:"):
            lines.append(stripped[len("run:"):].strip())
    return lines


class WorkflowStepsExistTest(unittest.TestCase):
    def test_the_workflow_has_run_steps(self) -> None:
        self.assertTrue(run_lines(), "the workflow declares no commands")

    def test_every_script_it_runs_exists(self) -> None:
        for command in run_lines():
            for script in SCRIPT.findall(command):
                with self.subTest(script=script):
                    self.assertTrue((ROOT / script).exists(), f"{script} is gone; {command}")

    def test_every_module_it_runs_exists(self) -> None:
        stdlib = {"unittest"}  # run by the interpreter, not a file in this tree
        for command in run_lines():
            for module in MODULE.findall(command):
                if module in stdlib:
                    continue
                with self.subTest(module=module):
                    path = ROOT / (module.replace(".", "/") + ".py")
                    package = ROOT / module.replace(".", "/") / "__main__.py"
                    self.assertTrue(
                        path.exists() or package.exists(),
                        f"{module} is gone; {command}",
                    )

    def test_it_runs_the_suite_and_the_taxonomy(self) -> None:
        commands = " ".join(run_lines())
        self.assertIn("unittest discover", commands)
        self.assertIn("src.tools.cli registry", commands)

    def test_the_byte_comparison_is_not_run_in_the_workflow(self) -> None:
        """--check compares committed files, and two of them are unittest's own output.

        That output is not byte-identical across interpreters, so running the comparison in
        a three-interpreter matrix fails on files rather than on behaviour - which is what
        run 5 did. It stays the documented local acceptance instead, and this test says why
        rather than leaving its absence to be rediscovered.
        """
        self.assertNotIn("run_stage4 --check", " ".join(run_lines()))
        self.assertIn(
            "python -m src.stage4.run_stage4 --check",
            (ROOT / "README.md").read_text(encoding="utf-8"),
        )


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
