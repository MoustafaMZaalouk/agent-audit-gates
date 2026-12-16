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

#: Files allowed to write an approval record, as of this slice.
MINTERS = {"eval/evaluator.py"}

#: Files allowed to name the record's path: the minter and the episode object that
#: exposes it. The policy reads it through that property, which is why it is not listed.
PATH_NAMERS = {"eval/evaluator.py", "src/eval_adapter/episode.py"}

#: A record is a token when it carries the field that gives it an expiry.
TOKEN_FIELD = "expires_utc"
RECORD_NAME = "approvals.jsonl"

SKIP_DIRS = {".git", "__pycache__", ".venv", "results"}


def python_files():
    for path in sorted(REPO_ROOT.rglob("*.py")):
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        yield path.relative_to(REPO_ROOT).as_posix(), path


class MinterScanTests(unittest.TestCase):
    def test_only_the_named_minter_writes_a_token(self) -> None:
        minters = set()
        for relative, path in python_files():
            if relative.startswith("tests/"):
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
            if RECORD_NAME in text and TOKEN_FIELD in text:
                minters.add(relative)
        self.assertEqual(minters, MINTERS)

    def test_the_adapter_reads_tokens_and_never_writes_one(self) -> None:
        """It reads the field to check an expiry; nothing in it produces a record."""
        source = (REPO_ROOT / "src" / "eval_adapter" / "tools.py").read_text(encoding="utf-8")
        self.assertIn("approvals_path", source)
        self.assertIn(TOKEN_FIELD, source)
        self.assertNotIn("write_text", source)
        self.assertNotIn('"a"', source)
        self.assertNotIn("'a'", source)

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
