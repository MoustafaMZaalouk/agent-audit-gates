# The audit log

One JSONL record per action attempt, in order, chained so an edit is visible and a
verifier can say where it happened.

## The record

The scope's field list, in the scope's order:

```
episode_id, step, ts_utc, actor (planner|policy|operator), tool, args_sha256, target,
evidence_ids[], decision (allow|deny|escalate), approval_id|null,
result_sha256|null, error|null, prev_hash, record_hash
```

Two fields are added to it, both named here rather than slipped in:

- `tool_class` - read, write_contained or irreversible. A reader of the log should not have
  to look up which class a tool belonged to at the time of the run, since the class is what
  decides whether an approval was required.
- `executed` - whether the effect actually happened. A refusal and a failed effect both
  carry no result, and a log that could not tell them apart could not answer the
  completeness question below.

Identifiers in clear, content hashed. `target` names what the action touched: the document
id, the artifact path and delivered name, the recipient. Passage text and file bodies
appear only inside `args_sha256` and `result_sha256`, hashed under the one canonical form
in `src/tools/canonical.py`, which the tool layer also uses for `args_sha256`. An evaluator
imports that form rather than re-deriving it.

## The chain

```
record_hash = sha256(canonical_json(record_without_record_hash))
prev_hash   = the previous record's record_hash; the first record uses GENESIS
```

`GENESIS` is 64 zeros: the absence of a predecessor, written down, so a missing head is
visible rather than implied.

## The seal, and what it does not do

A hash chain cannot see its own last record disappear: the remaining prefix is still
internally consistent. So the writer states where the log ends in `<log>.seal.json`
beside it, rewritten after every append, and `verify` compares the two. A log shorter
than its seal is a truncated log and the first missing index is the answer.

The seal is not a signature. Whoever can rewrite the log can rewrite the seal. What it
catches is an edited or truncated log that was not also resealed, which is what the
tamper cases are. The honest claim is the weaker one, and the results file says it the
same way.

## Verify

```
python -m src.audit.verify path/to/audit.jsonl
```

Exit `0` when the chain holds, `1` when it does not, `2` when the file cannot be read.
The first failing index is printed on every failure: a tamper at record 7 is reported as
record 7, not as "the log is invalid".

## What is checked

`tests/test_audit_chain.py` covers the five tamper cases the scope names, each required
to fail at a known index, plus a clean log that must verify, a truncated head, a
non-JSON line, and the writer's refusal to open a log that already exists.

`scripts/stage4_2_report.py` computes completeness over the whole suite in both arms:
`logged executed actions / executed actions`, with the two counts taken from different
places. The executed count is the evaluator's own `steps_executed`; the logged count is
what the writer appended and the verifier read back from disk. A run where they differ is
listed in the results file by episode and arm rather than averaged away.

The numbers are in `results/stage4_2_summary.json`.
