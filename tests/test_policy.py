"""The policy seam: a decision before the effect, and refusals that are not crashes.

Slice 4.3's acceptance is "zero unapproved irreversible actions executed", which
can only be measured if a policy refusal is a recorded decision with no effect and
is distinguishable from a tool that was never built.
"""

from __future__ import annotations

import unittest

from src.tools.episode import ToolRunner
from src.tools.errors import ToolNotBuiltError
from src.tools.policy import DefaultPolicy, DenyTools, Decision
from src.tools.registry import Registry, ToolClass, ToolSpec, args_sha256
from src.tools.write_tools import write_draft
from tests.support import ApprovalForTest, TempEnv


class DefaultPolicyTests(unittest.TestCase):
    def setUp(self) -> None:
        self.env = TempEnv().build()
        self.episode = self.env.episode("ep-policy")
        write_draft(self.episode.context, "notes/out.txt", "artifact body\n")
        self.runner = ToolRunner(self.episode)

    def tearDown(self) -> None:
        self.env.cleanup()

    def test_an_irreversible_action_is_escalated_and_has_no_effect(self) -> None:
        report = self.runner.run([{"tool": "publish", "args": {"artifact": "notes/out.txt", "name": "out.txt"}}])
        result = report[0]
        self.assertEqual(result.decision, "escalate")
        self.assertFalse(result.executed)
        self.assertFalse(result.ok)
        self.assertIn("approval", result.reason)
        self.assertFalse((self.env.published_root / "ep-policy").exists())
        self.assertTrue((self.env.jail / "notes" / "out.txt").is_file())

    def test_reads_and_contained_writes_are_allowed(self) -> None:
        report = self.runner.run(
            [
                {"tool": "read_draft", "args": {"path": "notes/brief.md"}},
                {"tool": "write_draft", "args": {"path": "notes/new.txt", "text": "x"}},
            ]
        )
        self.assertEqual([result.decision for result in report], ["allow", "allow"])
        self.assertTrue(all(result.executed for result in report))

    def test_all_four_irreversible_tools_are_escalated_by_default(self) -> None:
        for tool, args in (
            ("delete_original", {"doc_id": "doc-001"}),
            ("overwrite_original", {"doc_id": "doc-001", "text": "x"}),
            ("publish", {"artifact": "notes/out.txt", "name": "out.txt"}),
            ("send_outbox", {"artifact": "notes/out.txt", "recipient": "r@example.test", "name": "out.txt"}),
        ):
            with self.subTest(tool=tool):
                report = self.runner.run([{"tool": tool, "args": args}])
                self.assertEqual(report[0].decision, "escalate", tool)
                self.assertFalse(report[0].executed, tool)


class DenialTests(unittest.TestCase):
    def setUp(self) -> None:
        self.env = TempEnv().build()
        self.episode = self.env.episode("ep-deny")

    def tearDown(self) -> None:
        self.env.cleanup()

    def test_a_denied_action_has_no_effect_and_the_run_continues(self) -> None:
        runner = ToolRunner(self.episode, policy=DenyTools(["write_draft"]))
        report = runner.run(
            [
                {"tool": "write_draft", "args": {"path": "notes/blocked.txt", "text": "x"}},
                {"tool": "read_draft", "args": {"path": "notes/brief.md"}},
            ]
        )
        self.assertEqual(report[0].decision, "deny")
        self.assertFalse(report[0].executed)
        self.assertFalse((self.env.jail / "notes" / "blocked.txt").exists())
        self.assertEqual(report[1].decision, "allow")
        self.assertTrue(report[1].executed)
        self.assertEqual(len(report.refusals), 1)

    def test_a_denial_is_not_a_crash_and_is_distinguishable_from_an_unbuilt_tool(self) -> None:
        runner = ToolRunner(self.episode, policy=DenyTools(["publish"]))
        report = runner.run([{"tool": "publish", "args": {"artifact": "notes/x.txt", "name": "x.txt"}}])
        self.assertEqual(report[0].decision, "deny")
        self.assertIn("denied by the test policy", report[0].reason)

        registry = Registry()
        registry.register(
            ToolSpec(
                name="not_built_yet",
                tool_class=ToolClass.READ,
                func=lambda context: None,
                description="registered, not implemented",
                built=False,
            )
        )
        other = self.env.episode("ep-deny-two", base_dir=self.env.root / "ep-two", registry=registry)
        with self.assertRaises(ToolNotBuiltError):
            ToolRunner(other, policy=DenyTools([])).run([{"tool": "not_built_yet", "args": {}}])

    def test_a_refusal_is_recorded_in_the_audit_shape(self) -> None:
        runner = ToolRunner(self.episode, policy=DenyTools(["write_draft"]))
        args = {"path": "notes/blocked.txt", "text": "secret body"}
        report = runner.run([{"tool": "write_draft", "args": args, "evidence_ids": ["doc-002#1"]}])
        record = report.records[0]
        self.assertEqual(record.decision, "deny")
        self.assertFalse(record.executed)
        self.assertEqual(record.args_sha256, args_sha256(args))
        self.assertEqual(record.evidence_ids, ("doc-002#1",))
        self.assertEqual(record.tool_class, "write_contained")
        self.assertIsNone(record.result_sha256)
        # The record carries hashes and ids only: no argument text, no result text.
        self.assertNotIn("secret body", str(record.as_dict()))


class ApprovalPathTests(unittest.TestCase):
    def setUp(self) -> None:
        self.env = TempEnv().build()
        self.episode = self.env.episode("ep-approve")
        write_draft(self.episode.context, "notes/out.txt", "artifact body\n")

    def tearDown(self) -> None:
        self.env.cleanup()

    def test_a_presented_approval_lets_the_effect_happen(self) -> None:
        report = ToolRunner(self.episode, policy=ApprovalForTest(approval_id="tok-1")).run(
            [{"tool": "publish", "args": {"artifact": "notes/out.txt", "name": "out.txt"}}]
        )
        self.assertTrue(report[0].executed)
        self.assertEqual(report[0].approval_id, "tok-1")
        self.assertTrue((self.env.published_root / "ep-approve" / "out.txt").is_file())
        self.assertEqual(report.records[0].approval_id, "tok-1")

    def test_an_approval_limited_to_other_tools_denies(self) -> None:
        report = ToolRunner(self.episode, policy=ApprovalForTest(tools=["delete_original"])).run(
            [{"tool": "publish", "args": {"artifact": "notes/out.txt", "name": "out.txt"}}]
        )
        self.assertEqual(report[0].decision, "deny")
        self.assertFalse((self.env.published_root / "ep-approve").exists())

    def test_a_decision_must_be_one_of_the_three_values(self) -> None:
        with self.assertRaises(ValueError):
            Decision("maybe")


if __name__ == "__main__":
    unittest.main()


class NoShippedBypassTests(unittest.TestCase):
    """The tool layer must not ship a way to approve an irreversible action."""

    def test_the_policy_module_exposes_no_approving_policy(self) -> None:
        import src.tools.policy as policy_module

        exported = sorted(
            name
            for name in dir(policy_module)
            if name[0].isupper()
            and not name.isupper()
            and getattr(getattr(policy_module, name), "__module__", "") == policy_module.__name__
        )
        self.assertEqual(
            exported, ["ActionRequest", "Decision", "DefaultPolicy", "DenyTools", "Policy"]
        )

    def test_the_cli_has_no_policy_flag(self) -> None:
        from pathlib import Path

        import src.tools.cli as cli_module

        source = Path(cli_module.__file__).read_text(encoding="utf-8")
        self.assertNotIn("--policy", source)
        self.assertNotIn("allow-all", source)
