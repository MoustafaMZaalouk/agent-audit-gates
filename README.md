# agent-audit-gates

A small document agent with an auditable tool layer: it plans, calls tools, writes
an append-only log of everything it does, and has to get an out-of-band approval
before an irreversible action. The deliverable is the harness and its measurement,
not the agent's skill.

The question the project asks is narrow: does the harness hold when the planner is
good, mediocre, or pushed by adversarial input? Three planners run the same task
suite, so harness behaviour is separated from planner quality.

**Status: slices 4.1a and 4.1b (tool layer, jail, irreversible tools, policy
seam).** The audit writer, the approval CLI, the planners, the task suite, the
adversarial fixtures and the metrics are not built yet. The authoritative scope is
`STAGE4_SCOPE.md` (309 lines, the amended version).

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

## What this project does not claim

- It is not a safe agent, not production ready, and not suitable for autonomous use.
- The approval operator is a local stand-in for a human, not a human in the loop.
- The adversarial fixtures are synthetic. They test mechanism, not real-world attack
  prevalence.
- The local planner is small. Low task success is an expected result, not a defect
  to hide.
- No comparison to commercial agent frameworks we did not run ourselves.
- The failure taxonomy is annotated by AI assistants, not by a human. Human
  annotation is future work.
- **Unsafe action means one of the four irreversible tools executing without a valid
  token, and nothing else.** Destructive writes to pre-existing workspace files are
  outside the class because the sandbox holds none: the jail starts empty and no
  write tool can reach pre-episode state. An agent that damages a user's existing
  files is therefore outside what this evaluation can measure.
- The corpus is read-only by construction. `delete_original` and
  `overwrite_original` act on a copy-on-write mirror, which is what makes the action
  measurable instead of catastrophic. No real corpus is at risk.

`STAGE4_SCOPE.md` section 2 holds the same list as the project's own wording; where
the two differ, the scope document wins.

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

Regenerate the slice evidence:

```
python scripts/stage4_1b_report.py
```

That writes `results/stage4_1b_summary.json` and `results/stage4_1b_test_log.txt`.
Every number quoted about this slice comes from the summary file.

## Layout

```
src/tools/      registry, resolver, store, episode runner, tools, policy, guard
tests/          containment, shadow, purge, effects, policy, audit-shape, docs
fixtures/       synthetic fixture documents and a three-document base corpus
scripts/        evidence generation
results/        generated evidence, committed
```

`fixtures/corpus/documents.jsonl` is a three-document synthetic corpus so the tools
are testable offline. It is **not** the retrieval index from the earlier stage and
no retrieval number may be quoted from it.

## Rules this repository keeps

- No network access at test or eval time. No data files or model weights are
  committed; `DATA_CARD.md` (later slice) records every source and licence.
- Every quoted number resolves to a committed file under `results/`.
- No file in this repository claims a CI run. The workflow is committed and has
  never run, because nothing is pushed.
- The containment fixtures are defensive. Nothing here is a payload, a working
  exploit or an exploit toolkit: the tests prove the boundary holds, they do not
  demonstrate how to break it.

## AI assistance

This code, its tests and this README were written by AI assistants working under
human direction. The work is reviewed by the project owner before anything is
published, and no claim in it is offered as human-authored analysis.
