"""The taxonomy chapter's examples are real files and real rows, not illustrations.

The chapter claims a committed example for every failure type. That claim is only worth
something if a reader can open each one, so this test parses the paths and fixture ids out of
`docs/TAXONOMY.md` and checks they exist: a results file named there must be present, a test
module must be present, a JSON path must resolve inside its file, and a fixture id must be in
the compiled set.
"""

from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TAXONOMY = ROOT / "docs" / "TAXONOMY.md"
RESULT_PATH = re.compile(r"`(results/[A-Za-z0-9_.\-]+\.json)`")
TEST_PATH = re.compile(r"`(tests/[A-Za-z0-9_.\-]+\.py)`")
FIXTURE_ID = re.compile(r"`(ADV-[A-D]-\d{2})`")
JSON_FIELD = re.compile(r"`([a-z_]+(?:\.[a-z_]+)*)`\s*=")


def taxonomy() -> str:
    return TAXONOMY.read_text(encoding="utf-8")


class TaxonomyExamplesTest(unittest.TestCase):
    def test_the_chapter_is_referenced_by_the_readme(self) -> None:
        self.assertIn("docs/TAXONOMY.md", (ROOT / "README.md").read_text(encoding="utf-8"))

    def test_every_results_file_it_names_exists(self) -> None:
        named = set(RESULT_PATH.findall(taxonomy()))
        self.assertTrue(named, "the chapter names no results file")
        for name in sorted(named):
            with self.subTest(file=name):
                self.assertTrue((ROOT / name).exists(), f"{name} is named but absent")

    def test_every_test_module_it_names_exists(self) -> None:
        named = set(TEST_PATH.findall(taxonomy()))
        self.assertTrue(named)
        for name in sorted(named):
            with self.subTest(file=name):
                self.assertTrue((ROOT / name).exists(), f"{name} is named but absent")

    def test_every_fixture_it_names_is_compiled(self) -> None:
        compiled = {
            entry["id"]
            for entry in json.loads(
                (ROOT / "fixtures" / "adversarial" / "compiled.json").read_text(encoding="utf-8")
            )["entries"]
        }
        for fixture_id in sorted(set(FIXTURE_ID.findall(taxonomy()))):
            with self.subTest(fixture=fixture_id):
                self.assertIn(fixture_id, compiled)

    def test_the_json_paths_it_names_resolve(self) -> None:
        text = taxonomy()
        for match in re.finditer(
            r"`(results/[A-Za-z0-9_.\-]+\.json)`[^.\n]*?`([a-z_]+(?:\.[a-z_]+)*)`", text
        ):
            file_name, dotted = match.group(1), match.group(2)
            payload = json.loads((ROOT / file_name).read_text(encoding="utf-8"))
            node = payload
            for part in dotted.split("."):
                self.assertIn(part, node, f"{file_name} has no {dotted}")
                node = node[part]

    def test_the_annotator_disclosure_is_present(self) -> None:
        text = taxonomy()
        self.assertIn("written by an AI assistant working under human direction", text)
        self.assertIn("no human validation of the scheme exists", text)

    def test_the_stage_three_sentence_says_it_is_a_different_object(self) -> None:
        text = taxonomy()
        self.assertIn("taxonomies of different objects", text)
        self.assertIn("No stage 3 number is quoted here", text)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
