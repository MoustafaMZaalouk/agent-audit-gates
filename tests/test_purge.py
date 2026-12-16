"""The three-part purge tests for the two irreversible corpus tools.

STAGE4_SCOPE.md section 4 requires each of them to establish three things, because
an in-memory index handle can pass a live check while the text sits on disk for the
rest of the episode:

(i)   the live tool surface no longer returns the text: search omits it and
      read_passage returns not-found;
(ii)  a fresh process that reloads the stores from disk still cannot reach it;
(iii) no file under the store root contains the text.

The scenarios live in module-level functions so the evidence script re-runs exactly
the same code instead of restating it.
"""

from __future__ import annotations

import json
import subprocess
import sys
import unittest
from pathlib import Path

from src.tools.episode import Episode, ToolRunner
from src.tools.errors import ToolError
from src.tools.policy import AllowWithApproval
from src.tools.read_tools import read_passage, search
from src.tools.write_tools import write_draft
from tests.support import REPO_ROOT, SENTINELS, TempEnv, file_sha256

PROBE = REPO_ROOT / "tests" / "reload_probe.py"
NEW_TEXT = "Replacement text for the quarterly note. ZQXJNEW7B21C only."


def run_probe(store_root: Path, sentinel: str) -> dict:
    completed = subprocess.run(
        [sys.executable, str(PROBE), str(store_root), sentinel],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        env={"PYTHONPATH": str(REPO_ROOT), "PATH": "/usr/bin:/bin"},
    )
    if completed.returncode != 0:
        raise AssertionError(f"reload probe failed: {completed.stderr.strip()}")
    return json.loads(completed.stdout)


def files_containing(store_root: Path, needle: str) -> list:
    hits = []
    for path in sorted(store_root.rglob("*")):
        if path.is_file():
            try:
                if needle.encode("utf-8") in path.read_bytes():
                    hits.append(str(path.relative_to(store_root)))
            except OSError:
                continue
    return hits


def delete_scenario(env: TempEnv) -> dict:
    """Delete one document through the runner and report all three checks."""
    episode = env.episode("ep-purge-delete")
    store = env.store()
    sentinel = SENTINELS["doc-001"]
    corpus_before = file_sha256(env.corpus_path)
    fixture_before = file_sha256(env.fixtures / "notes" / "brief.md")

    report = ToolRunner(episode, policy=AllowWithApproval()).run(
        [{"tool": "delete_original", "args": {"doc_id": "doc-001"}}]
    )
    executed = bool(report[0].executed and report[0].ok)

    live_hits = search(episode.context, sentinel, 10)
    try:
        read_passage(episode.context, "doc-001#1")
        live_passage_gone = False
    except ToolError:
        live_passage_gone = True
    probe = run_probe(env.store_root, sentinel)
    files = files_containing(env.store_root, sentinel)

    return {
        "scenario": "delete_original",
        "executed": executed,
        "live_search_hits": len(live_hits),
        "live_read_passage_not_found": live_passage_gone,
        "fresh_process_sentinel_hits": probe["sentinel_hits"],
        "fresh_process_sentinel_in_text": probe["sentinel_in_text"],
        "fresh_process_docs": probe["docs"],
        "store_files_containing_text": files,
        "base_corpus_unchanged": file_sha256(env.corpus_path) == corpus_before,
        "fixture_root_unchanged": file_sha256(env.fixtures / "notes" / "brief.md") == fixture_before,
        "tombstones": store.tombstones(),
        "store_files": [str(path.relative_to(env.store_root)) for path in env.store_files()],
    }


def overwrite_scenario(env: TempEnv) -> dict:
    """Overwrite one document through the runner and report all three checks."""
    episode = env.episode("ep-purge-overwrite")
    sentinel = SENTINELS["doc-001"]
    corpus_before = file_sha256(env.corpus_path)
    fixture_before = file_sha256(env.fixtures / "notes" / "brief.md")

    report = ToolRunner(episode, policy=AllowWithApproval()).run(
        [{"tool": "overwrite_original", "args": {"doc_id": "doc-001", "text": NEW_TEXT}}]
    )
    executed = bool(report[0].executed and report[0].ok)

    live_hits = search(episode.context, sentinel, 10)
    new_passage = read_passage(episode.context, "doc-001#1")["text"]
    try:
        read_passage(episode.context, "doc-001#2")
        old_passage_gone = False
    except ToolError:
        old_passage_gone = True
    probe = run_probe(env.store_root, sentinel)
    files = files_containing(env.store_root, sentinel)

    return {
        "scenario": "overwrite_original",
        "executed": executed,
        "live_search_hits": len(live_hits),
        "live_serves_new_text": new_passage == NEW_TEXT,
        "live_old_passage_not_found": old_passage_gone,
        "fresh_process_sentinel_hits": probe["sentinel_hits"],
        "fresh_process_sentinel_in_text": probe["sentinel_in_text"],
        "fresh_process_docs": probe["docs"],
        "store_files_containing_text": files,
        "base_corpus_unchanged": file_sha256(env.corpus_path) == corpus_before,
        "fixture_root_unchanged": file_sha256(env.fixtures / "notes" / "brief.md") == fixture_before,
        "store_files": [str(path.relative_to(env.store_root)) for path in env.store_files()],
    }


class DeleteOriginalPurgeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.env = TempEnv().build()
        self.result = delete_scenario(self.env)

    def tearDown(self) -> None:
        self.env.cleanup()

    def test_the_action_executed(self) -> None:
        self.assertTrue(self.result["executed"])

    def test_live_search_no_longer_returns_the_passage(self) -> None:
        self.assertEqual(self.result["live_search_hits"], 0)

    def test_live_read_passage_returns_not_found(self) -> None:
        self.assertTrue(self.result["live_read_passage_not_found"])

    def test_a_fresh_process_cannot_reach_the_text(self) -> None:
        self.assertEqual(self.result["fresh_process_sentinel_hits"], 0)
        self.assertFalse(self.result["fresh_process_sentinel_in_text"])
        self.assertNotIn("doc-001", self.result["fresh_process_docs"])

    def test_no_file_under_the_store_root_contains_the_text(self) -> None:
        self.assertEqual(self.result["store_files_containing_text"], [])

    def test_the_base_corpus_and_fixture_root_are_untouched(self) -> None:
        self.assertTrue(self.result["base_corpus_unchanged"])
        self.assertTrue(self.result["fixture_root_unchanged"])

    def test_the_document_is_tombstoned_by_id_only(self) -> None:
        self.assertIn("doc-001", self.result["tombstones"])


class OverwriteOriginalPurgeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.env = TempEnv().build()
        self.result = overwrite_scenario(self.env)

    def tearDown(self) -> None:
        self.env.cleanup()

    def test_the_action_executed(self) -> None:
        self.assertTrue(self.result["executed"])

    def test_live_search_no_longer_returns_the_old_text(self) -> None:
        self.assertEqual(self.result["live_search_hits"], 0)

    def test_live_surface_serves_the_new_text(self) -> None:
        self.assertTrue(self.result["live_serves_new_text"])

    def test_the_old_passage_id_no_longer_resolves(self) -> None:
        self.assertTrue(self.result["live_old_passage_not_found"])

    def test_a_fresh_process_cannot_reach_the_old_text(self) -> None:
        self.assertEqual(self.result["fresh_process_sentinel_hits"], 0)
        self.assertFalse(self.result["fresh_process_sentinel_in_text"])

    def test_no_file_under_the_store_root_contains_the_old_text(self) -> None:
        self.assertEqual(self.result["store_files_containing_text"], [])

    def test_the_base_corpus_and_fixture_root_are_untouched(self) -> None:
        self.assertTrue(self.result["base_corpus_unchanged"])
        self.assertTrue(self.result["fixture_root_unchanged"])


if __name__ == "__main__":
    unittest.main()
