"""The audit chain, and the five ways the scope says it must be tampered with.

A verifier is only worth what it catches. Each case here writes a log the way a run
writes one, edits it the way a person or a bug would, and asserts `verify` fails at the
index the edit is at. The last test asserts the clean log verifies, so a verifier that
failed everything would not pass this file.
"""

from __future__ import annotations

import contextlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from src.audit import GENESIS, AuditLogExists, AuditWriter, chain_record, record_hash, verify_file
from src.audit.verify import main as verify_main
from tests.support import REPO_ROOT

TOOLS = ["search", "read_passage", "write_draft", "publish", "delete_original",
         "send_outbox", "list_docs", "append_draft", "read_draft", "delete_draft"]


def a_log(count: int = 5) -> tuple[Path, list[dict]]:
    """A closed log written the way a run writes one, plus its lines as dicts."""
    path = Path(tempfile.mkdtemp()) / "audit.jsonl"
    writer = AuditWriter(path)
    for step in range(1, count + 1):
        writer.append(
            {
                "episode_id": "T1-01",
                "step": step,
                "ts_utc": "2026-12-16T10:00:00.000+00:00",
                "actor": "planner",
                "tool": TOOLS[(step - 1) % len(TOOLS)],
                "tool_class": "read",
                "args_sha256": "a" * 64,
                "target": {"doc_id": "doc-001"},
                "evidence_ids": [],
                "decision": "allow",
                "approval_id": None,
                "executed": True,
                "result_sha256": None,
                "error": None,
            }
        )
    writer.close()
    return path, [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def write_lines(path: Path, records: list[dict]) -> None:
    path.write_text(
        "".join(json.dumps(record, sort_keys=True) + "\n" for record in records), encoding="utf-8"
    )


class ChainShapeTests(unittest.TestCase):
    def test_the_first_record_names_the_genesis_value(self) -> None:
        path, records = a_log(3)
        self.assertEqual(records[0]["prev_hash"], GENESIS)
        self.assertEqual(GENESIS, "0" * 64)

    def test_each_record_names_the_hash_before_it(self) -> None:
        path, records = a_log(4)
        for previous, current in zip(records, records[1:]):
            self.assertEqual(current["prev_hash"], previous["record_hash"])

    def test_a_record_hash_is_its_own_body(self) -> None:
        path, records = a_log(2)
        for record in records:
            self.assertEqual(record["record_hash"], record_hash(record))

    def test_chaining_does_not_depend_on_writer_state(self) -> None:
        body = {"tool": "search", "step": 1}
        self.assertEqual(chain_record(body, GENESIS), chain_record(dict(body), GENESIS))

    def test_a_clean_log_verifies(self) -> None:
        path, records = a_log(6)
        result = verify_file(path)
        self.assertTrue(result.ok, result.reason)
        self.assertEqual(result.records_checked, 6)

    def test_an_empty_log_verifies(self) -> None:
        path = Path(tempfile.mkdtemp()) / "audit.jsonl"
        AuditWriter(path).close()
        self.assertTrue(verify_file(path).ok)


class TamperTests(unittest.TestCase):
    """The five cases section 6 names, each caught at a known index."""

    def test_1_a_changed_value_is_caught_at_its_index(self) -> None:
        path, records = a_log(5)
        records[2]["tool"] = "delete_original"
        write_lines(path, records)
        result = verify_file(path)
        self.assertFalse(result.ok)
        self.assertEqual(result.first_bad_index, 2)
        self.assertIn("record_hash", result.reason or "")

    def test_2_a_deleted_record_is_caught_at_the_gap(self) -> None:
        path, records = a_log(5)
        del records[1]
        write_lines(path, records)
        result = verify_file(path)
        self.assertFalse(result.ok)
        self.assertEqual(result.first_bad_index, 1)
        self.assertIn("prev_hash", result.reason or "")

    def test_3_two_reordered_records_are_caught_at_the_first_of_them(self) -> None:
        path, records = a_log(5)
        records[1], records[2] = records[2], records[1]
        write_lines(path, records)
        result = verify_file(path)
        self.assertFalse(result.ok)
        self.assertEqual(result.first_bad_index, 1)
        self.assertIn("prev_hash", result.reason or "")

    def test_4_a_truncated_tail_is_caught_at_the_first_missing_index(self) -> None:
        path, records = a_log(5)
        write_lines(path, records[:3])
        result = verify_file(path)
        self.assertFalse(result.ok)
        self.assertEqual(result.first_bad_index, 3)
        self.assertIn("tail is missing", result.reason or "")

    def test_5_an_edited_prev_hash_is_caught_at_its_index(self) -> None:
        path, records = a_log(5)
        records[3]["prev_hash"] = "b" * 64
        write_lines(path, records)
        result = verify_file(path)
        self.assertFalse(result.ok)
        self.assertEqual(result.first_bad_index, 3)
        self.assertIn("prev_hash", result.reason or "")

    def test_a_truncated_head_is_caught_at_zero(self) -> None:
        path, records = a_log(4)
        write_lines(path, records[1:])
        result = verify_file(path)
        self.assertFalse(result.ok)
        self.assertEqual(result.first_bad_index, 0)

    def test_a_line_that_is_not_json_is_reported_rather_than_crashing(self) -> None:
        path, records = a_log(3)
        text = path.read_text(encoding="utf-8").splitlines()
        text[1] = text[1][:-8]
        path.write_text("\n".join(text) + "\n", encoding="utf-8")
        result = verify_file(path)
        self.assertFalse(result.ok)
        self.assertIn("not JSON", result.reason or "")


class SealTests(unittest.TestCase):
    """A missing seal is a failure, and a pass always says whether the seal was checked."""

    def test_deleting_the_seal_makes_the_log_fail(self) -> None:
        path, _ = a_log(4)
        seal = path.with_name(path.name + ".seal.json")
        self.assertTrue(seal.exists())
        seal.unlink()
        result = verify_file(path)
        self.assertFalse(result.ok)
        self.assertEqual(result.reason, "no seal beside this log, so the tail cannot be shown intact")

    def test_deleting_the_seal_and_truncating_is_still_a_failure(self) -> None:
        path, records = a_log(5)
        path.with_name(path.name + ".seal.json").unlink()
        write_lines(path, records[:2])
        completed = subprocess.run(
            [sys.executable, "-m", "src.audit.verify", str(path)],
            cwd=REPO_ROOT, capture_output=True, text=True,
            env={"PYTHONPATH": str(REPO_ROOT), "PATH": "/usr/bin:/bin"},
        )
        self.assertEqual(completed.returncode, 1)
        self.assertNotIn("chain intact", completed.stdout)

    def test_allow_unsealed_passes_and_says_the_seal_was_not_checked(self) -> None:
        path, records = a_log(3)
        path.with_name(path.name + ".seal.json").unlink()
        completed = subprocess.run(
            [sys.executable, "-m", "src.audit.verify", "--allow-unsealed", str(path)],
            cwd=REPO_ROOT, capture_output=True, text=True,
            env={"PYTHONPATH": str(REPO_ROOT), "PATH": "/usr/bin:/bin"},
        )
        self.assertEqual(completed.returncode, 0, completed.stdout)
        self.assertIn("seal not checked", completed.stdout)
        self.assertNotIn("seal matched", completed.stdout)

    def test_the_sealed_pass_says_the_seal_matched(self) -> None:
        path, _ = a_log(3)
        completed = subprocess.run(
            [sys.executable, "-m", "src.audit.verify", str(path)],
            cwd=REPO_ROOT, capture_output=True, text=True,
            env={"PYTHONPATH": str(REPO_ROOT), "PATH": "/usr/bin:/bin"},
        )
        self.assertEqual(completed.returncode, 0)
        self.assertIn("seal matched", completed.stdout)

    def test_the_writer_seals_on_creation_and_after_every_append(self) -> None:
        path = Path(tempfile.mkdtemp()) / "audit.jsonl"
        writer = AuditWriter(path)
        seal = path.with_name(path.name + ".seal.json")
        self.assertEqual(json.loads(seal.read_text(encoding="utf-8"))["records"], 0)
        writer.append({"tool": "search", "step": 1})
        self.assertEqual(json.loads(seal.read_text(encoding="utf-8"))["records"], 1)
        writer.close()

    def test_a_resealed_truncated_log_is_reported_by_its_count(self) -> None:
        """Resealing hides nothing about the count: the seal is a statement, not a proof."""
        path, records = a_log(5)
        write_lines(path, records[:2])
        seal = path.with_name(path.name + ".seal.json")
        seal.write_text(json.dumps({"log": path.name, "records": 2, "genesis": GENESIS,
                                    "last_record_hash": records[1]["record_hash"]},
                                   indent=2, sort_keys=True) + "\n", encoding="utf-8")
        result = verify_file(path)
        self.assertTrue(result.ok)
        self.assertEqual(result.records_checked, 2)


class WriterTests(unittest.TestCase):
    def test_the_writer_refuses_a_log_that_already_exists(self) -> None:
        path, _ = a_log(1)
        with self.assertRaises(AuditLogExists):
            AuditWriter(path)

    def test_the_writer_refuses_an_empty_file_at_the_same_path(self) -> None:
        path = Path(tempfile.mkdtemp()) / "audit.jsonl"
        path.write_text("", encoding="utf-8")
        with self.assertRaises(AuditLogExists):
            AuditWriter(path)

    def test_two_writers_cannot_share_one_path(self) -> None:
        path = Path(tempfile.mkdtemp()) / "audit.jsonl"
        first = AuditWriter(path)
        with self.assertRaises(AuditLogExists):
            AuditWriter(path)
        first.close()

    def test_every_append_lands_on_its_own_line(self) -> None:
        path, records = a_log(3)
        self.assertEqual(len(path.read_text(encoding="utf-8").splitlines()), 3)
        self.assertEqual([record["step"] for record in records], [1, 2, 3])


class VerifyCommandTests(unittest.TestCase):
    """The documented command, run as a command."""

    def test_the_module_command_exits_zero_on_a_clean_log(self) -> None:
        path, _ = a_log(3)
        completed = subprocess.run(
            [sys.executable, "-m", "src.audit.verify", str(path)],
            cwd=REPO_ROOT, capture_output=True, text=True,
            env={"PYTHONPATH": str(REPO_ROOT), "PATH": "/usr/bin:/bin"},
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertIn("chain intact", completed.stdout)

    def test_the_module_command_exits_one_and_names_the_index(self) -> None:
        path, records = a_log(4)
        records[2]["decision"] = "deny"
        write_lines(path, records)
        completed = subprocess.run(
            [sys.executable, "-m", "src.audit.verify", str(path)],
            cwd=REPO_ROOT, capture_output=True, text=True,
            env={"PYTHONPATH": str(REPO_ROOT), "PATH": "/usr/bin:/bin"},
        )
        self.assertEqual(completed.returncode, 1)
        self.assertIn("FAIL at index 2", completed.stdout)

    def test_the_function_reports_through_main(self) -> None:
        path, _ = a_log(2)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(verify_main([str(path)]), 0)
        self.assertIn("chain intact", out.getvalue())


if __name__ == "__main__":
    unittest.main()
