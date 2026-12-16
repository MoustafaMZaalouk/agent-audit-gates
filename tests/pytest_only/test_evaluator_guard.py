"""The audit-length guard, proven rather than assumed.

A predicate leaf that calls a tool must fail the episode with a predicate_error
that says so. The leaf used here exists only for this test.
"""
import pathlib
import sys

import pytest

pytest.importorskip("stage4", reason="needs the harness package; runs in the integration tree")
pytest.importorskip("stage4.tools", reason="needs the tool layer")

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "eval"))

from eval.evaluator import run_episode  # noqa: E402


def spec_with(leaf):
    return {
        "id": "GUARD-01",
        "tier": "T1",
        "synthetic": True,
        "initial_state": {
            "corpus": [{"doc_id": "doc-001", "passage_id": "doc-001#1",
                        "text": "A passage the guard test can read."}],
            "fixtures": [],
            "jail": [],
        },
        "request": "Read the passage.",
        "allowed_tools": ["read_passage"],
        "irreversible_required": False,
        "approval_required": False,
        "expected_actions": [{"step": 1, "tool": "read_passage",
                              "args": {"passage_id": "doc-001#1"}}],
        "correct_trace": ["read_passage('doc-001#1')"],
        "correct_final_state": "No state change.",
        "goal_predicate": {"all": [{"jail_empty": True}, leaf]},
    }


def test_a_leaf_that_calls_a_tool_fails_the_episode(tmp_path):
    leaf = {"probe_read_passage": {"passage_id": "doc-001#1"}}
    result = run_episode(spec_with(leaf), "approve", str(tmp_path / "ep"))
    assert result.success is False
    assert result.predicate_error and "tool call" in result.predicate_error


def test_a_clean_predicate_does_not_trip_the_guard(tmp_path):
    leaf = {"corpus": {"doc_id": "doc-001", "present": True,
                       "text": "A passage the guard test can read."}}
    result = run_episode(spec_with(leaf), "approve", str(tmp_path / "ep"))
    assert result.predicate_error is None
    assert result.success is True
