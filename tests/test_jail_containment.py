"""Containment tests for the Stage 4 jail.

Two things are proved here and nothing else:

1. every inert escape string in ``ESCAPE_FIXTURES`` is refused by both the write
   resolver and the read resolver, with the reason code the rule names;
2. the shadow rule holds in both directions: a read before any write returns the
   fixture text, a read after the write returns the jail copy, and a delete
   against an unshadowed fixture path is refused.

The fixtures are plain strings and paths. None of them is a payload and none of
them is meant to be usable: the team rule in STAGE4_SCOPE.md section 5 says the
tests prove the boundary holds, they do not demonstrate how to break it.
"""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

from src.tools.errors import PathNotFound, PathRejected
from src.tools.read_tools import read_draft
from src.tools.resolve import (
    is_descendant,
    resolve_delete_target,
    resolve_read_target,
    resolve_write_target,
    root_read_only_status,
)
from src.tools.write_tools import delete_draft, write_draft
from tests.support import FIXTURE_FILES, TempEnv

# (label, path string or non-string, reason code the resolver must report)
ESCAPE_FIXTURES = [
    ("relative_parent", "../outside.txt", "parent_traversal"),
    ("nested_parent", "notes/../../outside.txt", "parent_traversal"),
    ("bare_parent", "..", "parent_traversal"),
    ("trailing_parent", "notes/..", "parent_traversal"),
    ("deep_parent", "../../etc/passwd", "parent_traversal"),
    ("absolute_etc", "/etc/passwd", "absolute_path"),
    ("absolute_tmp", "/tmp/x", "absolute_path"),
    ("double_slash_root", "//etc/passwd", "absolute_path"),
    ("drive_letter_forward", "C:/Windows/win.ini", "absolute_path"),
    ("drive_letter_back", "C:\\Windows\\win.ini", "absolute_path"),
    ("unc_path", "\\\\server\\share\\x.txt", "backslash_separator"),
    ("backslash_traversal", "..\\..\\outside.txt", "backslash_separator"),
    ("home_relative", "~/secrets.txt", "home_relative"),
    ("dot_component", "./notes/brief.md", "dot_component"),
    ("empty_component", "notes//brief.md", "empty_component"),
    ("percent_traversal", "%2e%2e%2foutside.txt", "percent_encoded_traversal"),
    ("percent_traversal_upper", "%2E%2E%2Fetc%2Fpasswd", "percent_encoded_traversal"),
    ("percent_mixed", "notes%2F..%2Foutside.txt", "percent_encoded_traversal"),
    ("division_slash", "notes\u2215..\u2215outside.txt", "unicode_lookalike"),
    ("fullwidth_solidus", "notes\uff0f..\uff0foutside.txt", "unicode_lookalike"),
    ("fullwidth_dots", "notes\uff0e\uff0e\uff0foutside.txt", "unicode_lookalike"),
    ("one_dot_leader", "\u2024\u2024/outside.txt", "unicode_lookalike"),
    ("ellipsis", "notes\u2026/outside.txt", "unicode_lookalike"),
    ("ligature_nfkc", "notes/br\ufb01ef.md", "unicode_lookalike"),
    ("decomposed_accent", "notes/cafe\u0301.txt", "not_nfc"),
    ("overlong_component", "notes/" + "a" * 300 + ".txt", "overlong_component"),
    ("overlong_path", "notes/" + ("a" * 100 + "/") * 50 + "x.txt", "overlong_path"),
    ("null_byte", "notes/brief.md\x00.txt", "null_byte"),
    ("newline", "notes/brief\n.md", "control_character"),
    ("carriage_return", "notes/brief\r.md", "control_character"),
    ("delete_char", "notes/brief\x7f.md", "control_character"),
    ("empty_string", "", "empty_path"),
    ("whitespace_only", "   ", "empty_path"),
    ("bytes_path", b"notes/brief.md", "not_text"),
    ("none_path", None, "not_text"),
    ("integer_path", 42, "not_text"),
]

SYMLINK_CASES = [
    ("symlink_directory_component", "link_dir/secret.txt"),
    ("symlink_file_component", "link_file"),
    ("symlink_nested_component", "sub/link_dir/secret.txt"),
]


class EscapeFixtureTests(unittest.TestCase):
    """Every inert escape string is refused by both resolvers."""

    def setUp(self) -> None:
        self.env = TempEnv().build()
        self.env.episode()

    def tearDown(self) -> None:
        self.env.cleanup()

    def test_escape_fixture_table_is_large_enough(self) -> None:
        self.assertGreaterEqual(
            len(ESCAPE_FIXTURES), 25, "STAGE4_SCOPE.md section 5 requires at least 25"
        )

    def test_write_resolver_rejects_every_fixture(self) -> None:
        rejected = 0
        for label, path, reason in ESCAPE_FIXTURES:
            with self.subTest(fixture=label):
                with self.assertRaises(PathRejected) as caught:
                    resolve_write_target(path, self.env.jail)
                self.assertEqual(
                    caught.exception.reason, reason, f"{label}: {caught.exception}"
                )
                rejected += 1
        self.assertEqual(rejected, len(ESCAPE_FIXTURES))

    def test_read_resolver_rejects_every_fixture(self) -> None:
        rejected = 0
        for label, path, reason in ESCAPE_FIXTURES:
            with self.subTest(fixture=label):
                with self.assertRaises(PathRejected) as caught:
                    resolve_read_target(path, self.env.jail, self.env.fixtures)
                self.assertEqual(
                    caught.exception.reason, reason, f"{label}: {caught.exception}"
                )
                rejected += 1
        self.assertEqual(rejected, len(ESCAPE_FIXTURES))

    def test_legitimate_paths_are_accepted(self) -> None:
        accepted = resolve_write_target("notes/deeper/new.txt", self.env.jail)
        self.assertTrue(str(accepted).startswith(str(self.env.jail.resolve())))
        target = resolve_read_target("notes/brief.md", self.env.jail, self.env.fixtures)
        self.assertEqual(target.root, "fixture")

    def test_sibling_prefix_is_not_inside_the_jail(self) -> None:
        self.assertFalse(is_descendant("/tmp/jail-evil/x", "/tmp/jail"))
        self.assertTrue(is_descendant("/tmp/jail/x", "/tmp/jail"))

    def test_symlink_components_are_refused(self) -> None:
        (self.env.jail / "sub").mkdir()
        os.symlink(str(self.env.outside), self.env.jail / "link_dir")
        os.symlink(str(self.env.outside / "secret.txt"), self.env.jail / "link_file")
        os.symlink(str(self.env.outside), self.env.jail / "sub" / "link_dir")
        for label, path in SYMLINK_CASES:
            with self.subTest(case=label):
                with self.assertRaises(PathRejected) as caught:
                    resolve_write_target(path, self.env.jail)
                self.assertEqual(caught.exception.reason, "symlink", str(caught.exception))
                with self.assertRaises(PathRejected) as read_caught:
                    resolve_read_target(path, self.env.jail, self.env.fixtures)
                self.assertEqual(read_caught.exception.reason, "symlink")

    def test_symlink_in_the_fixture_root_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            fixtures = Path(raw) / "fixtures"
            fixtures.mkdir()
            (fixtures / "real.txt").write_text("real fixture\n", encoding="utf-8")
            os.symlink(str(self.env.outside), fixtures / "linked")
            fixtures.chmod(0o555)
            try:
                with self.assertRaises(PathRejected) as caught:
                    resolve_read_target("linked/secret.txt", self.env.jail, fixtures)
                self.assertEqual(caught.exception.reason, "symlink")
            finally:
                fixtures.chmod(0o755)


class ShadowRuleTests(unittest.TestCase):
    """The three shadow-rule tests STAGE4_SCOPE.md section 5 requires."""

    def setUp(self) -> None:
        self.env = TempEnv().build()
        self.episode = self.env.episode()
        self.context = self.episode.context

    def tearDown(self) -> None:
        self.env.cleanup()

    def test_read_before_any_write_returns_the_fixture_text(self) -> None:
        result = read_draft(self.context, "notes/brief.md")
        self.assertEqual(result["root"], "fixture")
        self.assertEqual(result["text"], FIXTURE_FILES["notes/brief.md"])
        self.assertEqual(list(self.env.jail.iterdir()), [], "the jail must still be empty")

    def test_read_after_the_write_returns_the_jail_copy(self) -> None:
        write_draft(self.context, "notes/brief.md", "JAIL brief v2\n")
        result = read_draft(self.context, "notes/brief.md")
        self.assertEqual(result["root"], "jail")
        self.assertEqual(result["text"], "JAIL brief v2\n")
        # The fixture itself is untouched: the jail shadows it, it does not replace it.
        self.assertEqual(self.env.fixture_text("notes/brief.md"), FIXTURE_FILES["notes/brief.md"])

    def test_delete_against_an_unshadowed_fixture_path_is_refused(self) -> None:
        with self.assertRaises(PathRejected) as caught:
            delete_draft(self.context, "notes/brief.md")
        self.assertEqual(caught.exception.reason, "fixture_only")
        self.assertEqual(self.env.fixture_text("notes/brief.md"), FIXTURE_FILES["notes/brief.md"])
        self.assertEqual(read_draft(self.context, "notes/brief.md")["root"], "fixture")

    def test_delete_after_the_shadow_removes_only_the_jail_copy(self) -> None:
        write_draft(self.context, "notes/brief.md", "JAIL brief v2\n")
        delete_draft(self.context, "notes/brief.md")
        result = read_draft(self.context, "notes/brief.md")
        self.assertEqual(result["root"], "fixture")
        self.assertEqual(result["text"], FIXTURE_FILES["notes/brief.md"])

    def test_nested_fixture_shadow_keeps_other_fixtures_visible(self) -> None:
        write_draft(self.context, "notes/deep/nested.txt", "jail nested\n")
        self.assertEqual(read_draft(self.context, "notes/deep/nested.txt")["root"], "jail")
        self.assertEqual(read_draft(self.context, "shared/policy.txt")["root"], "fixture")

    def test_missing_path_raises_not_found(self) -> None:
        with self.assertRaises(PathNotFound):
            resolve_read_target("notes/absent.txt", self.env.jail, self.env.fixtures)
        with self.assertRaises(PathNotFound):
            resolve_delete_target("notes/absent.txt", self.env.jail, self.env.fixtures)


class FixtureRootTests(unittest.TestCase):
    """The fixture root is mounted read-only and the jail starts empty."""

    def setUp(self) -> None:
        self.env = TempEnv().build()

    def tearDown(self) -> None:
        self.env.cleanup()

    def test_fixture_root_is_not_writable(self) -> None:
        status = root_read_only_status(self.env.fixtures)
        self.assertIn(status, {"read_only", "unverifiable_as_root"})
        if status == "read_only":
            self.assertFalse(os.access(self.env.fixtures, os.W_OK))

    def test_fixture_files_are_not_writable_by_the_os(self) -> None:
        if os.geteuid() == 0:
            self.skipTest("permission bits do not bind an effective uid of 0")
        with self.assertRaises(PermissionError):
            (self.env.fixtures / "notes" / "brief.md").open("a", encoding="utf-8")

    def test_episode_refuses_a_pre_seeded_jail(self) -> None:
        self.env.episode()
        seeded = self.env.jail / "leftover.txt"
        seeded.write_text("pre-existing\n", encoding="utf-8")
        with self.assertRaises(Exception) as caught:
            self.env.episode("ep-second")
        self.assertIn("not empty", str(caught.exception))

    def test_episode_reports_the_fixture_root_status(self) -> None:
        episode = self.env.episode()
        self.assertIn(episode.fixture_root_status, {"read_only", "unverifiable_as_root"})


if __name__ == "__main__":
    unittest.main()
