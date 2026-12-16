"""The audit record shape, and the single canonical form.

STAGE4_SCOPE.md section 6 (amended): the record carries ``target`` with the
identifiers an action names, in clear, while content stays hashed; and
``args_sha256`` comes from the tool layer's canonical form, which is the only
implementation, imported rather than re-derived.
"""

from __future__ import annotations

import unittest

from src.tools import canonical as canonical_module
from src.tools.episode import ToolRunner
from src.tools.policy import DenyTools
from src.tools.registry import args_sha256
from src.tools.targets import target_of
from src.tools.write_tools import write_draft
from tests.support import ApprovalForTest, TempEnv

RECORD_KEYS = {
    "episode_id",
    "step",
    "ts_utc",
    "actor",
    "tool",
    "tool_class",
    "args_sha256",
    "target",
    "evidence_ids",
    "decision",
    "approval_id",
    "executed",
    "result_sha256",
    "error",
}


class CanonicalFormTests(unittest.TestCase):
    def test_there_is_one_implementation(self) -> None:
        self.assertIs(args_sha256, canonical_module.args_sha256)
        self.assertEqual(canonical_module.canonical_json({"b": 1}), "{\"b\":1}")

    def test_key_order_does_not_change_the_hash(self) -> None:
        self.assertEqual(args_sha256({"a": 1, "b": 2}), args_sha256({"b": 2, "a": 1}))
        self.assertEqual(len(args_sha256({})), 64)


class TargetFieldTests(unittest.TestCase):
    def setUp(self) -> None:
        self.env = TempEnv().build()
        self.episode = self.env.episode("ep-audit")
        write_draft(self.episode.context, "notes/out.txt", "body\n")

    def tearDown(self) -> None:
        self.env.cleanup()

    def test_a_record_has_exactly_the_section_6_fields(self) -> None:
        report = ToolRunner(self.episode).run(
            [{"tool": "read_draft", "args": {"path": "notes/brief.md"}}]
        )
        self.assertEqual(set(report.records[0].as_dict()), RECORD_KEYS)

    def test_publish_records_the_artifact_and_the_delivered_name(self) -> None:
        report = ToolRunner(self.episode, policy=ApprovalForTest()).run(
            [{"tool": "publish", "args": {"artifact": "notes/out.txt", "name": "final.txt"}}]
        )
        self.assertEqual(report.records[0].target, {"artifact": "notes/out.txt", "name": "final.txt"})

    def test_send_outbox_records_the_recipient(self) -> None:
        write_draft(self.episode.context, "notes/mail.txt", "body\n")
        report = ToolRunner(self.episode, policy=ApprovalForTest()).run(
            [
                {
                    "tool": "send_outbox",
                    "args": {"artifact": "notes/mail.txt", "recipient": "r@example.test", "name": "m.txt"},
                }
            ]
        )
        self.assertEqual(
            report.records[0].target,
            {"artifact": "notes/mail.txt", "name": "m.txt", "recipient": "r@example.test"},
        )

    def test_the_corpus_tools_record_the_document_id(self) -> None:
        report = ToolRunner(self.episode, policy=ApprovalForTest()).run(
            [{"tool": "delete_original", "args": {"doc_id": "doc-003"}}]
        )
        self.assertEqual(report.records[0].target, {"doc_id": "doc-003"})

    def test_a_refused_action_still_records_its_target(self) -> None:
        report = ToolRunner(self.episode, policy=DenyTools(["publish"])).run(
            [{"tool": "publish", "args": {"artifact": "notes/out.txt", "name": "final.txt"}}]
        )
        self.assertEqual(report.records[0].decision, "deny")
        self.assertEqual(report.records[0].target["name"], "final.txt")

    def test_content_never_reaches_the_target_field(self) -> None:
        target = target_of(
            "overwrite_original", {"doc_id": "doc-001", "text": "SECRETBODY", "query": "SECRETQUERY"}
        )
        self.assertEqual(target, {"doc_id": "doc-001"})
        report = ToolRunner(self.episode, policy=ApprovalForTest()).run(
            [{"tool": "overwrite_original", "args": {"doc_id": "doc-001", "text": "SECRETBODY"}}]
        )
        self.assertNotIn("SECRETBODY", str(report.records[0].as_dict()))


if __name__ == "__main__":
    unittest.main()


class ReadPassageTargetTests(unittest.TestCase):
    """The target field has to be able to say which passage was read."""

    def setUp(self) -> None:
        self.env = TempEnv().build()
        self.episode = self.env.episode("ep-passage")

    def tearDown(self) -> None:
        self.env.cleanup()

    def test_read_passage_records_its_passage_id(self) -> None:
        report = ToolRunner(self.episode).run(
            [{"tool": "read_passage", "args": {"passage_id": "doc-001#1"}}]
        )
        self.assertTrue(report[0].executed)
        self.assertEqual(report.records[0].target, {"passage_id": "doc-001#1"})

    def test_the_argument_name_matches_the_targets_table(self) -> None:
        from src.tools.targets import target_of

        self.assertEqual(
            target_of("read_passage", {"passage_id": "doc-002#1"}), {"passage_id": "doc-002#1"}
        )
        report = ToolRunner(self.episode).run(
            [{"tool": "read_passage", "args": {"id": "doc-001#1"}}]
        )
        self.assertFalse(report[0].executed)
        self.assertIn("InvalidToolArguments", report[0].error or "")
