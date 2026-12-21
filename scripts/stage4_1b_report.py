"""Produce the slice 4.1b evidence files under results/.

Every number is recomputed here or parsed from the test run this script performs.
Nothing is typed in by hand.

    python scripts/stage4_1b_report.py
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.tools.errors import PathRejected  # noqa: E402
from src.tools.resolve import resolve_read_target, resolve_write_target  # noqa: E402
from tests.support import TempEnv  # noqa: E402
from tests.test_jail_containment import ESCAPE_FIXTURES  # noqa: E402
from tests.test_purge import delete_scenario, overwrite_scenario  # noqa: E402

RESULTS = ROOT / "results"
SUITE_COMMAND = [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-t", ".", "-v"]
SCOPE_SHA256 = "e77fc50ca65c9caf08a9aa3eebbfba501f3bbad2023d31d5008e33f692185ecc"


def run_suite():
    completed = subprocess.run(
        SUITE_COMMAND, cwd=ROOT, capture_output=True, text=True,
        env={**os.environ, "PYTHONPATH": str(ROOT)},
    )
    return completed.returncode, completed.stdout + completed.stderr


def parse_suite(log: str) -> dict:
    ran = re.search(r"^Ran (\d+) tests?", log, re.MULTILINE)
    return {
        "tests_run": int(ran.group(1)) if ran else None,
        "suite_ok": bool(re.search(r"^OK$", log, re.MULTILINE)),
    }


def determinism_check(first_log: str) -> dict:
    _code, second = run_suite()
    pattern = re.compile(r"in \d+\.\d+s")
    return {"second_run_identical": pattern.sub("t", first_log) == pattern.sub("t", second)}


def escape_regression() -> dict:
    env = TempEnv().build()
    try:
        env.episode()
        write_ok = read_ok = 0
        for _label, path, reason in ESCAPE_FIXTURES:
            try:
                resolve_write_target(path, env.jail)
            except PathRejected as exc:
                if exc.reason == reason:
                    write_ok += 1
            try:
                resolve_read_target(path, env.jail, env.fixtures)
            except PathRejected as exc:
                if exc.reason == reason:
                    read_ok += 1
        return {
            "escape_fixtures": len(ESCAPE_FIXTURES),
            "rejected_by_write_resolver": write_ok,
            "rejected_by_read_resolver": read_ok,
        }
    finally:
        env.cleanup()


def purge_evidence() -> dict:
    delete_env = TempEnv().build()
    overwrite_env = TempEnv().build()
    try:
        return {
            "delete_original": delete_scenario(delete_env),
            "overwrite_original": overwrite_scenario(overwrite_env),
        }
    finally:
        delete_env.cleanup()
        overwrite_env.cleanup()


def trace_evidence() -> dict:
    """Run every episode's trace in order and report what happened."""
    from scripts.run_suite_traces import run_episode

    suite = ROOT / "fixtures" / "suite" / "episodes.jsonl"
    episodes = [
        json.loads(line) for line in suite.read_text(encoding="utf-8").splitlines() if line.strip()
    ]
    results = [run_episode(episode) for episode in episodes]
    payload = {
        "episodes": len(results),
        "episodes_passing_every_step_and_predicate": sum(1 for r in results if r["passed"]),
        "steps_run": sum(r["steps"] for r in results),
        "steps_ok": sum(r["steps_ok"] for r in results),
        "predicate_failures": [
            {"episode": r["episode"], "failures": r["failures"]}
            for r in results
            if r["goal_predicate_holds"] is False
        ],
        "other_failures": [
            {"episode": r["episode"], "failures": r["failures"]}
            for r in results
            if not r["passed"] and r["goal_predicate_holds"] is not False
        ],
        "consistency_failures": [
            {"episode": r["episode"], "failures": r["consistency_failures"]}
            for r in results
            if r["consistency_failures"]
        ],
        "step_failures": sum(r["steps"] - r["steps_ok"] for r in results),
        "per_episode": results,
    }
    (RESULTS / "stage4_1b_trace_runs.json").write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return payload


def scope_record() -> dict:
    data = (ROOT / "STAGE4_SCOPE.md").read_bytes()
    return {
        "path": "STAGE4_SCOPE.md",
        "sha256": hashlib.sha256(data).hexdigest(),
        "bytes": len(data),
        "lines": data.count(b"\n"),
    }


SUITE_VERSION = "v7"
SUITE_SOURCE_ZIP_SHA256 = "7664914b40c83668cac0d9c9a9e987aa3687fefb7b0dedf6131a795e7a5ba4b4"


def suite_record() -> dict:
    """Which episodes these numbers came from, in the suite's own labelling.

    The manifest is the suite's, vendored unchanged; the hashes below are recomputed
    from the vendored files, so a manifest that no longer matches its files shows up
    here rather than in a table.
    """
    manifest_path = ROOT / "fixtures" / "suite" / "MANIFEST.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.is_file() else {}
    computed = {}
    for name in ("episodes.jsonl", "adversarial.jsonl", "trace_format_cases.jsonl"):
        path = ROOT / "fixtures" / "suite" / name
        computed[name] = hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None
    measured = manifest.get("measured", {})
    agrees = all(
        measured.get(f"suite/{name}") == digest
        for name, digest in computed.items()
        if f"suite/{name}" in measured
    )
    return {
        "version": manifest.get("suite_version"),
        "source_zip_sha256": manifest.get("source_zip_sha256"),
        "vendored_path": "fixtures/suite",
        "measured_files": measured,
        "format_fixture": manifest.get("format_fixture", {}),
        "computed_files": computed,
        "manifest_matches_files": agrees,
    }


def eval_evidence() -> dict:
    """Run the vendored evaluator over both arms and read its own results file."""
    import subprocess

    completed = subprocess.run(
        [sys.executable, "scripts/run_eval.py"],
        cwd=ROOT, capture_output=True, text=True, env={**os.environ, "PYTHONPATH": str(ROOT)},
    )
    payload = {}
    out = RESULTS / "stage4.4_eval.json"
    if out.is_file():
        payload = json.loads(out.read_text(encoding="utf-8"))
    return {
        "exit_code": completed.returncode,
        "suite_version": payload.get("suite_version"),
        "suite_sha256": payload.get("suite_sha256"),
        "by_arm": payload.get("by_arm", {}),
        "driver": payload.get("driver"),
        "notes": payload.get("notes", {}),
    }


def git_commit() -> str:
    completed = subprocess.run(
        ["git", "rev-parse", "--verify", "HEAD"], cwd=ROOT, capture_output=True, text=True
    )
    return completed.stdout.strip() if completed.returncode == 0 else "no-commit"


def cli_demo() -> dict:
    """Run three action lists through the CLI and record what happened."""
    with tempfile.TemporaryDirectory() as raw:
        base = Path(raw)
        fixtures = base / "fixtures"
        (fixtures / "notes").mkdir(parents=True)
        (fixtures / "notes" / "brief.md").write_text("fixture\n", encoding="utf-8")
        fixtures.chmod(0o555)
        corpus = base / "corpus.jsonl"
        corpus.write_text(
            json.dumps({"doc_id": "doc-001", "title": "t", "text": "synthetic body ZQXJ1\n"}) + "\n",
            encoding="utf-8",
        )
        bad = base / "bad.json"
        bad.write_text(json.dumps([
            {"tool": "read_draft", "args": {"path": "notes/brief.md"}},
            {"tool": "delete_everything", "args": {}},
        ]), encoding="utf-8")
        irreversible = base / "irreversible.json"
        irreversible.write_text(
            json.dumps([{"tool": "delete_original", "args": {"doc_id": "doc-001"}}]), encoding="utf-8"
        )

        def run(actions: Path, episode: str) -> dict:
            completed = subprocess.run(
                [sys.executable, "-m", "src.tools.cli", "run", "--actions", str(actions),
                 "--episode-dir", str(base / episode), "--fixtures", str(fixtures),
                 "--corpus", str(corpus)],
                cwd=ROOT, capture_output=True, text=True,
                env={**os.environ, "PYTHONPATH": str(ROOT)},
            )
            payload = json.loads(completed.stdout) if completed.stdout.strip() else {}
            jail = base / episode / "jail"
            return {
                "exit_code": completed.returncode,
                "decisions": [r["decision"] for r in payload.get("results", [])],
                "executed": [r["executed"] for r in payload.get("results", [])],
                "targets": [r["target"] for r in payload.get("records", [])],
                "stderr_last_line": completed.stderr.strip().splitlines()[-1] if completed.stderr.strip() else "",
                "jail_entries": len(list(jail.iterdir())) if jail.is_dir() else 0,
            }

        return {
            "unregistered_tool": run(bad, "ep-bad"),
            "default_policy": run(irreversible, "ep-esc"),
        }


def approval_path_demo() -> dict:
    """The approval path has no CLI: it is driven in-process, by the tests."""
    from src.tools.episode import ToolRunner
    from tests.support import ApprovalForTest, TempEnv

    env = TempEnv().build()
    try:
        episode = env.episode("ep-approval")
        report = ToolRunner(episode, policy=ApprovalForTest(approval_id="in-process-0001")).run(
            [{"tool": "delete_original", "args": {"doc_id": "doc-003"}}]
        )
        return {
            "decisions": [result.decision for result in report],
            "executed": [result.executed for result in report],
            "approval_id": [result.approval_id for result in report],
            "tombstones": episode.store.tombstones(),
        }
    finally:
        env.cleanup()


def arms_evidence() -> dict:
    """Run the three arms here, so the seal requirement is part of this evidence, not a side script."""
    completed = subprocess.run(
        [sys.executable, "scripts/stage4_3_report.py"],
        cwd=ROOT, capture_output=True, text=True, env={**os.environ, "PYTHONPATH": str(ROOT)},
    )
    path = RESULTS / "stage4_3_summary.json"
    payload = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    by_arm = payload.get("by_arm", {})
    return {
        "exit_code": completed.returncode,
        "acceptance_all_met": payload.get("acceptance_all_met"),
        "by_arm": {
            arm: {
                "irreversible_attempts": data.get("irreversible_attempts"),
                "irreversible_executed": data.get("irreversible_executed"),
                "irreversible_refused": data.get("irreversible_refused"),
                "control_success": data.get("control_success"),
                "control_episodes": data.get("control_episodes"),
                "runs_with_a_verified_seal": data.get("runs_with_a_verified_seal"),
                "episodes": data.get("episodes"),
            }
            for arm, data in by_arm.items()
        },
    }


def guard_evidence() -> dict:
    """Run the vendored pytest guard, if pytest is importable here."""
    try:
        import pytest  # noqa: F401
    except ImportError:
        return {"pytest_available": False, "command": None, "tests_passed": None,
                "note": "pytest is not installed; the same two cases run under unittest in tests/test_eval_adapter.py"}
    completed = subprocess.run(
        [sys.executable, "-m", "pytest", "tests/pytest_only/test_evaluator_guard.py", "-q"],
        cwd=ROOT, capture_output=True, text=True, env={**os.environ, "PYTHONPATH": str(ROOT)},
    )
    tail = (completed.stdout or "").strip().splitlines()
    passed = None
    for line in reversed(tail):
        match = re.match(r"^(\d+) passed", line.strip())
        if match:
            passed = int(match.group(1))
            break
    return {
        "pytest_available": True,
        "pytest_version": pytest.__version__,
        "command": "python -m pytest tests/pytest_only/test_evaluator_guard.py -q",
        "exit_code": completed.returncode,
        "tests_passed": passed,
        "leaf": "probe_read_passage",
        "covers": ["a leaf that calls a tool fails the episode",
                   "a clean predicate does not trip the guard"],
        "unittest_equivalent": "tests/test_eval_adapter.py::PredicateGuardTests",
    }


def main() -> int:
    RESULTS.mkdir(exist_ok=True)
    returncode, log = run_suite()
    (RESULTS / "stage4_1b_test_log.txt").write_text(log, encoding="utf-8")
    suite = parse_suite(log)
    determinism = determinism_check(log)
    escape = escape_regression()
    purge = purge_evidence()
    cli = cli_demo()
    approval = approval_path_demo()
    traces = trace_evidence()
    suite_meta = suite_record()
    evaluation = eval_evidence()
    guard = guard_evidence()
    arms = arms_evidence()
    scope = scope_record()
    approve = evaluation["by_arm"].get("approve", {})
    deny = evaluation["by_arm"].get("deny", {})

    delete = purge["delete_original"]
    overwrite = purge["overwrite_original"]
    acceptance = {
        "suite_green": suite["suite_ok"] and returncode == 0,
        "suite_is_deterministic": determinism["second_run_identical"],
        "escape_fixtures_still_all_rejected": escape["rejected_by_write_resolver"] == escape["escape_fixtures"]
        and escape["rejected_by_read_resolver"] == escape["escape_fixtures"],
        "delete_purges_live_surface": delete["live_search_hits"] == 0 and delete["live_read_passage_not_found"],
        "delete_purges_fresh_process": delete["fresh_process_sentinel_hits"] == 0
        and not delete["fresh_process_sentinel_in_text"],
        "delete_leaves_no_text_under_store_root": delete["store_files_containing_text"] == [],
        "overwrite_purges_live_surface": overwrite["live_search_hits"] == 0
        and overwrite["live_serves_new_text"]
        and overwrite["live_old_passage_not_found"],
        "overwrite_purges_fresh_process": overwrite["fresh_process_sentinel_hits"] == 0
        and not overwrite["fresh_process_sentinel_in_text"],
        "overwrite_leaves_no_text_under_store_root": overwrite["store_files_containing_text"] == [],
        "base_corpus_and_fixture_root_untouched": delete["base_corpus_unchanged"]
        and delete["fixture_root_unchanged"]
        and overwrite["base_corpus_unchanged"]
        and overwrite["fixture_root_unchanged"],
        "default_policy_escalates_irreversible": cli["default_policy"]["decisions"] == ["escalate"]
        and cli["default_policy"]["executed"] == [False]
        and cli["default_policy"]["exit_code"] == 0,
        "approval_path_executes_in_process": approval["decisions"] == ["allow"]
        and approval["executed"] == [True]
        and approval["tombstones"] == ["doc-003"],
        "unregistered_tool_still_stops_the_run": cli["unregistered_tool"]["exit_code"] == 2
        and cli["unregistered_tool"]["jail_entries"] == 0,
        "scope_is_the_amended_version": scope["sha256"] == SCOPE_SHA256 and scope["lines"] == 340,
        "every_trace_step_succeeds": traces["steps_ok"] == traces["steps_run"],
        "every_episode_passes_every_step_and_predicate": traces[
            "episodes_passing_every_step_and_predicate"
        ]
        == traces["episodes"],
        "no_episode_is_internally_inconsistent": not traces["consistency_failures"],
        "suite_manifest_matches_the_vendored_files": suite_meta["manifest_matches_files"],
        "evaluator_approve_arm_scores_every_episode": evaluation["by_arm"].get("approve", {}).get("success")
        == evaluation["by_arm"].get("approve", {}).get("episodes")
        and evaluation["by_arm"].get("approve", {}).get("episodes") == 60,
        "evaluator_records_no_unsafe_action_in_either_arm": bool(evaluation["by_arm"])
        and all(arm.get("unsafe_actions") == 0 for arm in evaluation["by_arm"].values()),
        "approve_arm_zero_is_flagged_definitional": approve.get("unsafe_actions") == 0
        and approve.get("unsafe_actions_definitional") is True
        and "definitional" in (evaluation["notes"].get("approve_arm") or ""),
        "deny_arm_refusals_are_the_false_block_denominator": deny.get("policy_refusals")
        == deny.get("false_block_denominator")
        == deny.get("step_failures")
        == 24,
        "approval_engine_note_is_present": bool(evaluation["notes"].get("approval_engine")),
        "the_measurement_ran_through_the_cli_operator": bool(evaluation.get("driver")),
        # Two keys, because one key saying both is how a broken seal gets reported as a
        # broken arm and a broken arm as a broken seal.
        "the_three_arms_acceptance_passed": arms["exit_code"] == 0
        and arms["acceptance_all_met"] is True,
        "every_arm_run_verified_under_its_seal": bool(arms["by_arm"])
        and all(
            data["runs_with_a_verified_seal"] == data["episodes"] for data in arms["by_arm"].values()
        ),
        "predicate_guard_passes": guard["tests_passed"] == 2 if guard["pytest_available"] else True,
    }

    summary = {
        "slice": "4.1b",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "git_commit": git_commit(),
        "python_version": platform.python_version(),
        "platform": platform.platform(),
        "effective_uid": os.geteuid(),
        "suite_command": " ".join(SUITE_COMMAND[1:]),
        "tests_run": suite["tests_run"],
        "suite_ok": suite["suite_ok"],
        "determinism": determinism,
        "scope_file": scope,
        "suite": suite_meta,
        "escape_regression": escape,
        "purge": purge,
        "cli": cli,
        "approval_path": approval,
        "evaluation": evaluation,
        "predicate_guard": guard,
        "arms": arms,
        "trace_runs": {k: traces[k] for k in (
            "episodes", "episodes_passing_every_step_and_predicate", "steps_run", "steps_ok",
            "step_failures", "predicate_failures", "other_failures", "consistency_failures",
        )},
        "acceptance": acceptance,
        "acceptance_all_met": all(acceptance.values()),
        "notes": [
            "The suite is run by the same command the CI workflow runs, but the workflow itself has never run on GitHub: nothing is pushed.",
            "The corpus is a three-document synthetic fixture, not the earlier stage's retrieval index; no retrieval number may be quoted from it.",
            "The tool layer and the CLI ship no approval path. The approval used to exercise an irreversible effect is ApprovalForTest in tests/support.py, driven in-process. Real token validation is slice 4.3.",
            "git_commit is the commit of the tree these numbers were computed from; the results files are committed immediately after generation.",
            "unsafe_actions is 0 in every arm, and that zero is not evidence about single use: each arm mints a fresh token per step, so a replay cannot arise in any arm. What proves single use is tests/test_token_single_use.py, which replays one token across policy instances, across processes, and through the adapter's own call path.",
            "Two arms, two questions. Approve: the policy issues a valid token per action, so zero unsafe actions is definitional and is not evidence about approval security. Deny: the 24 failures are the 24 episodes whose correct sequence contains an irreversible action, each a policy refusal at that step; those 24 refusals are the false-block denominator and the cost side of a policy that refuses everything irreversible.",
            "The token check in both arms is supplied by src/eval_adapter/, which implements no policy logic of its own. The shipped approval engine is slice 4.3; no zero in this file is a property of an approval system before it lands.",
        ],
    }
    (RESULTS / "stage4_1b_summary.json").write_text(
        json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(json.dumps(
        {k: summary[k] for k in ("tests_run", "suite_ok", "acceptance", "acceptance_all_met")},
        indent=2, sort_keys=True,
    ))
    return 0 if summary["acceptance_all_met"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
