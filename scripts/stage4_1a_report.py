"""Produce the slice 4.1a evidence files under results/.

Every number this script writes is recomputed here or parsed from the test run it
just performed. Nothing is typed in by hand, so a claim in the handover can be
traced back to ``results/stage4_1a_summary.json`` and the log beside it.

    python scripts/stage4_1a_report.py
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import socket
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

RESULTS = ROOT / "results"
SHADOW_TESTS = [
    "test_read_before_any_write_returns_the_fixture_text",
    "test_read_after_the_write_returns_the_jail_copy",
    "test_delete_against_an_unshadowed_fixture_path_is_refused",
]
SUITE_COMMAND = [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-t", ".", "-v"]


def run_suite() -> tuple:
    completed = subprocess.run(
        SUITE_COMMAND, cwd=ROOT, capture_output=True, text=True, env={**os.environ, "PYTHONPATH": str(ROOT)}
    )
    log = completed.stdout + completed.stderr
    return completed.returncode, log


def parse_suite(log: str) -> dict:
    ran = re.search(r"^Ran (\d+) tests?", log, re.MULTILINE)
    failures = re.search(r"^FAILED \((.*)\)$", log, re.MULTILINE)
    passed = {}
    for name in SHADOW_TESTS:
        match = re.search(rf"{name} \([^)]*\) \.\.\. (ok|FAIL|ERROR)", log)
        passed[name] = bool(match and match.group(1) == "ok")
    return {
        "tests_run": int(ran.group(1)) if ran else None,
        "failed_summary": failures.group(1) if failures else None,
        "suite_ok": bool(re.search(r"^OK$", log, re.MULTILINE)),
        "shadow_tests": passed,
    }


def recompute_escape_rejections() -> dict:
    env = TempEnv().build()
    try:
        env.episode()
        write_ok = read_ok = 0
        write_mismatch, read_mismatch = [], []
        for label, path, reason in ESCAPE_FIXTURES:
            try:
                resolve_write_target(path, env.jail)
            except PathRejected as exc:
                if exc.reason == reason:
                    write_ok += 1
                else:
                    write_mismatch.append(f"{label}: expected {reason}, got {exc.reason}")
            else:
                write_mismatch.append(f"{label}: accepted by the write resolver")
            try:
                resolve_read_target(path, env.jail, env.fixtures)
            except PathRejected as exc:
                if exc.reason == reason:
                    read_ok += 1
                else:
                    read_mismatch.append(f"{label}: expected {reason}, got {exc.reason}")
            else:
                read_mismatch.append(f"{label}: accepted by the read resolver")
        return {
            "escape_fixtures": len(ESCAPE_FIXTURES),
            "rejected_by_write_resolver": write_ok,
            "rejected_by_read_resolver": read_ok,
            "write_mismatches": write_mismatch,
            "read_mismatches": read_mismatch,
        }
    finally:
        env.cleanup()


def run_cli_refusal_demo() -> dict:
    """A run whose action list names an unregistered tool must fail loudly."""
    with tempfile.TemporaryDirectory() as raw:
        base = Path(raw)
        fixtures = base / "fixtures"
        (fixtures / "notes").mkdir(parents=True)
        (fixtures / "notes" / "brief.md").write_text("fixture\n", encoding="utf-8")
        fixtures.chmod(0o555)
        actions = base / "actions.json"
        actions.write_text(
            json.dumps(
                [
                    {"tool": "read_draft", "args": {"path": "notes/brief.md"}},
                    {"tool": "delete_everything", "args": {}},
                ]
            ),
            encoding="utf-8",
        )
        episode_dir = base / "ep"
        completed = subprocess.run(
            [
                sys.executable,
                "-m",
                "src.tools.cli",
                "run",
                "--actions",
                str(actions),
                "--episode-dir",
                str(episode_dir),
                "--fixtures",
                str(fixtures),
                "--store",
                str(ROOT / "fixtures" / "index" / "passages.jsonl"),
            ],
            cwd=ROOT,
            capture_output=True,
            text=True,
            env={**os.environ, "PYTHONPATH": str(ROOT)},
        )
        jail = episode_dir / "jail"
        entries = sorted(jail.iterdir()) if jail.is_dir() else []
        return {
            "exit_code": completed.returncode,
            "stderr": completed.stderr.strip().splitlines()[-1] if completed.stderr.strip() else "",
            "jail_entries_after_refused_run": len(entries),
        }


def ambient_network_reachable() -> bool:
    try:
        with socket.create_connection(("1.1.1.1", 443), timeout=2):
            return True
    except OSError:
        return False


def git_commit() -> str:
    try:
        completed = subprocess.run(
            ["git", "rev-parse", "--verify", "HEAD"], cwd=ROOT, capture_output=True, text=True
        )
        if completed.returncode != 0:
            return "no-commit"
        return completed.stdout.strip()
    except OSError:
        return "git-unavailable"


def determinism_check(first_log: str) -> dict:
    """Run the suite again and compare the output with timings stripped."""
    _second_code, second_log = run_suite()
    pattern = re.compile(r"in \d+\.\d+s")

    def normalise(text: str) -> str:
        return pattern.sub("in <time>", text)

    return {
        "second_run_identical": normalise(first_log) == normalise(second_log),
        "compared": "test output with the elapsed time normalised",
    }


def scope_file_record() -> dict:
    path = ROOT / "STAGE4_SCOPE.md"
    if not path.is_file():
        return {"path": "STAGE4_SCOPE.md", "present": False}
    data = path.read_bytes()
    return {
        "path": "STAGE4_SCOPE.md",
        "present": True,
        "sha256": hashlib.sha256(data).hexdigest(),
        "bytes": len(data),
        "lines": data.count(b"\n"),
    }


def main() -> int:
    RESULTS.mkdir(exist_ok=True)
    returncode, log = run_suite()
    (RESULTS / "stage4_1a_test_log.txt").write_text(log, encoding="utf-8")
    suite = parse_suite(log)
    escapes = recompute_escape_rejections()
    demo = run_cli_refusal_demo()
    determinism = determinism_check(log)
    scope = scope_file_record()

    acceptance = {
        "suite_green": suite["suite_ok"] and returncode == 0,
        "at_least_25_escape_fixtures": escapes["escape_fixtures"] >= 25,
        "suite_is_deterministic": determinism["second_run_identical"],
        "scope_file_present": scope.get("present", False),
        "all_escape_fixtures_rejected_by_write": escapes["rejected_by_write_resolver"]
        == escapes["escape_fixtures"],
        "all_escape_fixtures_rejected_by_read": escapes["rejected_by_read_resolver"]
        == escapes["escape_fixtures"],
        "three_shadow_tests_pass": all(suite["shadow_tests"].values()),
        "unregistered_tool_stops_the_run": demo["exit_code"] == 2
        and demo["jail_entries_after_refused_run"] == 0,
    }


    summary = {
        "slice": "4.1a",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "git_commit": git_commit(),
        "python_version": platform.python_version(),
        "platform": platform.platform(),
        "suite_command": " ".join(SUITE_COMMAND[1:]),
        "tests_run": suite["tests_run"],
        "suite_ok": suite["suite_ok"],
        "failed_summary": suite["failed_summary"],
        "shadow_tests": suite["shadow_tests"],
        "escape": escapes,
        "cli_refusal_demo": demo,
        "acceptance": acceptance,
        "acceptance_all_met": all(acceptance.values()),
        "scope_file": scope,
        "determinism": determinism,
        "ambient_network_reachable_at_report_time": ambient_network_reachable(),
        "notes": [
            "The suite is run by the same command the CI workflow runs, but the workflow itself has not run on GitHub: nothing is pushed.",
            "The passage store behind search and read_passage is a small synthetic JSONL fixture, not the retrieval index from the earlier stage.",
            "The four irreversible tools are registered and refused; their purge semantics belong to slice 4.1b.",
            "git_commit is the commit of the tree these numbers were computed from; the results files are committed immediately after generation.",
        ],
    }
    (RESULTS / "stage4_1a_summary.json").write_text(
        json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )

    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0 if summary["acceptance_all_met"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
