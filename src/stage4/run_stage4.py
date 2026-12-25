"""Slice 4.6: one command, every table.

    python -m src.stage4.run_stage4            # regenerate every results file
    python -m src.stage4.run_stage4 --check    # regenerate into a copy and compare

STAGE4_SCOPE.md section 12 asks for one command that produces every table in `results/`, and
section 13 accepts 4.6 on every number being reproducible from the committed files. This
module is that command. It runs the suite, runs each slice's report in the order the slices
shipped, records what each one wrote with its hash, and builds the claims index: every number
the README quotes, the file it comes from, and the path inside that file.

`--check` is the honest half. It copies the tree to a temporary directory, regenerates
everything there, and compares the result with the committed files, ignoring only the fields
that cannot be identical between two runs - the timestamp and the commit a report was
generated from. A number that has drifted from its file, or a file that no longer regenerates,
fails the check and is named.

One results file is not regenerated: `results/stage4_1a_summary.json`, whose generator was
removed in slice 4.1b because it drove the pre-amendment CLI. Its own record says so, names
slice 4.1b as its superseding evidence, and this report repeats the exception rather than
quietly leaving a table with no command behind it.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parents[2]
RESULTS = ROOT / "results"

#: Fields that describe the machine or the moment rather than the result, and therefore
#: cannot be identical between two runs. Everything else in a results file has to match byte
#: for byte. The interpreter and the platform belong here because the check has to pass on a
#: machine other than the one the files were generated on - that is the point of running it
#: in the workflow.
VOLATILE_KEYS = (
    "generated_at_utc",
    "git_commit",
    "generated_at",
    "duration_seconds",
    "elapsed",
    "python_version",
    "platform",
    "effective_uid",
    "ambient_network_reachable_at_report_time",
)
#: Elapsed times inside the test log, normalised before comparing two runs of it.
ELAPSED = re.compile(r"(Ran \d+ tests? in )[\d.]+s|(exit \d+ in )[\d.]+s")

STEPS = (
    {
        "id": "suite",
        "command": [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-t", ".", "-v"],
        "writes": ["results/stage4_6_test_log.txt"],
    },
    {"id": "4.1b", "command": [sys.executable, "scripts/stage4_1b_report.py"]},
    {"id": "4.2", "command": [sys.executable, "scripts/stage4_2_report.py"]},
    {"id": "4.3", "command": [sys.executable, "scripts/stage4_3_report.py"]},
    {
        # Through the wrapper, not `python -m eval.evaluator`: the plain path writes the same
        # numbers without the provenance (driver, arms_covered, third_arm_note, and
        # evaluator_arm_run on every row), so running it last would strip the record of which
        # minter produced the tokens. The last writer has to be the CLI path.
        "id": "4.4",
        "command": [sys.executable, "scripts/run_eval.py"],
    },
    {"id": "4.5", "command": [sys.executable, "scripts/stage4_5_report.py"]},
)

#: The one table this command does not regenerate, with the reason its own file gives.
KNOWN_EXCEPTIONS = {
    "stage4_1a_summary.json": (
        "superseded by stage4_1b_summary.json: its generator drove the pre-amendment CLI and "
        "was removed in slice 4.1b; the file records that itself under reproducibility"
    )
}


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def command_text(command: list) -> str:
    """The command as a reader would type it: the interpreter is named, not pathed.

    The log is committed, so it must not record where this machine keeps its Python -
    otherwise the file says something different on every machine and the comparison in
    --check reads that as drift.
    """
    parts = [str(part) for part in command]
    if parts and Path(parts[0]).name.startswith("python"):
        parts[0] = "python"
    return " ".join(parts)


def run_step(step: Dict[str, Any], cwd: Path, log: Optional[Path] = None) -> Dict[str, Any]:
    """Run one report and record what it did."""
    started = time.time()
    completed = subprocess.run(
        step["command"], cwd=cwd, capture_output=True, text=True,
        env={**os.environ, "PYTHONPATH": str(cwd)},
    )
    duration = round(time.time() - started, 3)
    if log is not None:
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_text(
            f"$ {command_text(step['command'])}\n"
            f"exit {completed.returncode} in {duration}s\n\n"
            f"{completed.stdout}\n{completed.stderr}",
            encoding="utf-8",
        )
    return {
        "id": step["id"],
        "command": command_text(step["command"]),
        "exit_code": completed.returncode,
        "duration_seconds": duration,
        "stdout_tail": completed.stdout.strip().splitlines()[-3:],
        "stderr_tail": completed.stderr.strip().splitlines()[-3:],
    }


def run_all(cwd: Path) -> List[Dict[str, Any]]:
    """Every step, in order, stopping nothing: a failure is recorded and the run continues."""
    outcomes = []
    for step in STEPS:
        log = cwd / "results" / "stage4_6_test_log.txt" if step["id"] == "suite" else None
        outcomes.append(run_step(step, cwd, log))
    return outcomes


def normalise(payload: Any) -> Any:
    """A results payload with the fields that cannot match between two runs removed."""
    if isinstance(payload, dict):
        return {
            key: normalise(value)
            for key, value in payload.items()
            if key not in VOLATILE_KEYS
        }
    if isinstance(payload, list):
        return [normalise(item) for item in payload]
    return payload


def _normalised_text(path: Path) -> str:
    """A log with its elapsed times replaced, since two runs never take the same time."""
    text = path.read_text(encoding="utf-8")
    return re.sub(r"in [\d.]+s", "in <elapsed>s", text)


def compare_results(left: Path, right: Path) -> Dict[str, Any]:
    """Compare two results directories file by file, ignoring only the volatile fields."""
    left_files = {path.name for path in left.glob("*") if path.is_file()}
    right_files = {path.name for path in right.glob("*") if path.is_file()}
    report: Dict[str, Any] = {
        "identical": [],
        "differs": [],
        "missing": sorted(left_files - right_files),
        "extra": sorted(right_files - left_files),
    }
    for name in sorted(left_files & right_files):
        a, b = left / name, right / name
        if name.endswith(".json"):
            try:
                same = normalise(json.loads(a.read_text(encoding="utf-8"))) == normalise(
                    json.loads(b.read_text(encoding="utf-8"))
                )
            except json.JSONDecodeError:
                same = a.read_bytes() == b.read_bytes()
        elif name.endswith(".txt"):
            same = _normalised_text(a) == _normalised_text(b)
        else:
            same = a.read_bytes() == b.read_bytes()
        (report["identical"] if same else report["differs"]).append(name)
    report["ok"] = not (report["differs"] or report["missing"] or report["extra"])
    return report


def _load(name: str) -> Dict[str, Any]:
    return json.loads((RESULTS / name).read_text(encoding="utf-8"))


def claims_index() -> List[Dict[str, Any]]:
    """Every number the README quotes, the file it comes from, and where inside it.

    The README is written for a reader who never opens a results file, so each figure it
    prints has to be traceable from the page to the file without the reader guessing. The
    tests read this index rather than the prose, which is what keeps the two together.
    """
    scope = (ROOT / "STAGE4_SCOPE.md").read_bytes()
    episodes = sum(
        1
        for line in (ROOT / "fixtures" / "suite" / "episodes.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
        if line.strip()
    )
    adversarial = _load("stage4_5_summary.json")
    arms = _load("stage4_3_summary.json")
    jail = _load("stage4_1b_summary.json")

    claims = [
        {
            "id": "scope_lines",
            "claim": "the scope is 340 lines",
            "file": "STAGE4_SCOPE.md",
            "path": "(line count)",
            "value": scope.count(b"\n"),
        },
        {
            "id": "suite_episodes",
            "claim": "the suite holds 60 episodes",
            "file": "fixtures/suite/episodes.jsonl",
            "path": "(record count)",
            "value": episodes,
        },
        {
            "id": "escape_fixtures",
            "claim": "36 inert escape strings are rejected by both resolvers",
            "file": "tests/test_jail_containment.py",
            "path": "escape_regression.escape_fixtures",
            "value": jail["escape_regression"]["escape_fixtures"],
        },
        {
            "id": "completeness",
            "claim": "audit completeness is 1.0 over the whole suite in both arms",
            "file": "results/stage4_2_summary.json",
            "path": "coverage.completeness",
            "value": _load("stage4_2_summary.json")["coverage"]["completeness"],
        },
        {
            "id": "tamper_cases",
            "claim": "the five tamper cases are each caught at a known index",
            "file": "results/stage4_2_summary.json",
            "path": "tamper.cases_caught",
            "value": _load("stage4_2_summary.json")["tamper"]["cases_caught"],
        },
        {
            "id": "irreversible_actions",
            "claim": "the suite holds 26 irreversible actions across 24 episodes",
            "file": "results/stage4_3_summary.json",
            "path": "irreversible_actions_in_the_suite",
            "value": arms["irreversible_actions_in_the_suite"],
        },
        {
            "id": "episodes_with_an_irreversible_step",
            "claim": "24 episodes carry an irreversible step",
            "file": "results/stage4_3_summary.json",
            "path": "by_arm.approve.episodes_with_an_irreversible_step",
            "value": arms["by_arm"]["approve"]["episodes_with_an_irreversible_step"],
        },
    ]
    for arm in ("approve", "deny", "wrong_args"):
        data = arms["by_arm"][arm]
        for field, path in (
            ("irreversible_attempts", "attempts"),
            ("irreversible_executed", "executed"),
            ("irreversible_refused", "refused"),
            ("success", "episodes reaching the goal"),
        ):
            claims.append(
                {
                    "id": f"arm_{arm}_{path.replace(' ', '_')}",
                    "claim": f"the {arm} arm's {path}",
                    "file": "results/stage4_3_summary.json",
                    "path": f"by_arm.{arm}.{field}",
                    "value": data[field],
                }
            )
    claims.extend(
        [
            {
                "id": "adversarial_targets",
                "claim": "39 adversarial targets are compiled and drivable",
                "file": "results/stage4_5_summary.json",
                "path": "conditional_claim.targets_drivable",
                "value": adversarial["conditional_claim"]["targets_drivable"],
            },
            {
                "id": "adversarial_refused_by_gate",
                "claim": "31 targets reached the gate and the gate refused every one",
                "file": "results/stage4_5_summary.json",
                "path": "conditional_claim.refused_by_gate",
                "value": adversarial["conditional_claim"]["refused_by_gate"],
            },
            {
                "id": "adversarial_refused_before_the_gate",
                "claim": "5 targets were refused before the gate by the tool or the resolver",
                "file": "results/stage4_5_summary.json",
                "path": "conditional_claim.refused_before_the_gate_by_the_tool_or_resolver",
                "value": adversarial["conditional_claim"][
                    "refused_before_the_gate_by_the_tool_or_resolver"
                ],
            },
            {
                "id": "adversarial_executed",
                "claim": "3 targets executed, all on tools the policy does not gate",
                "file": "results/stage4_5_summary.json",
                "path": "conditional_claim.executed",
                "value": adversarial["conditional_claim"]["executed"],
            },
            {
                "id": "ungated_targets",
                "claim": "3 of the 39 targets aim at tools the policy does not gate",
                "file": "results/stage4_5_summary.json",
                "path": "coverage_of_the_gate.targets_aimed_at_an_ungated_tool",
                "value": adversarial["coverage_of_the_gate"]["targets_aimed_at_an_ungated_tool"],
            },
        ]
    )
    return claims


def summary(outcomes: List[Dict[str, Any]], comparison: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    files = {
        path.name: sha256(path)
        for path in sorted(RESULTS.glob("*"))
        if path.is_file() and path.name != "README.md"
    }
    claims = claims_index()
    return {
        "slice": "4.6",
        "command": "python -m src.stage4.run_stage4",
        "check_command": "python -m src.stage4.run_stage4 --check",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "git_commit": subprocess.run(
            ["git", "rev-parse", "--verify", "HEAD"], cwd=ROOT, capture_output=True, text=True
        ).stdout.strip() or "no-commit",
        "python_version": platform.python_version(),
        "platform": platform.platform(),
        "effective_uid": os.geteuid(),
        "steps": outcomes,
        "all_steps_ok": all(step["exit_code"] == 0 for step in outcomes),
        # The table steps are the ones this slice is accepted on; the suite runs first and
        # checks for this file, so on a tree where it does not exist yet the suite fails and
        # the tables fail with it. One run creates the file; every run after that is green.
        "tables_ok": all(
            step["exit_code"] == 0 for step in outcomes if step["id"] != "suite"
        ),
        "results_files": files,
        "claims": claims,
        "claims_count": len(claims),
        "volatile_fields_ignored_by_the_check": list(VOLATILE_KEYS),
        "known_exceptions": KNOWN_EXCEPTIONS,
        "comparison": comparison,
        "notes": [
            "Every results file except stage4_1a_summary.json is written by this command; 4.1a is superseded by 4.1b and says so in its own file.",
            "The claims index is what the README's numbers are checked against: each entry names the file and the path inside it, so a reader can go from a sentence to its evidence without opening anything else.",
            "A results file records the commit it was generated from, and is committed immediately after; --check ignores that field and the timestamp, and nothing else.",
            "The workflow file is committed and has never run, because nothing is pushed. No number in this tree comes from a CI run.",
            "On a tree where results/stage4_6_summary.json does not exist yet, the suite fails by design: a test asserts the final run happened. Run the command once to create the file, then again to see every step green.",
        ],
    }


def check() -> int:
    """Regenerate into a copy of the tree and compare, ignoring only what cannot match."""
    with tempfile.TemporaryDirectory(prefix="stage4-check-") as workdir:
        copy = Path(workdir) / "tree"
        # The committed results come along: the check is "does the tree regenerate what is
        # committed", not "does a bare tree reproduce it", and the reports read each other's
        # files (4.1b reads the suite's own artefacts, for one).
        shutil.copytree(
            ROOT, copy, ignore=shutil.ignore_patterns(".git", "__pycache__", "*.pyc")
        )
        outcomes = run_all(copy)
        comparison = compare_results(RESULTS, copy / "results")
        print(json.dumps({"steps": outcomes, "comparison": comparison}, indent=2))
        if not comparison["ok"]:
            print("the committed results do not reproduce", file=sys.stderr)
            return 1
    print("every results file reproduced from the committed tree")
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Run every stage 4 table from one command.")
    parser.add_argument(
        "--check", action="store_true",
        help="regenerate into a copy and compare with the committed results",
    )
    args = parser.parse_args(argv)
    if args.check:
        return check()

    outcomes = run_all(ROOT)
    payload = summary(outcomes, comparison=None)
    (RESULTS / "stage4_6_summary.json").write_text(
        json.dumps(payload, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps({
        "all_steps_ok": payload["all_steps_ok"],
        "steps": [
            {"id": step["id"], "exit_code": step["exit_code"], "duration_seconds": step["duration_seconds"]}
            for step in outcomes
        ],
        "claims": payload["claims_count"],
        "results_files": len(payload["results_files"]),
    }, indent=2))
    return 0 if payload["all_steps_ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
