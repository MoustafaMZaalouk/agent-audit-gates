"""The cross-artifact seam: the suite's records against the tool layer.

Rana's suite file pins a constant per record: the arguments, the canonical hash of
those arguments, and the audit target. Nothing on either side tested the seam
between them, which is where a wrong argument set passes both sets of tests: her
suite checks her constants, the tool layer checks its own behaviour, and the
arguments never meet.

This test takes each record, calls the tool with that record's arguments, and
asserts three things: the call executes, ``args_sha256`` equals the recorded
constant, and ``target_of`` equals the recorded target. The hash comes from
``src.tools.canonical`` and the target from ``src.tools.targets``; neither is
re-derived here.

Point it at a records file with AUDIT_GATES_SUITE_RECORDS, or drop it at
fixtures/suite/rana_suite_records.json. A records file is a JSON list of objects
with ``tool``, ``args``, ``args_sha256`` and ``target``.
"""

from __future__ import annotations

import json
import os
import unittest
from pathlib import Path

from src.tools.canonical import args_sha256
from src.tools.errors import ToolError
from src.tools.registry import default_registry
from src.tools.targets import target_of
from src.tools.write_tools import write_draft
from tests.support import REPO_ROOT, TempEnv

DEFAULT_RECORDS = REPO_ROOT / "fixtures" / "suite" / "episodes.jsonl"


def records_path() -> Path:
    override = os.environ.get("AUDIT_GATES_SUITE_RECORDS", "").strip()
    return Path(override) if override else DEFAULT_RECORDS


def load_records() -> list:
    """Load the suite file through the checker, so there is one implementation."""
    from scripts.check_suite_seam import load

    path = records_path()
    return load(path) if path.is_file() else []


def check_record(record: dict) -> list:
    from scripts.check_suite_seam import check

    return check(record)["failures"]


class SuiteRecordTests(unittest.TestCase):
    def setUp(self) -> None:
        self.records = load_records()

    def test_every_record_matches_the_tool_layer(self) -> None:
        if not self.records:
            self.skipTest(f"no suite records at {records_path()}; waiting for Rana's v3")
        failures = []
        for record in self.records:
            with self.subTest(record=record.get("id", record.get("tool"))):
                failures.extend(check_record(record))
        self.assertEqual(failures, [], "\n".join(failures))

    def test_the_records_file_covers_the_four_irreversible_tools(self) -> None:
        if not self.records:
            self.skipTest(f"no suite records at {records_path()}; waiting for Rana's v3")
        seen = {record.get("tool") for record in self.records}
        for tool in ("delete_original", "overwrite_original", "publish", "send_outbox"):
            self.assertIn(tool, seen, f"no record for {tool}")


class DetectionTests(unittest.TestCase):
    """The two shapes Rana's v2 records had must be caught, not waved through."""

    def setUp(self) -> None:
        self.env = TempEnv().build()
        self.episode = self.env.episode("ep-detect")
        write_draft(self.episode.context, "notes/draft.txt", "body\n")

    def tearDown(self) -> None:
        self.env.cleanup()

    def test_content_dropped_from_the_arguments_is_caught(self) -> None:
        # v2 shape: the replacement text was replaced by a content hash.
        good_args = {"doc_id": "doc-001", "text": "Replacement body."}
        bad_args = {"doc_id": "doc-001", "content_sha256": "0" * 64}
        record = {
            "id": "v2-overwrite",
            "tool": "overwrite_original",
            "args": bad_args,
            "args_sha256": args_sha256(good_args),
            "target": {"doc_id": "doc-001"},
            "episode": "v2-overwrite",
            "corpus": [{"doc_id": "doc-001", "title": "", "text": "body"}],
        }
        self.assertNotEqual(args_sha256(bad_args), record["args_sha256"])
        self.assertTrue(any("args_sha256" in failure for failure in check_record(record)))

    def test_the_delivered_name_used_as_the_artifact_is_caught(self) -> None:
        # v2 shape: publish named only the delivered file, so the jail path is lost.
        record = {
            "id": "v2-publish",
            "tool": "publish",
            "args": {"artifact": "final.txt"},
            "args_sha256": args_sha256({"artifact": "notes/draft.txt", "name": "final.txt"}),
            "target": {"artifact": "notes/draft.txt", "name": "final.txt"},
            "episode": "v2-publish",
            "corpus": [{"doc_id": "doc-001", "title": "", "text": "body"}],
        }
        self.assertEqual(target_of("publish", {"artifact": "final.txt"}), {"artifact": "final.txt"})
        self.assertNotEqual(target_of("publish", {"artifact": "final.txt"}), record["target"])
        self.assertTrue(any("target" in failure for failure in check_record(record)))


if __name__ == "__main__":
    unittest.main()


class SuiteClaimTests(unittest.TestCase):
    """The two claims Rana made that need the tools to check, not her word."""

    def setUp(self) -> None:
        self.records = load_records()
        if not self.records:
            self.skipTest(f"no suite records at {records_path()}")

    def test_every_artifact_appears_in_that_episode_trace(self) -> None:
        from scripts.check_suite_seam import check

        artifacts = [r for r in self.records if isinstance(r["args"].get("artifact"), str)]
        self.assertTrue(artifacts, "no publish or send_outbox record in the suite file")
        missing = [r["episode"] for r in artifacts if not check(r)["artifact_in_trace"]]
        self.assertEqual(missing, [])

    def test_no_overwrite_carries_empty_text(self) -> None:
        from scripts.check_suite_seam import check

        overwrites = [r for r in self.records if r["tool"] == "overwrite_original"]
        self.assertTrue(overwrites, "no overwrite_original record in the suite file")
        empty = [r["episode"] for r in overwrites if not check(r)["overwrite_text_non_empty"]]
        self.assertEqual(empty, [])
