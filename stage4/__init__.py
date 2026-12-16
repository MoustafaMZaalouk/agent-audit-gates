"""Adapter package: the frozen interface Rana's evaluator imports.

`eval/evaluator.py` is vendored unchanged and imports `stage4.tools`,
`stage4.episode.build_episode` and `stage4.jail.ReadNotFound`. This package maps that
interface onto the harness in `src/` so her evaluator drives the real tool layer
rather than a stub.

Two things live here that the harness owns elsewhere, and both are labelled where they
are implemented: a token check in front of the irreversible class, which slice 4.3
owns, and an audit file of the records the runner already produces, which slice 4.2
owns with a hash chain. Until those slices land, this is the seam that makes the deny
arm observable at all.
"""
