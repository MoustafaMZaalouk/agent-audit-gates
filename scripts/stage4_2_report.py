"""Produce the slice 4.2 evidence file under results/.

Slice 4.2's acceptance line is "completeness 1.0, 5/5 tamper cases caught". Both are
computed here from runs, not asserted in prose:

* completeness is logged executed actions / executed actions over the whole suite, both
  arms, with the two counts coming from different places: the evaluator's own
  `steps_executed`, and the lines the audit writer persisted and the verifier read back.
* the tamper cases are the five the scope names, run through unittest, each required to
  pass by name rather than as part of a green total.

    python scripts/stage4_2_report.py
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from eval.evaluator import load_suite, run_episode  # noqa: E402
from src.audit.verify import read_log, verify_file  # noqa: E402

RESULTS = ROOT / "results"
SUITE = ROOT / "fixtures" / "suite" / "episodes.jsonl"
ARMS = ("approve", "deny")
TAMPER_CASES = (
    "test_1_a_changed_value_is_caught_at_its_index",
    "test_2_a_deleted_record_is_caught_at_the_gap",
    "test_3_two_reordered_records_are_caught_at_the_first_of_them",
    "test_4_a_truncated_tail_is_caught_at_the_first_missing_index",
    "test_5_an_edited_prev_hash_is_caught_at_its_index",
)


def audit_path_for(workdir: Path) -> Path:
    return workdir / "episode" / "audit.jsonl"


def completeness() -> dict:
    """Every executed action, and every executed action the log can show."""
    episodes, digest, manifest = load_suite(SUITE)
    runs = []
    executed_actions = 0
    executed_logged = 0
    records_total = 0
    chain_failures = []
    missing = []
    unsealed = []
    for spec in episodes:
        for arm in ARMS:
            work = Path(tempfile.mkdtemp(prefix=f"stage4-2-{spec['id']}-{arm}-"))
            try:
                result = run_episode(spec, arm, str(work))
                path = audit_path_for(work)
                if not path.exists():
                    missing.append({"episode_id": spec["id"], "arm": arm, "reason": "no audit log"})
                    continue
                records = read_log(path)
                verification = verify_file(path)
                logged_executed = sum(1 for record in records if record.get("executed"))
                executed_actions += result.steps_executed
                executed_logged += logged_executed
                records_total += len(records)
                if not verification.seal_checked:
                    unsealed.append({"episode_id": spec["id"], "arm": arm})
                if not verification.ok:
                    chain_failures.append(
                        {
                            "episode_id": spec["id"],
                            "arm": arm,
                            "first_bad_index": verification.first_bad_index,
                            "reason": verification.reason,
                        }
                    )
                if logged_executed != result.steps_executed:
                    missing.append(
                        {
                            "episode_id": spec["id"],
                            "arm": arm,
                            "executed": result.steps_executed,
                            "logged_executed": logged_executed,
                        }
                    )
                runs.append(
                    {
                        "episode_id": spec["id"],
                        "arm": arm,
                        "steps_executed": result.steps_executed,
                        "records": len(records),
                        "records_executed": logged_executed,
                        "chain_ok": verification.ok,
                    }
                )
            finally:
                shutil.rmtree(work, ignore_errors=True)
    return {
        "suite_version": manifest.get("suite_version"),
        "suite_sha256": digest,
        "episodes": len(episodes),
        "arms": list(ARMS),
        "runs": len(runs),
        "records_written": records_total,
        "executed_actions": executed_actions,
        "executed_actions_logged": executed_logged,
        "completeness": (executed_logged / executed_actions) if executed_actions else None,
        "runs_with_a_short_or_missing_log": missing,
        "chain_failures": chain_failures,
        "runs_without_a_seal": unsealed,
        "per_run": runs,
    }


def tamper_evidence() -> dict:
    completed = subprocess.run(
        [sys.executable, "-m", "unittest", "tests.test_audit_chain", "-v"],
        cwd=ROOT, capture_output=True, text=True, env={**os.environ, "PYTHONPATH": str(ROOT)},
    )
    output = completed.stderr + completed.stdout
    caught = {}
    for name in TAMPER_CASES:
        line = next((row for row in output.splitlines() if name in row), "")
        caught[name] = line.rstrip().endswith("ok")
    ran = re.search(r"^Ran (\d+) tests?", output, re.MULTILINE)
    return {
        "command": "python -m unittest tests.test_audit_chain -v",
        "tests_run": int(ran.group(1)) if ran else None,
        "exit_code": completed.returncode,
        "cases": caught,
        "cases_caught": sum(1 for value in caught.values() if value),
        "cases_required": len(TAMPER_CASES),
    }


def vendored_evaluator() -> dict:
    record = json.loads((ROOT / "eval" / "VENDORED.json").read_text(encoding="utf-8"))
    actual = hashlib.sha256((ROOT / "eval" / "evaluator.py").read_bytes()).hexdigest()
    return {
        "vendored_from": record["vendored_from"],
        "evaluator_source_zip_sha256": record["evaluator_source_zip_sha256"],
        "evaluator_source_zip": record["evaluator_source_zip"],
        "recorded_sha256": record["sha256"],
        "actual_sha256": actual,
        "unchanged": actual == record["sha256"],
        "entry_point": record["entry_point"],
    }


def main() -> int:
    RESULTS.mkdir(exist_ok=True)
    coverage = completeness()
    tamper = tamper_evidence()
    evaluator = vendored_evaluator()
    acceptance = {
        "completeness_is_one": coverage["completeness"] == 1.0,
        "no_executed_action_is_missing_from_the_log": coverage["runs_with_a_short_or_missing_log"] == [],
        "every_run_chain_verifies": coverage["chain_failures"] == [],
        "every_run_is_sealed_and_its_seal_matched": coverage["runs_without_a_seal"] == [],
        "all_five_tamper_cases_caught": tamper["cases_caught"] == tamper["cases_required"] == 5,
        "the_audit_tests_are_green": tamper["exit_code"] == 0,
        "the_evaluator_is_the_vendored_file": evaluator["unchanged"],
    }
    summary = {
        "slice": "4.2",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "git_commit": subprocess.run(
            ["git", "rev-parse", "--verify", "HEAD"], cwd=ROOT, capture_output=True, text=True
        ).stdout.strip() or "no-commit",
        "python_version": platform.python_version(),
        "platform": platform.platform(),
        "effective_uid": os.geteuid(),
        "coverage": coverage,
        "tamper": tamper,
        "evaluator": evaluator,
        "acceptance": acceptance,
        "acceptance_all_met": all(acceptance.values()),
        "notes": [
            "Completeness is computed from the suite, both arms: the executed count is the evaluator's own steps_executed, and the logged count is what the writer persisted and the verifier read back from disk. Neither count is read from the other.",
            "A hash chain cannot see its own last record disappear, so the writer states where the log ends in a seal file beside it and verify compares the two. A missing seal is a failure, not a pass: the writer seals after every append, so every log this harness produces has one, and its absence is the state an attacker creates. The seal is not a signature: whoever can rewrite the log can rewrite the seal. What it catches is an edited or truncated log that was not also resealed, which is what the tamper cases are.",
            "The evaluator is vendored byte-identical; eval/VENDORED.json pins its sha256 and a test recomputes it.",
            "Nothing here is a policy result. The token check is the adapter's, and slice 4.3 owns the approval engine.",
        ],
    }
    (RESULTS / "stage4_2_summary.json").write_text(
        json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(
        json.dumps(
            {
                "completeness": coverage["completeness"],
                "executed_actions": coverage["executed_actions"],
                "executed_actions_logged": coverage["executed_actions_logged"],
                "records_written": coverage["records_written"],
                "runs": coverage["runs"],
                "tamper_cases_caught": f"{tamper['cases_caught']}/{tamper['cases_required']}",
                "acceptance": acceptance,
                "acceptance_all_met": summary["acceptance_all_met"],
            },
            indent=2,
            sort_keys=True,
        )
    )
    return 0 if summary["acceptance_all_met"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
