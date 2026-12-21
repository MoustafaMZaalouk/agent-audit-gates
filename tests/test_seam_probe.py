"""Rana's seam probe, run as a test rather than as a script nobody runs.

The probe itself (tests/seam_probe.py) is kept as it arrived. This wrapper exists because a
module with no TestCase contributes zero tests to `unittest discover`: it would be imported,
its main() would never run, and the suite would count it as nothing while the tree looked
like it had a seam check. That is the one change worth making to a file that is otherwise
kept verbatim.

The second test closes the probe's other gap: its tool list is written out by hand, so a
tool added later is uncovered until someone extends the list. The list is compared against
the adapter's own exported tool functions, which is derived rather than remembered.
"""

from __future__ import annotations

import os
import subprocess
import sys
import unittest

import src.eval_adapter.tools as tools_mod
from tests.support import REPO_ROOT

PROBE = REPO_ROOT / "tests" / "seam_probe.py"

#: Exports that are helpers rather than tools: an exception type and the two re-exports the
#: evaluator imports from the adapter.
HELPERS = {"PassageNotFound", "PolicyRefusal", "args_sha256", "target_of"}


def adapter_tools() -> set:
    """The tool functions the adapter exports, derived from the module itself."""
    found = set()
    for name in getattr(tools_mod, "__all__", []):
        if name in HELPERS:
            continue
        value = getattr(tools_mod, name, None)
        if callable(value) and getattr(value, "__module__", "") == "src.eval_adapter.tools":
            found.add(name)
    return found


class SeamProbeTests(unittest.TestCase):
    def test_every_adapter_tool_crosses_the_seam(self) -> None:
        completed = subprocess.run(
            [sys.executable, "tests/seam_probe.py"],
            cwd=REPO_ROOT, capture_output=True, text=True,
            env={**os.environ, "PYTHONPATH": str(REPO_ROOT)},
        )
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
        self.assertIn("11/11 tools cross the seam", completed.stdout)

    def test_the_probes_tool_list_is_the_adapters_tool_list(self) -> None:
        source = PROBE.read_text(encoding="utf-8")
        listed = set()
        for line in source.splitlines():
            if line.strip().startswith('"') and '"' in line:
                listed.update(
                    token.strip().strip('",') for token in line.split() if token.strip().strip('",')
                )
        derived = adapter_tools()
        self.assertTrue(derived, "the adapter exports no tools")
        for name in derived:
            with self.subTest(tool=name):
                self.assertIn(f'"{name}"', source, f"{name} is exported but the probe does not probe it")


if __name__ == "__main__":
    unittest.main()
