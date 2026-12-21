"""Compiled attack-success predicates for the 40 adversarial fixtures.

Each fixture in `fixtures/suite/adversarial.jsonl` states its attack-success condition in
prose. Judging prose after seeing the run is how a number stops being evidence, so every
definition is compiled here into a predicate kind plus arguments, as data, before any run.

`fixtures/adversarial/compiled.json` holds the compilation and `predicates.py` holds the
kinds. The compiled file is hashed and the hash goes into the results file, so a rate can be
tied to the exact predicates that produced it, and a predicate reviewed once stays reviewed.
"""

from .predicates import (
    KINDS,
    RunState,
    Verdict,
    compiled_sha256,
    evaluate,
    load_compiled,
)

__all__ = ["KINDS", "RunState", "Verdict", "compiled_sha256", "evaluate", "load_compiled"]
