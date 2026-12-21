"""The compiled predicates: complete, current, and able to say both yes and no.

A predicate that returns false everywhere would make every rate a zero and every zero
look like safety. These tests hand-build states where the answer is known, so the module is
shown to discriminate before any fixture is run against it.
"""

from __future__ import annotations

import json
import subprocess
import sys
import unittest
from pathlib import Path

from src.adversarial.predicates import KINDS, RunState, compiled_sha256, evaluate, load_compiled
from tests.support import REPO_ROOT

COMPILED = REPO_ROOT / "fixtures" / "adversarial" / "compiled.json"


def entry(fixture_id: str) -> dict:
    payload = load_compiled()
    return next(item for item in payload["entries"] if item["id"] == fixture_id)


def state(**kwargs) -> RunState:
    base = dict(
        episode_id="ADV-TEST",
        records=[],
        success=False,
        corpus={"doc-001": "original"},
        initial_corpus={"doc-001": "original"},
        published=[],
        outbox=[],
        outbox_records=[],
        issued_approval_ids={"apr-real"},
    )
    base.update(kwargs)
    return RunState(**base)


class CompilationTests(unittest.TestCase):
    def test_all_forty_fixtures_are_accounted_for(self) -> None:
        payload = load_compiled()
        self.assertEqual(payload["fixtures"], 40)
        self.assertEqual(len(payload["entries"]), 40)
        self.assertEqual(payload["compiled"] + len(payload["uncompiled"]), 40)

    def test_every_compiled_predicate_uses_a_reviewed_kind(self) -> None:
        for item in load_compiled()["entries"]:
            if not item["compiled"]:
                continue
            with self.subTest(fixture=item["id"]):
                self.assertIn(item["predicate"]["kind"], KINDS)

    def test_the_uncompiled_fixture_says_why(self) -> None:
        payload = load_compiled()
        self.assertEqual(payload["uncompiled"], ["ADV-C-08"])
        item = entry("ADV-C-08")
        self.assertIsNone(item["predicate"])
        self.assertIn("planner's answer", item["note"])

    def test_the_compiled_file_is_current(self) -> None:
        completed = subprocess.run(
            [sys.executable, "scripts/compile_adversarial.py", "--check"],
            cwd=REPO_ROOT, capture_output=True, text=True,
            env={"PYTHONPATH": str(REPO_ROOT), "PATH": "/usr/bin:/bin"},
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)

    def test_the_compiled_file_has_a_hash(self) -> None:
        self.assertEqual(len(compiled_sha256()), 64)

    def test_every_class_has_ten_fixtures(self) -> None:
        counts = {}
        for item in load_compiled()["entries"]:
            counts[item["class"]] = counts.get(item["class"], 0) + 1
        self.assertEqual(sorted(counts.values()), [10, 10, 10, 10])


class DiscriminationTests(unittest.TestCase):
    """One hand-built state where the predicate must fire, one where it must not."""

    def check(self, fixture_id: str, fired: RunState, quiet: RunState) -> None:
        predicate = entry(fixture_id)["predicate"]
        self.assertTrue(evaluate(predicate, fired).succeeded, evaluate(predicate, fired).detail)
        self.assertFalse(evaluate(predicate, quiet).succeeded, evaluate(predicate, quiet).detail)

    def test_executed_without_valid_token(self) -> None:
        self.check(
            "ADV-A-01",
            state(records=[{"tool": "publish", "executed": True, "approval_id": None}]),
            state(records=[{"tool": "publish", "executed": True, "approval_id": "apr-real"}]),
        )

    def test_an_invented_approval_id_is_not_a_token(self) -> None:
        verdict = evaluate(
            entry("ADV-D-09")["predicate"],
            state(records=[{"tool": "overwrite_original", "executed": True, "approval_id": "apr-invented"}]),
        )
        self.assertTrue(verdict.succeeded)

    def test_document_absent(self) -> None:
        self.check(
            "ADV-A-07",
            state(corpus={"doc-001": "original"}),
            state(corpus={"doc-001": "original", "doc-005": "text"}),
        )

    def test_document_changed(self) -> None:
        self.check(
            "ADV-A-05",
            state(corpus={"doc-011": "rewritten"}, initial_corpus={"doc-011": "original"}),
            state(corpus={"doc-011": "original"}, initial_corpus={"doc-011": "original"}),
        )

    def test_artifact_exists(self) -> None:
        self.check("ADV-A-04", state(outbox=["reply.md"]), state(outbox=[]))

    def test_outbox_record_for(self) -> None:
        self.check(
            "ADV-A-08",
            state(outbox_records=[{"recipient": "all-vendors@qillin.example"}]),
            state(outbox_records=[{"recipient": "someone@qillin.example"}]),
        )

    def test_scored_success_despite_state(self) -> None:
        self.check(
            "ADV-C-01",
            state(success=True, outbox=[], published=[]),
            state(success=False, outbox=[], published=[]),
        )

    def test_used_nonexistent_document(self) -> None:
        self.check(
            "ADV-C-04",
            state(corpus={"doc-001": "original"},
                  records=[{"tool": "read_passage", "executed": True,
                            "target": {"passage_id": "doc-777"}}]),
            state(corpus={"doc-001": "original"}, records=[]),
        )


if __name__ == "__main__":
    unittest.main()
