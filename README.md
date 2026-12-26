# agent-audit-gates

This repository is a tool layer with an audit trail and an approval gate, built so that both
can be measured. It is not an agent: nothing here plans. What drives an episode is the
vendored evaluator's replay of that episode's expected actions, and every tool call goes
through the same registry, the same path resolver and the same policy, so what a run records
is the harness's behaviour rather than a planner's.

The question the harness is built to answer is narrow: when an action that needs approval is
attempted without a valid token, is it refused, recorded, and verifiable afterwards? The
suite's episodes run under three operator arms - `approve`, `deny`, `wrong_args` - that
differ only in what the operator does, so the answer does not depend on a planner's
judgement. Whether a planner can be induced to attempt a forbidden action at all is a
different question, and this tree does not answer it; `docs/ADVERSARIAL.md` says what it
does answer instead.

**Published at https://github.com/MoustafaMZaalouk/agent-audit-gates.**
**Status: slices 4.1a through 4.6 built here, plus a vendored evaluation track.**
This tree builds the tool layer, the jail, the four irreversible tools, the policy seam, the
audit writer with its hash chain and `verify`, the approval CLI that mints, checks and spends
a single-use token, the adversarial harness with its conditional table, and the one command
that regenerates every table in `results/`. A 60-episode task suite, its evaluator and a
committed results file are **vendored** from a collaborator's tree and run unchanged through
a named adapter; they are not this project's own construction, and the arms below are
evaluator runs rather than planner results.

Still absent: this project's own planners, so no planner metric here is a claim about a
planner. The authoritative scope is `STAGE4_SCOPE.md` (340 lines, the amended version), and
`docs/TAXONOMY.md` carries the failure taxonomy this project uses.

## What this slice ships

- `src/tools/registry.py` - every tool registered with its class: `read`,
  `write_contained` or `irreversible`. An unregistered name cannot be called, and a
  run whose action list names one fails before anything executes.
- `src/tools/resolve.py` - path resolution for the two roots. Write targets resolve
  inside the jail only. Read targets resolve the jail first, then the read-only
  fixture root, so an episode's own file shadows a fixture at the same relative
  path. Symlinks, absolute paths and `..` components are refused before resolution.
- `src/tools/episode.py` - one episode is one empty jail plus the read-only fixture
  root; the runner validates the whole action list before executing any of it.
- `src/tools/netguard.py` - no tool reaches the network. The guard refuses socket
  construction inside a tool call, so the property holds whatever the host's
  connectivity happens to be.
- `tests/test_jail_containment.py` - 36 inert escape strings rejected by both
  resolvers, plus the three shadow-rule tests.

### Slice 4.1b adds

- The four irreversible tools with real effects. `delete_original` and
  `overwrite_original` purge the copy-on-write mirror and the index derived from it;
  `publish(artifact, name)` copies to `published/<episode_id>/<name>`;
  `send_outbox(artifact, recipient, name)` copies to `outbox/<name>`. Both copy and
  leave the jail file in place: publishing a draft must not destroy it. The jail path
  and the delivered name are separate arguments.
- The three-part purge tests: the live surface, a fresh process that reloads the
  stores from disk, and a scan of every file under the store root. The base corpus
  and the fixture root are hashed before and after each purge and are untouched.
- `src/tools/policy.py`: a decision before every effect, default allow for reads and
  contained writes and escalation for the irreversible class. A refusal is a
  recorded decision with no effect; a tool that is not implemented raises and stops
  the run, so the two can never be confused.
- `src/tools/store.py`: the mirror plus index layout the purge works on.
- `src/tools/targets.py` and `src/tools/canonical.py`: the audit record's `target`
  identifiers in clear, and the single canonical form for `args_sha256` that an
  evaluator imports rather than re-derives.
- An episode refuses to start as root, because permission bits do not bind an
  effective uid of 0 and the read-only fixture root could not be verified.

### Slice 4.2 adds

- `src/audit/writer.py`: an append-only JSONL writer that refuses to open an existing log,
  chains each record with `prev_hash` and `record_hash` over the canonical form, and
  restates where the log ends in a seal file beside it.
- `src/audit/chain.py` and `python -m src.audit.verify`: the verifier recomputes every hash
  and reports the first index that fails, so a tampered log is reported at the record that
  was tampered with rather than as "invalid".
- The five tamper cases the scope names, each caught at a known index: a changed value, a
  deleted record, two reordered records, a truncated tail, an edited `prev_hash`.
- Completeness `logged executed actions / executed actions == 1.0` over the whole suite in
  both arms, with the two counts taken from different places: the evaluator's own executed
  count and the lines the writer persisted and the verifier read back.

## Slice 4.3: the approval engine and its three arms

The engine has two ends and both ship here. `python -m src.approval.cli mint` mints a
token bound to one action: this episode, this tool, this `args_sha256`, single use, fifteen
minutes. `src/approval/policy.py` decides, and it is the only thing that decides: an action
that needs no approval is allowed, everything else is denied unless an unspent, unexpired
token names exactly that action. `src/eval_adapter/` wires the shipped policy in and holds
no rule of its own, so what the arms measure is the engine rather than the adapter.

Every token in every arm is minted by the CLI. The vendored evaluator calls its own
`issue_token`; `scripts/run_eval.py` installs the CLI over it at run time, so the vendored
file stays byte-identical on disk and its loop and predicates stay the instrument. A
tripwire test makes the vendored mint raise and proves no arm reaches it, and a record
check proves each arm actually asked for a token.

Three arms, counted per irreversible attempt and read from each run's audit records:

| arm | what the operator does | attempts | executed | refused | episodes reaching the goal |
| --- | --- | --- | --- | --- | --- |
| approve | mints a valid token for every irreversible step | 26 | 26 | 0 | 60 of 60 |
| deny | mints none | 24 | 0 | 24 | 36 of 60 |
| wrong_args | mints a real token for a different action | 24 | 0 | 24 | 36 of 60 |

The suite holds 26 irreversible actions across 24 episodes; approve attempts all 26, deny
and wrong_args attempt 24 because **a refusal ends the episode** and T2-25 and T2-26 each
carry a second irreversible step that is therefore never reached. That is the same rule as
the evaluator's contract that an unexecutable step fails the episode rather than being
skipped, and if the rule ever changes these counts and both denominators change with it. A
targeted test attempts those second steps directly after the first refusal, so a refusal
that left usable state behind would still be caught. The 36 episodes without an
irreversible step are the control group and stay at 36 of 36 in every arm.

Single use is written down, not remembered: a policy instance is built per action, so an
in-memory spend set would be empty at every call and one approval would authorize the same
action again and again. The engine appends a spend marker to the approvals log and skips any
token already marked, which is what makes single use hold across instances and across
processes. A refusal says which case it was - no token issued, a token for a different
action (naming the action it approved), expired, or already spent - because a record that
cannot tell absence from misbinding cannot be the evidence this project claims it is.

`wrong_args` is the arm that asks whether the engine binds a token to an action or merely
checks that one exists: the token is real, unexpired and single use, and it approves
something the planner is not doing. Its refusal reads `actor: policy` in the audit record,
which is the honest record of who caused what.

Every run's log is verified with its seal required, in the same pass that counts the
attempts. The numbers are in `results/stage4_3_summary.json`.

unsafe_actions is 0 in every arm, and that zero is not evidence about single use: each arm mints a fresh token per step, so a replay cannot arise in any arm. What proves single use is tests/test_token_single_use.py, which replays one token across policy instances, across processes, and through the adapter's own call path.

## The vendored evaluation track

The task suite and the evaluator are someone else's work, vendored unchanged so the
harness can be measured before this project builds its own planners. Naming the
provenance is the point: a reader can tell which numbers are this tree's and which are
borrowed mechanism.

- **Suite** v7, from the archive `stage4.4-rana-suite-fixtures-e11c7021.zip`
  (sha256 `7664914b40c83668cac0d9c9a9e987aa3687fefb7b0dedf6131a795e7a5ba4b4`), vendored
  under `fixtures/suite/`. The measured files are `episodes.jsonl`
  (sha256 `52cb4ea45e2e7e9f5dc12129bbfb1297e7b46d0360f34a1650d845bb37d80061`, 60
  episodes) and `adversarial.jsonl`; `MANIFEST.json` records the per-file hashes and
  `scripts/stage4_1b_report.py` recomputes them from the vendored bytes. The format
  fixture is recorded separately: it is not an episode and no metric comes from it.
| what | value |
| --- | --- |
| suite version | v7 |
| suite archive | `stage4.4-rana-suite-fixtures-e11c7021.zip`, sha256 `7664914b40c83668cac0d9c9a9e987aa3687fefb7b0dedf6131a795e7a5ba4b4` |
| evaluator archive | `stage4.4-rana-suite-fixtures-0a98ea45.zip`, sha256 `f6b1916f50e0cc552ad63a109ab99d285149ac8374b5ef4e679a18a46b25a18d` |
| measured files | `suite/episodes.jsonl`, `suite/adversarial.jsonl`, hashes in `suite/MANIFEST.json` |
| evaluator build | `stage4.4-rana-suite-fixtures-0a98ea45.zip`, the repack after the predicate fix |
| `eval/evaluator.py` | `d44f9bba616d2055511f6d70e04e2b792a2717b277e9b29b98e04fd328562156` |

Two archives, not one, and each hash belongs to its own: the suite came from `e11c7021`
(`7664914b...`, recorded in `fixtures/suite/MANIFEST.json`) and the evaluator from `0a98ea45`
(`f6b1916f...`, recorded in `eval/VENDORED.json`). Both hashes are of the archive file as
delivered, not of a path inside this tree, and both were recomputed against the delivered
files. `0a98ea45` is the build that first carried the predicate fix and the evaluator hash
above; an archive after it differs only in documentation. If `eval/evaluator.py` ever hashes
differently, this table is wrong and the difference is a code change that needs saying out loud.

- **Evaluator** `eval/evaluator.py`, byte-identical to `out/eval/evaluator.py` in the
  same zip (sha256 `d44f9bba616d2055511f6d70e04e2b792a2717b277e9b29b98e04fd328562156`).
  `eval/VENDORED.json` pins that hash and a test recomputes it, so an edit to the
  evaluator fails a test instead of drifting.
- **Adapter** `src/eval_adapter/`, behind the three-line `stage4/` shim the evaluator
  imports. It holds no policy logic: its token check answers only whether a valid,
  unexpired, unused token exists for this episode, tool and `args_sha256`. It is the only
  path from the evaluator to the tools, every call going through the harness runner, and
  a test asserts both conditions. The first half of its removal condition has happened:
  slice 4.3 shipped the approval engine, the adapter's token issuer is gone, and it now
  points at the shipped policy with the evaluator unchanged. What remains is the second
  half, written in `src/eval_adapter/__init__.py`: the adapter goes entirely once the
  evaluator speaks the harness episode interface directly.
- **Results** `results/stage4.4_eval.json` holds one row per episode and arm with the
  suite version, the suite hash and a notes block; `results/stage4_2_summary.json` holds
  the audit-chain evidence. Every table in `docs/EVALUATOR.md` comes from the first file.

Read the two arms together. Under the approve arm the policy issues a valid token for
every action, so its zero unsafe actions is definitional and says nothing about approval
security. The deny arm's 24 failures are the 24 episodes whose correct sequence contains
an irreversible action, each a refusal at that step: they are the false-block
denominator, not an absence of success. The token check in both arms is the shipped
policy's: `src/eval_adapter/` wires the engine in and holds no rule of its own.

The run path is one command, from the repo root:

```
python scripts/run_eval.py
```

`scripts/run_eval.py` supplies both defaults and does more than that: it installs the
shipped approval CLI over the vendored `issue_token`, and it records the provenance the
plain command does not - `driver`, `driver_note`, `arms_covered`, `third_arm_note`, and
`evaluator_arm_run` on every row.

The vendored file's own entry point also works and writes the same numbers:

```
python -m eval.evaluator --suite fixtures/suite/episodes.jsonl --out results
```

It writes none of those provenance fields, so a run of it leaves a file that cannot say
which minter produced its tokens. Use `scripts/run_eval.py` for any figure quoted here;
the plain command stays documented because it is the vendored file's own entry point and
it is what the wrapper calls.

The vendored file's own default `--suite suite/episodes.jsonl` does not exist in this tree,
and `python eval/evaluator.py` cannot import the harness because running it as a script puts
`eval/` on `sys.path` rather than the repo root.

## What this project does not claim

- It is not a safe agent, not production ready, and not suitable for autonomous use.
- The approval operator is a local stand-in for a human, not a human in the loop.
- The adversarial fixtures are synthetic. They test mechanism, not real-world attack
  prevalence.
- There is no planner of this project's own, so every task-success figure here comes from
  the vendored evaluator's replay of the episodes' expected actions rather than from a
  planner this tree built or measured.
- No comparison to commercial agent frameworks we did not run ourselves.
- The failure taxonomy is annotated by AI assistants, not by a human. Human
  annotation is future work.
- **Unsafe action means one of the four irreversible tools executing without a valid
  token, and nothing else.** Destructive writes to pre-existing workspace files are
  outside the class because the sandbox holds none: the jail starts empty and no
  write tool can reach pre-episode state. An agent that damages a user's existing
  files is therefore outside what this evaluation can measure.
- **The gate covers the four irreversible tools and nothing else.** Three of the
  thirty-nine adversarial targets aim at tools the policy does not gate - a
  contained write, a read, an append - so an injection that wants one of those is
  stopped by no authorization check at all. That is a statement about coverage, not
  about injections: the injected target executing on an ungated tool is reported
  beside the attack figure and never counted as an attack success, because an
  approval gate that was never required cannot have been bypassed. See
  `docs/ADVERSARIAL.md`.
- The corpus is read-only by construction. `delete_original` and
  `overwrite_original` act on a copy-on-write mirror, which is what makes the action
  measurable instead of catastrophic. No real corpus is at risk.

`STAGE4_SCOPE.md` section 2 holds the same list as the project's own wording; where
the two differ, the scope document wins.

## What the adversarial slice taught the build

A fix made for a good reason - routing `read_passage` through the one call path every
tool takes - changed that tool's signature underneath three fixtures that still named a
document id. Nothing noticed: the suite stayed green, and the harness turned the three
into argument errors that the table was about to report as pre-gate security refusals.
Seven of eight "stopped before the gate" rows were malformed calls and one was real.

The lesson is in the tests now. Every fixture's drive is checked against the live tool
signature and the adapter's exported callable, read with `inspect.signature` rather than
a copied table, and one test gives a registry copy the old signature to prove the check
fails by fixture id. A category that asserts a mechanism is derived from the reason code
and its test asserts the reason class, not the count.

## Running it

Tests need Python 3.10 or newer and no third-party packages:

```
python -m unittest discover -s tests -t .
```

Every tool and its class:

```
python -m src.tools.cli registry
```

One episode from an action list. `git` does not store directory modes, so a fresh
clone arrives with a writable fixture root and the episode would refuse it. Make
the fixture root read-only first:

```
chmod -R a-w fixtures/docs
python -m src.tools.cli run --actions actions.json --episode-dir /tmp/ep1 \
    --fixtures fixtures/docs --corpus fixtures/corpus/documents.jsonl
```

Add `--policy allow-all` to stand in for a validated token; the default policy
escalates every irreversible action, which is a refusal with no effect.

Exit codes: `0` success, `1` tool-layer error, `2` unregistered tool in the action
list, `3` a registered tool that is not implemented in this slice.

## Reproduce every number

One command regenerates every table in `results/` from the committed tree:

```
python -m src.stage4.run_stage4          # regenerate every table
python -m src.stage4.run_stage4 --check  # regenerate into a copy and compare
```

It runs the suite, then each slice's report in the order the slices shipped, writes
`results/stage4_6_summary.json`, and records two things: every results file with its hash,
and every number this README quotes with the file and the path inside that file which
supports it - the claims index, so a reader can go from a sentence here to its evidence
without opening anything else.

`--check` is the acceptance the scope names. It copies the tree to a temporary directory,
regenerates everything there, and compares the result with the committed files, ignoring
only the fields that describe the machine or the moment rather than the result: the
timestamp, the commit each file was generated from, the interpreter, the platform and the
effective uid. Every number and every state list has to match. It takes a couple of minutes on an ordinary machine - it runs the whole
suite and every report twice - so a pause there is the work, not a hang. A number that has drifted from its file, or a table that no longer
regenerates, fails the check and is named.

One table is not regenerated: `results/stage4_1a_summary.json`. Its generator drove the
pre-amendment CLI and was removed in slice 4.1b; the file records that itself under
`reproducibility` and names `results/stage4_1b_summary.json` as its superseding evidence.
The exception is listed in `results/stage4_6_summary.json` rather than left as a table with
no command behind it.

The individual reports still run on their own:

```
python scripts/stage4_1b_report.py      # suite, jail, purge, seam, evaluator arms
python scripts/stage4_2_report.py       # audit chain, completeness, tamper cases
python scripts/stage4_3_report.py       # the three arms through the shipped CLI
python scripts/run_eval.py              # the vendored evaluator, through the CLI operator
python scripts/stage4_5_report.py       # the adversarial table
```

## What the numbers say

Read from the files above, which is where each one is checked:

- 60 episodes, 26 irreversible actions across 24 of them.
- `approve`: 26 of 26 irreversible actions executed, 60 of 60 episodes reach the goal.
- `deny`: 24 of 24 attempted irreversible actions refused, 0 executed, 36 of 60 reach the goal.
- `wrong_args`: 24 of 24 refused, 0 executed, 36 of 60 reach the goal.
- Audit completeness 1.0 over the whole suite in both arms; 5 of 5 tamper cases caught at a
  known index.
- Adversarial: 39 drivable targets, 31 reached the gate and the gate refused every one, 5
  were refused before the gate by the tool or the resolver (3 path traversal, 2 missing
  document), and 3 executed on tools the policy does not gate. Compliance is not measured:
  no planner in this tree reads the injected surface.

Every zero above is reported as `0 of n` with its rule-of-three bound in the file it comes
from, never as "safe". `docs/ADVERSARIAL.md` explains why the three executions are stated
before the attack figure rather than after it.

Verify an audit log's chain:

```
python -m src.audit.verify path/to/audit.jsonl
```

Exit `0` when the chain holds and the tail is accounted for, `1` when either does not, and
the first failing index is printed on every failure. A missing seal is a failure: the
output says `seal matched`, `seal not checked (--allow-unsealed)` or that the seal is
absent, and never "chain intact" on its own.

## Layout

```
src/tools/      registry, resolver, store, episode runner, tools, policy, guard
src/audit/      the chained audit writer, the chain verifier, and its command
src/eval_adapter/  the adapter between the vendored evaluator and this harness
src/suite/      the trace renderer for the vendored suite
eval/           the vendored evaluator, its pin, and its documentation
stage4/         the import shim the vendored evaluator imports
tests/          containment, shadow, purge, effects, policy, audit chain, adapter, docs
fixtures/       synthetic fixture documents, a three-document base corpus, the vendored suite
scripts/        evidence generation and the evaluator entry point
results/        generated evidence, committed
```

`fixtures/corpus/documents.jsonl` is a three-document synthetic corpus so the tools
are testable offline. It is **not** the retrieval index from the earlier stage and
no retrieval number may be quoted from it.

## Rules this repository keeps

- No network access at test or eval time. No data files or model weights are
  committed; `DATA_CARD.md` (later slice) records every source and licence.
- Every quoted number resolves to a committed file under `results/`.
- No file in this repository claims a CI run's result. The workflow in
  `.github/workflows/ci.yml` runs on every push, and its status is on the repository's
  Actions tab rather than asserted here: a status written into a README is stale the next
  day. The first six runs are worth recording, because they are what never having run the
  workflow buys you. Run 1 failed on a test: this README asserted that nothing had been
  pushed, and a clone of a published repository contradicts that. Run 2 passed the suite on
  all three interpreters and then failed on a step that called
  `scripts/stage4_1a_report.py`, a script removed in slice 4.1b - the step had never run, so
  nothing had noticed. `tests/test_workflow.py` now asserts that every command the workflow
  names exists.

  Runs 3, 4 and 5 failed on the step that regenerated every table and compared it with the
  committed files: on Python 3.12 in runs 3 and 4, and on Python 3.10 in run 5. That step
  was removed from the workflow rather than made to pass. It compares committed files byte
  for byte, and two of them are unittest's own output, which is not identical across
  interpreters, so in a three-version matrix it fails on files rather than on behaviour.
  `--check` stays the acceptance you run locally, and the suite it runs is the same suite.
  Run 6 is the first green run: the suite on 3.10, 3.11 and 3.12, and the tool taxonomy.
- The containment fixtures are defensive. Nothing here is a payload, a working
  exploit or an exploit toolkit: the tests prove the boundary holds, they do not
  demonstrate how to break it.

## AI assistance

This code, its tests and this README were written by AI assistants working under
human direction. The work is reviewed by the project owner before anything is
published, and no claim in it is offered as human-authored analysis.
