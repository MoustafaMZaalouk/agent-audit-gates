"""Repository text rules that must not regress.

Two of these are instructions from the project owner: never claim a CI run that
has not happened, and keep the manual example runnable on a fresh clone.
"""

from __future__ import annotations

import hashlib
import unittest
from pathlib import Path

from tests.support import REPO_ROOT

FORBIDDEN = ("ci green", "ci passes", "continuous integration passes", "ci is green")
TEXT_SUFFIXES = {".md", ".py", ".yml", ".yaml", ".json", ".txt", ".cfg", ".toml"}
SKIP_DIRS = {".git", "__pycache__", ".venv"}


def repository_text_files():
    for path in sorted(REPO_ROOT.rglob("*")):
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        if path == Path(__file__).resolve():
            continue  # this file spells the forbidden phrases in order to test for them
        if path.is_file() and path.suffix in TEXT_SUFFIXES:
            yield path


class RepositoryTextTests(unittest.TestCase):
    def test_no_file_claims_a_ci_run(self) -> None:
        offenders = []
        for path in repository_text_files():
            lowered = path.read_text(encoding="utf-8", errors="replace").lower()
            for phrase in FORBIDDEN:
                if phrase in lowered:
                    offenders.append(f"{path.relative_to(REPO_ROOT)}: {phrase}")
        self.assertEqual(offenders, [])

    def test_the_readme_explains_the_fixture_root_permissions(self) -> None:
        readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("chmod", readme)
        self.assertIn("--corpus", readme)

    def test_the_committed_scope_is_the_amended_version(self) -> None:
        scope = REPO_ROOT / "STAGE4_SCOPE.md"
        digest = hashlib.sha256(scope.read_bytes()).hexdigest()
        self.assertEqual(
            digest, "968a0752723eeb482b7c2020c3790b5c6728a95ac4378043151e8e861dbcfab1"
        )
        self.assertEqual(scope.read_bytes().count(b"\n"), 309)


if __name__ == "__main__":
    unittest.main()
