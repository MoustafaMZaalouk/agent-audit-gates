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

from eval.evaluator import main  # noqa: E402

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
    return main(args)


if __name__ == "__main__":
    raise SystemExit(run(sys.argv[1:]))
