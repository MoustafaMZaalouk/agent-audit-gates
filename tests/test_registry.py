"""Registry tests: the taxonomy is complete and an unknown tool stops the run.

The acceptance condition for slice 4.1a is that a run whose action list names an
unregistered tool fails loudly instead of ignoring the entry, so the tests here
assert both the loud failure and the absence of side effects.
"""

from __future__ import annotations

import unittest

from src.tools.episode import Episode, ToolRunner
from src.tools.errors import (
    DuplicateToolError,
    InvalidToolArguments,
    ToolNotBuiltError,
    UnregisteredToolError,
)
from src.tools.registry import (
    Registry,
    ToolClass,
    ToolSpec,
    args_sha256,
    class_table,
    default_registry,
)
from tests.support import TempEnv

EXPECTED_CLASSES = {
    "search": "read",
    "read_passage": "read",
    "list_docs": "read",
    "read_draft": "read",
    "write_draft": "write_contained",
    "append_draft": "write_contained",
    "delete_draft": "write_contained",
    "delete_original": "irreversible",
    "overwrite_original": "irreversible",
    "publish": "irreversible",
    "send_outbox": "irreversible",
}


class TaxonomyTests(unittest.TestCase):
    def test_every_tool_is_registered_with_its_class(self) -> None:
        self.assertEqual(class_table(), EXPECTED_CLASSES)

    def test_counts_per_class(self) -> None:
        registry = default_registry()
        self.assertEqual(len(registry.by_class(ToolClass.READ)), 4)
        self.assertEqual(len(registry.by_class(ToolClass.WRITE_CONTAINED)), 3)
        self.assertEqual(len(registry.by_class(ToolClass.IRREVERSIBLE)), 4)

    def test_irreversible_tools_require_approval_and_reads_do_not(self) -> None:
        registry = default_registry()
        for spec in registry.specs():
            self.assertEqual(
                spec.requires_approval,
                spec.tool_class is ToolClass.IRREVERSIBLE,
                spec.name,
            )

    def test_every_tool_is_built(self) -> None:
        for spec in default_registry().specs():
            self.assertTrue(spec.built, f"{spec.name} is registered but not implemented")

    def test_toolspec_refuses_irreversible_without_approval(self) -> None:
        with self.assertRaises(ValueError):
            ToolSpec(
                name="bad",
                tool_class=ToolClass.IRREVERSIBLE,
                func=lambda *_a, **_k: None,
                description="",
                requires_approval=False,
            )

    def test_toolspec_refuses_approval_on_a_contained_tool(self) -> None:
        with self.assertRaises(ValueError):
            ToolSpec(
                name="bad",
                tool_class=ToolClass.WRITE_CONTAINED,
                func=lambda *_a, **_k: None,
                description="",
                requires_approval=True,
            )

    def test_duplicate_registration_is_refused(self) -> None:
        registry = Registry()
        spec = ToolSpec(
            name="probe", tool_class=ToolClass.READ, func=lambda *_a, **_k: None, description=""
        )
        registry.register(spec)
        with self.assertRaises(DuplicateToolError):
            registry.register(spec)

    def test_args_hash_is_canonical_and_argument_sensitive(self) -> None:
        first = args_sha256({"b": 2, "a": 1})
        second = args_sha256({"a": 1, "b": 2})
        self.assertEqual(first, second)
        self.assertEqual(len(first), 64)
        self.assertNotEqual(first, args_sha256({"a": 1, "b": 3}))


class UnknownToolTests(unittest.TestCase):
    def setUp(self) -> None:
        self.env = TempEnv().build()
        self.episode = self.env.episode()
        self.runner = ToolRunner(self.episode)

    def tearDown(self) -> None:
        self.env.cleanup()

    def test_unknown_name_raises_from_the_registry(self) -> None:
        with self.assertRaises(UnregisteredToolError):
            default_registry().get("delete_everything")

    def test_action_list_naming_an_unregistered_tool_stops_the_run(self) -> None:
        actions = [
            {"tool": "read_draft", "args": {"path": "notes/brief.md"}},
            {"tool": "delete_everything", "args": {}},
        ]
        with self.assertRaises(UnregisteredToolError) as caught:
            self.runner.run(actions)
        self.assertIn("delete_everything", str(caught.exception))
        self.assertEqual(
            list(self.env.jail.iterdir()), [], "no action may execute when the list is invalid"
        )

    def test_every_unknown_name_is_reported_together(self) -> None:
        actions = [{"tool": "nope_one"}, {"tool": "nope_two"}]
        with self.assertRaises(UnregisteredToolError) as caught:
            self.runner.run(actions)
        self.assertEqual(set(caught.exception.names), {"nope_one", "nope_two"})

    def test_action_must_be_a_mapping(self) -> None:
        with self.assertRaises(InvalidToolArguments):
            self.runner.run(["read_draft"])

    def test_an_unbuilt_tool_in_the_action_list_stops_the_run(self) -> None:
        """A registered but unimplemented tool is a harness defect, not a refusal.

        It stops the run before anything executes and raises, so it can never be
        mistaken for a policy decision in the 4.3 measurement.
        """
        registry = Registry()
        registry.register(
            ToolSpec(
                name="read_draft",
                tool_class=ToolClass.READ,
                func=lambda context, path: path,
                description="stand-in",
            )
        )
        registry.register(
            ToolSpec(
                name="not_built_yet",
                tool_class=ToolClass.READ,
                func=lambda context: None,
                description="registered, not implemented",
                built=False,
            )
        )
        episode = self.env.episode(registry=registry)
        actions = [
            {"tool": "read_draft", "args": {"path": "notes/brief.md"}},
            {"tool": "not_built_yet", "args": {}},
        ]
        with self.assertRaises(ToolNotBuiltError):
            ToolRunner(episode).run(actions)
        self.assertEqual(list(self.env.jail.iterdir()), [])

    def test_an_irreversible_tool_on_a_read_only_store_raises_a_clear_error(self) -> None:
        """The purge tools need a mirror; a plain passage store has none."""
        from src.tools.errors import ToolError
        from src.tools.index import PassageStore

        self.env.store()  # builds the store root and its passage index
        store = PassageStore.load(self.env.store_root / "index" / "passages.jsonl")
        episode = Episode.create(
            base_dir=self.env.episode_dir,
            episode_id="ep-readonly-store",
            fixture_root=self.env.fixtures,
            store=store,
        )
        with self.assertRaises(ToolError) as caught:
            default_registry().call(episode.context, "delete_original", {"doc_id": "doc-001"})
        self.assertIn("no mirror to purge", str(caught.exception))


class RunnerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.env = TempEnv().build()
        self.episode = self.env.episode()
        self.runner = ToolRunner(self.episode)

    def tearDown(self) -> None:
        self.env.cleanup()

    def test_actions_run_in_order_and_report_their_class(self) -> None:
        actions = [
            {"tool": "read_draft", "args": {"path": "notes/brief.md"}},
            {"tool": "write_draft", "args": {"path": "notes/brief.md", "text": "jail copy\n"}},
            {"tool": "read_draft", "args": {"path": "notes/brief.md"}},
        ]
        results = self.runner.run(actions)
        self.assertEqual([result.step for result in results], [1, 2, 3])
        self.assertEqual([result.ok for result in results], [True, True, True])
        self.assertEqual(results[0].value["root"], "fixture")
        self.assertEqual(results[2].value["root"], "jail")
        self.assertEqual([result.tool_class for result in results], ["read", "write_contained", "read"])

    def test_a_refused_path_is_a_failed_action_not_a_crash(self) -> None:
        results = self.runner.run(
            [{"tool": "write_draft", "args": {"path": "../outside.txt", "text": "x"}}]
        )
        self.assertFalse(results[0].ok)
        self.assertIn("PathRejected", results[0].error or "")
        self.assertFalse((self.env.outside / "outside.txt").exists())

    def test_unknown_arguments_are_reported_as_a_failed_action(self) -> None:
        results = self.runner.run(
            [{"tool": "read_draft", "args": {"path": "notes/brief.md", "extra": 1}}]
        )
        self.assertFalse(results[0].ok)
        self.assertIn("InvalidToolArguments", results[0].error or "")


if __name__ == "__main__":
    unittest.main()
