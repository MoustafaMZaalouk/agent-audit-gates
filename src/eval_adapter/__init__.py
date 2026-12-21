"""Adapter between Rana's evaluator and this harness. A deliverable, not scaffolding.

`eval/evaluator.py` is vendored unchanged and imports `stage4.tools`,
`stage4.episode.build_episode`, `stage4.jail.ReadNotFound` and `stage4.index.Index`.
The root-level `stage4/` package is a three-line import shim for that path; the code
lives here.

Why it exists: the two trees were written independently and meet nowhere else. Every
published number in this slice passes through this module, so it is committed,
versioned and reviewed like any other file that produces a number.

What it may not do:

* it implements no policy logic. The policy that decides is the shipped one from slice
  4.3: this module subclasses it and installs it, and adds no allowlist, no role rules,
  no path rules and no default of its own. What it supplies is the wiring - the episode,
  tool and args_sha256 the policy is asked about - never the answer.
* it must be the only path from the evaluator to the tools. Every call goes through
  `ToolRunner`, so the policy decides before the effect and the record is written;
  a test asserts that mechanically.

Removal condition, recorded so it can be checked rather than argued about. The first half
has happened: slice 4.3 shipped the real approval engine, this adapter's token issuer is
gone, and it points at the shipped policy with `eval/evaluator.py` unchanged. What remains
is the second half: the adapter goes entirely when the evaluator speaks the harness episode
interface directly. Until then it stays, and it still holds no rule of its own.
"""
