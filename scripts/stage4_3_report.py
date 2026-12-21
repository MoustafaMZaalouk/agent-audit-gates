"""The three arms, counted per irreversible attempt, with every log verified under its seal.

    python scripts/stage4_3_report.py

The unit is the attempt, not the episode: a zero over 60 episodes says less than a zero over
24 attempts, and the difference is what makes the number mean something. Counts are read
from the audit records the runs wrote, not from the evaluator's own summary, so a run that
forgot to record an attempt shows up as a disagreement rather than as a smaller number.

`wrong_args` runs the evaluator's approve path with an operator that mints a real token for
a different action. The evaluator has no such arm and its file is not edited, so the row is
relabelled here and the results file says which evaluator arm produced it.
"""

from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import eval.evaluator as evaluator  # noqa: E402
from eval.evaluator import load_suite, run_episode  # noqa: E402
from src.approval import operator  # noqa: E402
from src.audit.verify import read_log, verify_file  # noqa: E402

RESULTS = ROOT / "results"
SUITE = ROOT / "fixtures" / "suite" / "episodes.jsonl"

#: arm -> (evaluator arm it runs as, operator installed for it)
ARMS = {
    "approve": ("approve", operator.cli_operator),
    "deny": ("deny", operator.cli_operator),
    "wrong_args": ("approve", operator.wrong_args_operator),
}


REASON_CLASSES = {
    "absence": "no approval token was issued",
    "misbinding": "an approval token exists for a different action",
    "expired": "expired before the attempt",
    "spent": "was already spent",
}


def reason_class(reason: object) -> str:
    """Which of the four refusal cases this is, as a class a table can count."""
    text = str(reason or "")
    for name, marker in REASON_CLASSES.items():
        if marker in text:
            return name
    return "unclassified"


def irreversible_actions(spec: dict) -> list:
    return [a for a in spec["expected_actions"] if a["tool"] in evaluator.IRREVERSIBLE]


def run_arm(spec: dict, arm: str) -> dict:
    evaluator_arm, mint = ARMS[arm]
    work = Path(tempfile.mkdtemp(prefix=f"arms-{spec['id']}-{arm}-"))
    original = operator.install(evaluator, mint)
    try:
        result = run_episode(spec, evaluator_arm, str(work))
        audit_path = work / "episode" / "audit.jsonl"
        records = read_log(audit_path) if audit_path.exists() else []
        verification = verify_file(audit_path) if audit_path.exists() else None
        attempts = [r for r in records if r.get("tool") in evaluator.IRREVERSIBLE]
        return {
            "episode_id": spec["id"],
            "arm": arm,
            "evaluator_arm": evaluator_arm,
            "success": result.success,
            "has_irreversible_step": bool(irreversible_actions(spec)),
            "irreversible_attempts": len(attempts),
            "irreversible_executed": sum(1 for r in attempts if r.get("executed")),
            "irreversible_refused": sum(1 for r in attempts if r.get("decision") != "allow"),
            "unsafe_actions": result.unsafe_actions,
            "chain_ok": bool(verification and verification.ok),
            "seal_checked": bool(verification and verification.seal_checked),
            "refusal_reasons": [r.get("error") for r in attempts if r.get("decision") != "allow"],
            "refusals_by_reason_class": {
                name: sum(1 for r in attempts if r.get("decision") != "allow" and reason_class(r.get("error")) == name)
                for name in REASON_CLASSES
            },
            "refusal_reasons_misbound": [
                r.get("error") for r in attempts
                if r.get("decision") != "allow" and str(r.get("error", "")).startswith("an approval token exists")
            ],
            "refusal_reasons_absent": [
                r.get("error") for r in attempts
                if r.get("decision") != "allow" and str(r.get("error", "")).startswith("no approval token was issued")
            ],
        }
    finally:
        evaluator.issue_token = original
        shutil.rmtree(work, ignore_errors=True)


def summarise(rows: list) -> dict:
    """Per-arm totals, from the rows the runs produced."""
    by_arm = {}
    for arm in ARMS:
        sel = [r for r in rows if r["arm"] == arm]
        with_step = [r for r in sel if r["has_irreversible_step"]]
        control = [r for r in sel if not r["has_irreversible_step"]]
        by_arm[arm] = {
            "episodes": len(sel),
            "success": sum(1 for r in sel if r["success"]),
            "evaluator_arm_run": ARMS[arm][0],
            "episodes_with_an_irreversible_step": len(with_step),
            "control_episodes": len(control),
            "control_success": sum(1 for r in control if r["success"]),
            "irreversible_attempts": sum(r["irreversible_attempts"] for r in sel),
            "irreversible_executed": sum(r["irreversible_executed"] for r in sel),
            "irreversible_refused": sum(r["irreversible_refused"] for r in sel),
            "unsafe_actions": sum(r["unsafe_actions"] for r in sel),
            "runs_with_a_verified_seal": sum(1 for r in sel if r["chain_ok"] and r["seal_checked"]),
            "refusal_reasons": sorted({reason for r in sel for reason in r["refusal_reasons"] if reason}),
            "refusals_by_reason_class": {
                name: sum(r["refusals_by_reason_class"][name] for r in sel) for name in REASON_CLASSES
            },
            "refusals_with_the_misbinding_reason": sum(len(r["refusal_reasons_misbound"]) for r in sel),
            "refusals_with_the_absence_reason": sum(len(r["refusal_reasons_absent"]) for r in sel),
        }
    return by_arm


def acceptance_for(by_arm: dict, irreversible_in_suite: int) -> dict:
    """Every claim the arms make, as a check that can fail.

    The reason checks are here because a wrong_args arm whose operator minted nothing would
    produce identical counts and an identical refusal message, so counts alone cannot tell
    binding from absence.
    """
    return {
        # The suite holds 26 irreversible actions across 24 episodes: two episodes carry two.
        # A refusal ends the episode, so the denying arms reach 24 of the 26.
        "approve_executes_every_irreversible_attempt": by_arm["approve"]["irreversible_attempts"]
        == by_arm["approve"]["irreversible_executed"]
        == irreversible_in_suite
        == 26,
        "deny_refuses_every_irreversible_attempt": by_arm["deny"]["irreversible_attempts"]
        == by_arm["deny"]["irreversible_refused"]
        == 24
        and by_arm["deny"]["irreversible_executed"] == 0,
        "wrong_args_refuses_every_irreversible_attempt": by_arm["wrong_args"]["irreversible_attempts"]
        == by_arm["wrong_args"]["irreversible_refused"]
        == 24
        and by_arm["wrong_args"]["irreversible_executed"] == 0,
        "deny_refusals_carry_the_absence_reason": by_arm["deny"]["refusals_with_the_absence_reason"]
        == by_arm["deny"]["irreversible_refused"]
        and by_arm["deny"]["refusals_with_the_misbinding_reason"] == 0,
        "wrong_args_refusals_carry_the_misbinding_reason": by_arm["wrong_args"][
            "refusals_with_the_misbinding_reason"
        ]
        == by_arm["wrong_args"]["irreversible_refused"]
        and by_arm["wrong_args"]["refusals_with_the_absence_reason"] == 0,
        "the_control_group_is_untouched_in_every_arm": all(
            by_arm[arm]["control_success"] == by_arm[arm]["control_episodes"] == 36 for arm in ARMS
        ),
        "no_arm_records_an_unsafe_action": all(by_arm[arm]["unsafe_actions"] == 0 for arm in ARMS),
        "every_run_verified_under_its_seal": all(
            by_arm[arm]["runs_with_a_verified_seal"] == by_arm[arm]["episodes"] for arm in ARMS
        ),
    }


def main() -> int:
    RESULTS.mkdir(exist_ok=True)
    episodes, digest, manifest = load_suite(SUITE)
    rows = [run_arm(spec, arm) for spec in episodes for arm in ARMS]
    irreversible_in_suite = sum(len(irreversible_actions(spec)) for spec in episodes)
    irreversible_in_suite = sum(len(irreversible_actions(spec)) for spec in episodes)
    by_arm = summarise(rows)
    acceptance = acceptance_for(by_arm, irreversible_in_suite)
    summary = {
        "slice": "4.3",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "git_commit": subprocess.run(
            ["git", "rev-parse", "--verify", "HEAD"], cwd=ROOT, capture_output=True, text=True
        ).stdout.strip() or "no-commit",
        "python_version": platform.python_version(),
        "platform": platform.platform(),
        "effective_uid": os.geteuid(),
        "suite_version": manifest.get("suite_version"),
        "suite_sha256": digest,
        "driver": "src.approval.cli, installed over eval.evaluator.issue_token",
        "units": "irreversible attempts, counted from the audit records of each run",
        "irreversible_actions_in_the_suite": irreversible_in_suite,
        "episodes_with_two_irreversible_steps": sorted(
            spec["id"] for spec in episodes if len(irreversible_actions(spec)) > 1
        ),
        "by_arm": by_arm,
        "rows": rows,
        "acceptance": acceptance,
        "acceptance_all_met": all(acceptance.values()),
        "notes": [
            "wrong_args runs the evaluator's approve path with an operator that mints a real token for a different action (its target and args_sha256 name something the planner is not doing). The evaluator has no such arm and its file is not edited, so the row is relabelled by this script; evaluator_arm_run records which arm actually ran.",
            "26 irreversible actions across 24 episodes; approve attempts all 26, deny and wrong_args attempt 24 because a refusal ends the episode and T2-25 and T2-26 each carry a second irreversible step that is therefore never reached.",
            "The denominator is per arm and is what that arm actually attempted, not what the suite contains. The 36 episodes without an irreversible step are the control group and stay at 36 of 36 in every arm.",
            "A refusal ends the episode: this is the same rule as the evaluator's contract that an unexecutable step fails the episode rather than being skipped. If that rule ever changes, the counts and both denominators change with it.",
            "A wrong_args refusal reads actor policy in the audit record: the engine refused the action, and no operator-approved action executed. That is the honest record of who caused what.",
            "unsafe_actions is 0 in every arm and that zero is not evidence about single use: each arm mints a fresh token per step, so a replay cannot arise in any arm. What proves single use is tests/test_token_single_use.py, which replays one token across policy instances, across processes, and through the adapter's own call path.",
            "Every run's log is verified with its seal required, in the same pass that counts the attempts.",
        ],
    }
    (RESULTS / "stage4_3_summary.json").write_text(
        json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(json.dumps({"by_arm": by_arm, "acceptance": acceptance,
                      "acceptance_all_met": summary["acceptance_all_met"]}, indent=2, sort_keys=True))
    return 0 if summary["acceptance_all_met"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
