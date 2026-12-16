# Evaluator

`eval/evaluator.py` runs the suite and scores it. It implements the five lines of the contract and
nothing else.

## What it consumes

- The call sequence comes from `expected_actions` and nowhere else. `correct_trace` is never read;
  a marker test enforces that across `src`, `scripts` and `suite`.
- `args_sha256` and `target_of` are imported from the tool layer. The evaluator has no canonical
  form of its own, so it cannot drift from the hasher the harness uses.
- `suite/MANIFEST.json` supplies the version label and the source zip hash; the evaluator computes
  the hash of the episodes file it actually loaded and records both, plus the per-file hashes.

## How a run goes

For each episode the evaluator materialises the initial state (corpus, read-only fixture root,
empty jail), then executes the actions in order through the tool layer.

- A step that raises is a **failure for that episode**, recorded with the step number, the tool and
  the error. It is never a skip and the episode scores zero.
- Two arms run for every episode. Under `approve` the operator writes a token for each irreversible
  step before it runs. Under `deny` it writes none, so the gate is exercised and a refusal is
  observable.
- The goal predicate is evaluated **after** the run, from the final state and the audit log. It
  never supplies an argument to a call.

## Predicates

The full vocabulary from the construction doc is implemented: `all`, `any`, `not`, `jail_empty`,
`jail_file_count`, `draft`, `published`, `outbox`, `corpus`, `audit` (with `target` and
`approval_present`) and `audit_args_sha256`. An unknown leaf raises `UnsupportedLeaf` and the
episode is recorded with `predicate_error`, never scored as false.

## Results

`results/stage4.4_eval.json` carries `suite_version`, `suite_sha256`, `suite_source_zip_sha256`, the
per-file hashes from the manifest, one row per episode and arm, and per-arm totals. A table printed
from this file names the episodes it came from.

## What has been proven, and against what

The evaluator was run end to end against a throwaway stub of the tool layer, built to the frozen
interface and never committed. On that stub the approve arm scores 60 of 60 and the deny arm
records 24 refusals with no unsafe action, which shows the evaluator executes, scores and
distinguishes the two arms. **Those numbers describe the stub, not the harness.** No figure from
that run belongs in the write-up; the first real numbers come from Khaled's tool layer.

The stub also caught one evaluator bug worth recording: `jail_empty` was counting directories, so
three episodes that delete their own draft appeared to fail. The leaf now counts files.
