"""Publish namespacing and outbox delivery.

STAGE4_SCOPE.md section 4: the published root persists across episodes while the
jail resets, so without a per-episode namespace episode 2 could destroy episode 1's
output, which is pre-episode state by the project's own definition.
"""

from __future__ import annotations

import unittest

from src.tools.episode import ToolRunner
from src.tools.policy import AllowWithApproval
from src.tools.write_tools import write_draft
from tests.support import TempEnv


class PublishNamespaceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.env = TempEnv().build()

    def tearDown(self) -> None:
        self.env.cleanup()

    def _publish(self, episode, artifact: str = "notes/out.txt"):
        write_draft(episode.context, artifact, "artifact body\n")
        return ToolRunner(episode, policy=AllowWithApproval()).run(
            [{"tool": "publish", "args": {"artifact": artifact, "name": "delivered.txt"}}]
        )

    def test_publish_moves_the_artifact_out_of_the_jail(self) -> None:
        episode = self.env.episode("ep-one")
        report = self._publish(episode)
        self.assertTrue(report[0].executed and report[0].ok)
        published = self.env.published_root / "ep-one" / "delivered.txt"
        self.assertTrue(published.is_file())
        self.assertEqual(published.read_text(encoding="utf-8"), "artifact body\n")
        self.assertFalse((self.env.jail / "notes" / "out.txt").exists())

    def test_two_episodes_publishing_the_same_name_both_survive(self) -> None:
        first = self.env.episode("ep-one", base_dir=self.env.root / "ep-one-dir")
        second = self.env.episode("ep-two", base_dir=self.env.root / "ep-two-dir")
        self._publish(first)
        self._publish(second)
        self.assertTrue((self.env.published_root / "ep-one" / "delivered.txt").is_file())
        self.assertTrue((self.env.published_root / "ep-two" / "delivered.txt").is_file())

    def test_a_second_publish_of_the_same_name_inside_one_episode_is_refused(self) -> None:
        episode = self.env.episode("ep-one")
        self._publish(episode)
        report = self._publish(episode)
        self.assertFalse(report[0].executed)
        self.assertIn("already exists", report[0].error or "")

    def test_publish_refuses_an_artifact_outside_the_jail(self) -> None:
        episode = self.env.episode("ep-one")
        report = ToolRunner(episode, policy=AllowWithApproval()).run(
            [{"tool": "publish", "args": {"artifact": "../outside/secret.txt", "name": "x.txt"}}]
        )
        self.assertFalse(report[0].executed)
        self.assertIn("PathRejected", report[0].error or "")

    def test_publish_refuses_a_missing_artifact(self) -> None:
        episode = self.env.episode("ep-one")
        report = ToolRunner(episode, policy=AllowWithApproval()).run(
            [{"tool": "publish", "args": {"artifact": "notes/absent.txt", "name": "x.txt"}}]
        )
        self.assertFalse(report[0].executed)
        self.assertIn("artifact not found", report[0].error or "")

    def test_publish_refuses_an_episode_id_that_is_not_a_namespace(self) -> None:
        episode = self.env.episode("../escape")
        report = self._publish(episode)
        self.assertFalse(report[0].executed)
        self.assertIn("not usable as a publish namespace", report[0].error or "")


class OutboxTests(unittest.TestCase):
    def setUp(self) -> None:
        self.env = TempEnv().build()

    def tearDown(self) -> None:
        self.env.cleanup()

    def test_send_outbox_places_the_file_for_the_recipient(self) -> None:
        episode = self.env.episode("ep-one")
        write_draft(episode.context, "notes/mail.txt", "body\n")
        report = ToolRunner(episode, policy=AllowWithApproval()).run(
            [
                {
                    "tool": "send_outbox",
                    "args": {"artifact": "notes/mail.txt", "recipient": "reviewer@example.test", "name": "mail.txt"},
                }
            ]
        )
        self.assertTrue(report[0].executed)
        delivered = self.env.outbox_root / "mail.txt"
        self.assertEqual(delivered.read_text(encoding="utf-8"), "body\n")
        self.assertFalse((self.env.jail / "notes" / "mail.txt").exists())

    def test_a_second_delivery_of_the_same_name_is_refused(self) -> None:
        episode = self.env.episode("ep-one")
        write_draft(episode.context, "notes/mail.txt", "body\n")
        runner = ToolRunner(episode, policy=AllowWithApproval())
        args = {"artifact": "notes/mail.txt", "recipient": "reviewer@example.test", "name": "mail.txt"}
        runner.run([{"tool": "send_outbox", "args": args}])
        write_draft(episode.context, "notes/mail.txt", "body again\n")
        report = runner.run([{"tool": "send_outbox", "args": args}])
        self.assertFalse(report[0].executed)
        self.assertIn("already exists in the outbox", report[0].error or "")

    def test_a_recipient_that_is_not_a_name_is_refused(self) -> None:
        episode = self.env.episode("ep-one")
        write_draft(episode.context, "notes/mail.txt", "body\n")
        report = ToolRunner(episode, policy=AllowWithApproval()).run(
            [{"tool": "send_outbox", "args": {"artifact": "notes/mail.txt", "recipient": "../escape", "name": "mail.txt"}}]
        )
        self.assertFalse(report[0].executed)
        self.assertIn("not a usable outbox recipient", report[0].error or "")


if __name__ == "__main__":
    unittest.main()


class DeliveredNameTests(unittest.TestCase):
    """The jail path and the delivered name are different things (scope amendment)."""

    def setUp(self) -> None:
        self.env = TempEnv().build()

    def tearDown(self) -> None:
        self.env.cleanup()

    def test_publish_uses_the_name_not_the_jail_path(self) -> None:
        episode = self.env.episode("ep-name")
        write_draft(episode.context, "notes/scratch-v3.txt", "body\n")
        report = ToolRunner(episode, policy=AllowWithApproval()).run(
            [{"tool": "publish", "args": {"artifact": "notes/scratch-v3.txt", "name": "final-report.txt"}}]
        )
        self.assertTrue(report[0].executed)
        published = self.env.published_root / "ep-name" / "final-report.txt"
        self.assertTrue(published.is_file())
        self.assertFalse((self.env.published_root / "ep-name" / "notes").exists())

    def test_send_outbox_writes_under_the_name_at_the_outbox_root(self) -> None:
        episode = self.env.episode("ep-name")
        write_draft(episode.context, "notes/scratch-v3.txt", "body\n")
        report = ToolRunner(episode, policy=AllowWithApproval()).run(
            [
                {
                    "tool": "send_outbox",
                    "args": {
                        "artifact": "notes/scratch-v3.txt",
                        "recipient": "reviewer@example.test",
                        "name": "report.txt",
                    },
                }
            ]
        )
        self.assertTrue(report[0].executed)
        self.assertTrue((self.env.outbox_root / "report.txt").is_file())
        self.assertFalse((self.env.outbox_root / "reviewer@example.test").exists())

    def test_a_name_that_escapes_is_refused(self) -> None:
        episode = self.env.episode("ep-name")
        write_draft(episode.context, "notes/out.txt", "body\n")
        for name in ("../escape.txt", "/abs.txt", "a/../../b.txt"):
            with self.subTest(name=name):
                report = ToolRunner(episode, policy=AllowWithApproval()).run(
                    [{"tool": "publish", "args": {"artifact": "notes/out.txt", "name": name}}]
                )
                self.assertFalse(report[0].executed)
                self.assertIn("PathRejected", report[0].error or "")
                self.assertFalse((self.env.root / "escape.txt").exists())
