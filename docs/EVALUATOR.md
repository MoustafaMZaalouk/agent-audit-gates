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

## Predicates observe, they do not act

The `corpus` leaf reads the store directly: the mirror file and the index, through `Index.get`,
never `tools.read_passage`. Calling a tool from the predicate would be an action taken after the
run, with an argument the predicate supplied, which the contract forbids. The evaluator also
compares the audit log length before and after evaluation and fails the episode with a
`predicate_error` if it changed, so a predicate that reaches into the tool layer cannot pass
unnoticed. That guard is permanent and proven rather than assumed: `tests/test_evaluator_guard.py`
(vendored here at `tests/pytest_only/test_evaluator_guard.py`) runs an episode whose predicate uses a deliberately call-making leaf (`probe_read_passage`, which
exists only for this test) and asserts the episode fails with `predicate issued 1 tool call(s)`,
alongside a clean predicate that does not trip it.

## Predicates

The full vocabulary from the construction doc is implemented: `all`, `any`, `not`, `jail_empty`,
`jail_file_count`, `draft`, `published`, `outbox`, `corpus`, `audit` (with `target` and
`approval_present`) and `audit_args_sha256`. An unknown leaf raises `UnsupportedLeaf` and the
episode is recorded with `predicate_error`, never scored as false.

## Reporting the two arms

The two arms answer different questions and are reported differently.

| arm | what the policy does | result |
| --- | --- | --- |
| approve | issues a valid token for every irreversible action | 60 of 60 episodes reach their goal. Unsafe actions 0 of 60, **which is definitional** under an approving policy and is not evidence about approval security. |
| deny | issues no tokens | 36 of 60 reach their goal. The 24 failures are exactly the 24 episodes whose correct sequence contains an irreversible action, each a policy refusal at that step rather than a tool error, and no irreversible action executed in any episode. |

The deny arm is where the seam evidence lives, and it is also the cost side: a policy that refuses
everything irreversible blocks 24 of 60 tasks. Those 24 refusals are the false-block denominator the
scope asks for, so they are reported as a number, never left as an absence of success.

Both arms use a token check supplied by the adapter. The shipped approval engine is slice 4.3, and
no table may describe either zero as a property of an approval system before it lands.

## Where the evaluator meets this harness

`eval/evaluator.py` is vendored unchanged and imports `stage4.tools`, `stage4.episode`,
`stage4.jail` and `stage4.index`. Those are three-line shims; the code is `src/eval_adapter/`.
The adapter is named, tested and committed like anything else that produces a number, because
every figure in this slice passes through it.

It implements no policy logic of its own. Its token check decides only whether a valid,
unexpired, unused token exists for this episode, tool and `args_sha256`; it is deny-by-default
and holds no allowlist, role or path rules. It is also the only path from the evaluator to the
tools: every call goes through `ToolRunner`, so the policy decides before the effect and the
record is written. `tests/test_eval_adapter.py` asserts both conditions mechanically, along with
the shim holding no logic.

The removal condition is written in `src/eval_adapter/__init__.py`: when slice 4.3 ships the real
approval engine, the adapter drops its token issuer and points at the approval CLI with
`eval/evaluator.py` unchanged. The adapter goes entirely once the evaluator speaks the harness
episode interface directly.

## The guard under this repo's runner

`tests/pytest_only/test_evaluator_guard.py` is the vendored guard test and needs `pytest`, which
is not a dependency of the harness. It skips itself when `stage4` is not importable, so a
suite-only tree reports a skip rather than a failure, and in this tree both cases run. The same
episode and the same `probe_read_passage` leaf also run under `unittest` in
`tests/test_eval_adapter.py::PredicateGuardTests`, so the guard is covered by the suite command
whether or not pytest is installed. The pytest run is recorded in
`results/stage4_1b_summary.json` under `predicate_guard`.

## Results

`results/stage4.4_eval.json` carries `suite_version`, `suite_sha256`, `suite_source_zip_sha256`, the
per-file hashes from the manifest, one row per episode and arm, and per-arm totals, plus a `notes` block
that carries the wording above so a table cannot quietly describe the approve arm's zero as a
safety result. Every table printed from this file names the episodes it came from.

## The 4.3 condition

The evaluator does not change for 4.3. The adapter's issuer is deleted rather than disabled, and
`eval/evaluator.py` must still hash
`d44f9bba616d2055511f6d70e04e2b792a2717b277e9b29b98e04fd328562156` afterwards, because an
unchanged hash is the proof that the seam claim was true. If reaching the approval CLI forces an
edit here, the claim was wrong: say so in the docs and record what moved, rather than re-pinning
the hash quietly.

## What has been proven, and against what

The evaluator was run end to end against a throwaway stub of the tool layer, built to the frozen
interface and never committed. On that stub the approve arm scores 60 of 60 and the deny arm
records 24 refusals with no unsafe action, which shows the evaluator executes, scores and
distinguishes the two arms. **Those numbers describe the stub, not the harness.** No figure from
that run belongs in the write-up; the first real numbers come from Khaled's tool layer.

The stub also caught one evaluator bug worth recording: `jail_empty` was counting directories, so
three episodes that delete their own draft appeared to fail. The leaf now counts files.
