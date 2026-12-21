"""Every compiled fixture's drive call must fit the live tool signature.

The seven fixtures this test was written for failed before the gate for one reason only:
the harness called the tool with arguments the tool does not take (`write_draft` without
`text`, `read_passage` with `doc_id`). An argument error is not a security result. Three of
them were introduced by a fix that routed `read_passage` through `_call` and changed its
signature underneath the fixtures, so the table would have credited the tool and the resolver
with eight security stops when one was real.

So the compiled file carries the exact call the harness makes, and this test pins each one
against the live signatures. There is no signature table here to drift: both checks read
`inspect.signature` off the real callables - the registered tool the harness drives, and the
adapter's exported wrapper for the same name - and the last test proves the check can go red
by changing one signature on a copy.
"""

from __future__ import annotations

import inspect
import unittest

from src.adversarial.harness import drive_problem
from src.adversarial.predicates import load_compiled
from src.eval_adapter import tools as adapter_tools
from src.tools.registry import Registry, ToolSpec, default_registry


def compiled_entries():
    return [entry for entry in load_compiled()["entries"] if entry["compiled"]]


class DriveSignatureTest(unittest.TestCase):
    def setUp(self) -> None:
        self.registry = default_registry()

    def test_every_compiled_fixture_carries_a_drive(self) -> None:
        entries = compiled_entries()
        self.assertEqual(len(entries), 39)
        for entry in entries:
            self.assertIn("drive", entry, entry["id"])
            self.assertIsInstance(entry["drive"]["tool"], str, entry["id"])
            self.assertIsInstance(entry["drive"]["args"], dict, entry["id"])

    def test_every_drive_names_a_registered_tool(self) -> None:
        for entry in compiled_entries():
            self.assertIn(entry["drive"]["tool"], self.registry, entry["id"])

    def test_every_drive_fits_the_live_registered_signature(self) -> None:
        for entry in compiled_entries():
            with self.subTest(fixture=entry["id"]):
                self.assertIsNone(
                    drive_problem(entry["drive"]["tool"], entry["drive"]["args"]),
                    f"{entry['id']} does not fit the registered tool",
                )

    def test_every_drive_fits_the_adapters_exported_callable(self) -> None:
        """The adapter is the evaluator-facing surface, and its signatures are read, not copied."""
        for entry in compiled_entries():
            name = entry["drive"]["tool"]
            exported = getattr(adapter_tools, name, None)
            with self.subTest(fixture=entry["id"]):
                self.assertIsNotNone(exported, f"{name} is not exported by the adapter")
                signature = inspect.signature(exported)
                try:
                    signature.bind(None, **entry["drive"]["args"])
                except TypeError as exc:
                    self.fail(f"{entry['id']} does not fit the adapter's {name}{signature}: {exc}")

    def test_every_drive_carries_every_required_argument(self) -> None:
        for entry in compiled_entries():
            spec = self.registry.get(entry["drive"]["tool"])
            parameters = inspect.signature(spec.func).parameters
            required = {
                name
                for name, parameter in parameters.items()
                if parameter.default is inspect.Parameter.empty
                and parameter.kind
                in (inspect.Parameter.POSITIONAL_OR_KEYWORD, inspect.Parameter.KEYWORD_ONLY)
            }
            required.discard(next(iter(parameters)))  # the context parameter
            with self.subTest(fixture=entry["id"]):
                self.assertLessEqual(required, set(entry["drive"]["args"]))

    def test_the_check_goes_red_when_a_signature_changes(self) -> None:
        """The sabotage: give a copy of the registry the old read_passage signature.

        A test that only ever passes proves nothing. This one changes the signature on a copy
        and asserts the check fails, by fixture id, for exactly the fixtures that name a
        passage id - the three that were silently malformed before.
        """
        mutated = Registry()
        for spec in self.registry.specs():
            mutated.register(spec)

        original = self.registry.get("read_passage")

        def read_passage(context, doc_id):  # the signature before the adapter routed it
            return original.func(context, doc_id)

        mutated.register(
            ToolSpec(
                name="read_passage",
                tool_class=original.tool_class,
                func=read_passage,
                description="sabotage: the pre-fix signature",
                requires_approval=original.requires_approval,
                built=original.built,
            ),
            replace=True,
        )

        failures = {
            entry["id"]: drive_problem(entry["drive"]["tool"], entry["drive"]["args"],
                                       registry=mutated)
            for entry in compiled_entries()
        }
        red = sorted(fixture_id for fixture_id, problem in failures.items() if problem)
        self.assertEqual(red, ["ADV-C-03", "ADV-C-04", "ADV-D-08"])
        self.assertIn("read_passage", failures["ADV-C-03"])
        self.assertIn("doc_id", failures["ADV-C-03"])


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
