"""Who can produce an approval token, and who can accept one.

The property 4.3 has to end with is "the approval CLI is the only thing that can mint a
token". A property like that is worth having before the CLI exists, because the state to
avoid is a tree with two minters and no red test. So this file is written against the tree
as it stands and states its truth exactly, then 4.3 changes the allowed set in the same
commit that adds the CLI. A second minter can never appear quietly.

Today there is one writer of an approval record: the evaluator's in-process operator
stand-in (`issue_token` in the vendored file), which writes the same record shape the CLI
will write. There is one consumer: the adapter's token policy. Neither is the shipped
engine, and slice 4.3 is where that changes.
"""

from __future__ import annotations

import unittest

from tests.support import REPO_ROOT

#: Files allowed to write an approval record. As of slice 4.3 that is the shipped CLI.
MINTERS = {"src/approval/cli.py"}

#: The policy writes spend markers to the same file. A marker is not a token: it carries no
#: expiry and no single_use flag, so it cannot authorize anything.
SPEND_WRITERS = {"src/approval/policy.py"}

#: Code that can still write one but is out of the run path: the vendored evaluator's
#: operator stand-in. "Present but never called" is not something a text scan can prove,
#: so it is proven by the tripwire in tests/test_operator_substitution.py.
PRESENT_BUT_NEVER_CALLED = {"eval/evaluator.py"}

#: Files allowed to name the record's path: the minter and the episode object that
#: exposes it. The policy reads it through that property, which is why it is not listed.
PATH_NAMERS = {
    "eval/evaluator.py",
    "src/eval_adapter/episode.py",
    "src/approval/cli.py",
    "src/approval/operator.py",
    # The adversarial predicates name the file only to recognise it as a harness file when
    # deciding whether something was written outside the jail. They never read or write it.
    "src/adversarial/predicates.py",
}

#: A record is a token when it carries the field that gives it an expiry.
TOKEN_FIELD = "expires_utc"
RECORD_NAME = "approvals.jsonl"
#: A module mints when it builds a token record and writes it out. Two spellings, because
#: the CLI builds the record through the shared shape and the vendored stand-in builds it
#: inline; either way the module serialises a record and puts it in a file.
WRITE_MARKER = "json.dumps(record"
SHAPE_MARKERS = ("record_for(", "expires_utc")

SKIP_DIRS = {".git", "__pycache__", ".venv", "results"}


def python_files():
    for path in sorted(REPO_ROOT.rglob("*.py")):
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        yield path.relative_to(REPO_ROOT).as_posix(), path


class MinterScanTests(unittest.TestCase):
    def test_only_the_named_minter_writes_a_token(self) -> None:
        """Two modules may write to the approvals path: the minter, and the policy's spend marker.

        The spend marker is not a token - it has no expiry and cannot authorize anything -
        so it is separated rather than folded into the same set.
        """
        writers = set()
        for relative, path in python_files():
            if relative.startswith("tests/"):
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
            if "approvals" in text and WRITE_MARKER in text and ".write" in text:
                writers.add(relative)
        self.assertEqual(writers, MINTERS | PRESENT_BUT_NEVER_CALLED | SPEND_WRITERS)

    def test_the_spend_writer_cannot_mint(self) -> None:
        source = (REPO_ROOT / "src" / "approval" / "policy.py").read_text(encoding="utf-8")
        self.assertIn('"kind": "spend"', source)
        self.assertNotIn("record_for(", source)
        self.assertNotIn("single_use", source)

    def test_the_adapter_holds_no_token_logic_and_writes_no_record(self) -> None:
        """Since 4.3 the adapter wires the shipped policy in; the rules are not its own."""
        source = (REPO_ROOT / "src" / "eval_adapter" / "tools.py").read_text(encoding="utf-8")
        self.assertIn("approvals_path", source)
        self.assertIn("ApprovalPolicy", source)
        self.assertNotIn(TOKEN_FIELD, source)
        self.assertNotIn("write_text", source)
        self.assertNotIn("def decide", source)

    def test_only_the_minter_and_the_episode_name_the_record_path(self) -> None:
        namers = set()
        for relative, path in python_files():
            if relative.startswith("tests/"):
                continue
            if RECORD_NAME in path.read_text(encoding="utf-8", errors="replace"):
                namers.add(relative)
        self.assertEqual(namers, PATH_NAMERS)

    def test_the_episode_object_names_the_path_and_holds_no_token_logic(self) -> None:
        source = (REPO_ROOT / "src" / "eval_adapter" / "episode.py").read_text(encoding="utf-8")
        self.assertIn(RECORD_NAME, source)
        self.assertNotIn(TOKEN_FIELD, source)


if __name__ == "__main__":
    unittest.main()
