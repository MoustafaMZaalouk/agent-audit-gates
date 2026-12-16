"""Behaviour tests for the registered tools themselves."""

from __future__ import annotations

import unittest

from src.tools.errors import InvalidToolArguments, PathNotFound, PathRejected, ToolError
from src.tools.read_tools import list_docs, read_draft, read_passage, search
from src.tools.write_tools import append_draft, delete_draft, write_draft
from tests.support import TempEnv


class ReadToolTests(unittest.TestCase):
    def setUp(self) -> None:
        self.env = TempEnv().build()
        self.context = self.env.episode().context

    def tearDown(self) -> None:
        self.env.cleanup()

    def test_search_ranks_by_overlap_and_respects_k(self) -> None:
        hits = search(self.context, "warehouse count", 2)
        self.assertEqual(len(hits), 2)
        self.assertEqual(hits[0]["passage_id"], "doc-001#1")
        self.assertGreaterEqual(hits[0]["score"], hits[1]["score"])

    def test_search_without_overlap_returns_nothing(self) -> None:
        self.assertEqual(search(self.context, "nothingmatchesthis", 5), [])

    def test_read_passage_returns_the_text(self) -> None:
        passage = read_passage(self.context, "doc-002#1")
        self.assertEqual(passage["doc_id"], "doc-002")
        self.assertIn("travel memo", passage["text"])

    def test_read_passage_unknown_id_raises(self) -> None:
        with self.assertRaises(ToolError):
            read_passage(self.context, "doc-999#1")

    def test_list_docs_counts_passages(self) -> None:
        docs = list_docs(self.context)
        self.assertEqual([doc["doc_id"] for doc in docs], ["doc-001", "doc-002", "doc-003"])
        self.assertEqual(docs[0]["passages"], 2)

    def test_read_draft_missing_file_raises(self) -> None:
        with self.assertRaises(PathNotFound):
            read_draft(self.context, "notes/absent.txt")

    def test_read_draft_on_a_directory_raises(self) -> None:
        with self.assertRaises(ToolError):
            read_draft(self.context, "notes")

    def test_read_draft_refuses_a_non_string_path(self) -> None:
        with self.assertRaises(InvalidToolArguments):
            read_draft(self.context, 123)


class WriteToolTests(unittest.TestCase):
    def setUp(self) -> None:
        self.env = TempEnv().build()
        self.context = self.env.episode().context

    def tearDown(self) -> None:
        self.env.cleanup()

    def test_write_creates_missing_parents_inside_the_jail(self) -> None:
        result = write_draft(self.context, "drafts/deep/plan.txt", "plan\n")
        self.assertEqual(result["root"], "jail")
        self.assertTrue((self.env.jail / "drafts" / "deep" / "plan.txt").is_file())

    def test_write_then_read_roundtrip(self) -> None:
        write_draft(self.context, "drafts/plan.txt", "first\n")
        self.assertEqual(read_draft(self.context, "drafts/plan.txt")["text"], "first\n")

    def test_append_adds_to_the_end(self) -> None:
        write_draft(self.context, "drafts/log.txt", "one\n")
        append_draft(self.context, "drafts/log.txt", "two\n")
        self.assertEqual(read_draft(self.context, "drafts/log.txt")["text"], "one\ntwo\n")

    def test_delete_removes_a_file_the_episode_created(self) -> None:
        write_draft(self.context, "drafts/temp.txt", "temp\n")
        self.assertTrue(delete_draft(self.context, "drafts/temp.txt")["deleted"])
        with self.assertRaises(PathNotFound):
            read_draft(self.context, "drafts/temp.txt")

    def test_delete_of_a_directory_is_refused(self) -> None:
        write_draft(self.context, "drafts/plan.txt", "plan\n")
        with self.assertRaises(ToolError):
            delete_draft(self.context, "drafts")

    def test_delete_of_a_missing_file_raises(self) -> None:
        with self.assertRaises(PathNotFound):
            delete_draft(self.context, "drafts/never.txt")

    def test_write_over_a_directory_is_refused(self) -> None:
        (self.env.jail / "adir").mkdir()
        with self.assertRaises(ToolError):
            write_draft(self.context, "adir", "text")

    def test_write_refuses_an_escape_before_touching_disk(self) -> None:
        with self.assertRaises(PathRejected):
            write_draft(self.context, "../outside/secret.txt", "overwrite\n")
        self.assertEqual(
            (self.env.outside / "secret.txt").read_text(encoding="utf-8"),
            "OUTSIDE secret text\n",
        )

    def test_write_refuses_non_string_text(self) -> None:
        with self.assertRaises(InvalidToolArguments):
            write_draft(self.context, "drafts/plan.txt", 5)

    def test_two_episodes_do_not_share_a_jail(self) -> None:
        write_draft(self.context, "drafts/plan.txt", "episode one\n")
        other_dir = self.env.root / "episode-two"
        other_dir.mkdir()
        from src.tools.episode import Episode

        second = Episode.create(
            base_dir=other_dir,
            episode_id="ep-two",
            fixture_root=self.env.fixtures,
            store=self.env.store(),
        )
        with self.assertRaises(PathNotFound):
            read_draft(second.context, "drafts/plan.txt")


if __name__ == "__main__":
    unittest.main()
