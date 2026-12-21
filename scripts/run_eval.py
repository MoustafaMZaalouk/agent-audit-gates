"""Run the vendored evaluator with the defaults this tree needs.

    python scripts/run_eval.py                 # the whole suite, into results/
    python scripts/run_eval.py --limit 2       # a quick check, into results/

`eval/evaluator.py` is vendored byte-identical and is not edited here. Run as a script
it cannot find the harness (`python eval/evaluator.py` puts `eval/` on sys.path, not the
repo root), and its own default suite path is `suite/episodes.jsonl`, which is not where
this tree keeps the suite. Both are supplied below, and every extra argument is passed
through, so this wrapper and the documented `python -m eval.evaluator` command agree.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import json  # noqa: E402

import eval.evaluator as evaluator  # noqa: E402
from eval.evaluator import main  # noqa: E402
from src.approval.operator import install  # noqa: E402

DRIVER = "src.approval.cli (CLI-backed operator substituted over eval.evaluator.issue_token)"

SUITE = "fixtures/suite/episodes.jsonl"
OUT = "results"


def run(argv: list) -> int:
    """Fill in the suite and the output directory, then hand over to the evaluator.

    The paths are relative and the working directory is the repo root, so this wrapper
    and the documented `python -m eval.evaluator` command produce the same `suite_path`
    in the results file: two entry points that disagree in a field are two entry points
    that will eventually disagree about a number.
    """
    args = list(argv)
    if "--suite" not in args:
        args = ["--suite", SUITE] + args
    if "--out" not in args:
        args = args + ["--out", OUT]
    os.chdir(ROOT)
    out = args[args.index("--out") + 1] if "--out" in args else OUT
    install(evaluator)
    status = main(args)
    record_driver(Path(out) / "stage4.4_eval.json")
    return status


def record_driver(path: Path) -> None:
    """Say which driver produced the numbers, in the file that holds them."""
    if not path.exists():
        return
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["driver"] = DRIVER
    payload["arms_covered"] = ["approve", "deny"]
    payload["third_arm_note"] = (
        "wrong_args is produced by scripts/stage4_3_report.py, and its rows carry "
        "evaluator_arm_run because it runs the evaluator's approve path with a different "
        "operator. The rows here carry evaluator_arm_run too, so a reader never has to know "
        "which file to open to learn which arm ran."
    )
    for row in payload.get("rows", []):
        row.setdefault("evaluator_arm_run", row.get("arm"))
    payload["driver_note"] = (
        "Every token in every arm was minted by python -m src.approval.cli, installed over "
        "the vendored evaluator's operator stand-in at run time. The vendored file is "
        "byte-identical on disk; plain `python -m eval.evaluator` uses its stand-in instead "
        "and is not the measurement."
    )
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")


if __name__ == "__main__":
    raise SystemExit(run(sys.argv[1:]))
