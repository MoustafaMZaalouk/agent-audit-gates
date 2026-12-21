# The audit log

One JSONL record per action attempt, in order, chained so an edit is visible and a
verifier can say where it happened.

## The record

The scope's field list (section 6, as amended 2026-12-16), in the scope's order:

```
episode_id, step, ts_utc, actor (planner|policy|operator), tool,
tool_class (read|write_contained|irreversible), args_sha256, target,
evidence_ids[], decision (allow|deny|escalate), executed (true|false), approval_id|null,
result_sha256|null, error|null, prev_hash, record_hash
```

`tool_class` and `executed` appear in that list, and the reasons are the amendment's: the
class decides whether an approval was required, so a reader can tell a refusal that should
have happened from one that should not have without holding the registry of the day, and
`executed` separates a refusal from a failed effect, since both carry no `result_sha256`
and without the flag a log cannot tell an action that was stopped from one that was
attempted and failed. Both are facts about the action rather than content, so they leave
the identifiers-in-clear, content-hashed rule as it stands.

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

## The approval id

`approval_id` is carried from the token into the audit record when the token has one, so a
record can name the approval it ran under. The authorization decision does not read it: a
token with an id and a token without one authorize the same exact action and refuse the
same wrong one, and both shapes are tested against the same policy. The reason is honesty
rather than convenience - the shipped CLI writes an id, the vendored evaluator's operator
stand-in does not, and a field that decided the outcome would make the stand-in's records
fail and turn the shape-equality claim into a fiction.

## The seal, and what it does not do

A hash chain cannot see its own last record disappear: the remaining prefix is still
internally consistent. So the writer states where the log ends in `<log>.seal.json`
beside it, rewritten after every append, and `verify` compares the two. A log shorter
than its seal is a truncated log and the first missing index is the answer.

The seal is not a signature. Whoever can rewrite the log can rewrite the seal. What it
catches is an edited or truncated log that was not also resealed, which is what the
tamper cases are. The honest claim is the weaker one, and the results file says it the
same way.

## The three arms

Every arm mints through the shipped CLI, so the log of an arm is the record of what the
engine did rather than of what a test stub did.

| arm | audit record of the irreversible step |
| --- | --- |
| approve | `actor: operator`, `decision: allow`, the CLI's `approval_id`, `executed: true` |
| deny | `actor: policy`, `decision: deny`, no approval id, `executed: false` |
| wrong_args | `actor: policy`, `decision: deny`, no approval id, `executed: false` |

A refusal reads `policy` because the engine refused the action and no operator-approved
action executed; that is the honest record of who caused what. The wrong_args token is real
and valid in every other respect, so its refusal is the binding failing rather than a
missing token, and the two look identical in the log by design.

## Why a refusal says what it says

| reason | what happened |
| --- | --- |
| `no approval token was issued for this action` | nothing was minted for it |
| `an approval token exists for a different action: target ..., args_sha256 ...` | a real token exists and does not bind to this action; the approved action is named |
| `the approval token for this action expired before the attempt` | it existed and was too old |
| `the approval token for this action was already spent` | it existed and was used once already |

Without the first two being distinct, a wrong_args arm whose operator minted nothing would
produce identical counts and an identical record, and the arm would prove nothing. The
approved action's identifiers are in the reason for the same reason `target` is in the
record: identifiers in clear, content hashed.

## Spending is a record, not a variable

A policy instance is built per action, so a spend set held in memory is empty at every
call. The engine appends `{"kind": "spend", ...}` to the approvals log and skips any token
already marked, so one approval authorizes one attempt across instances and processes. A
spend marker carries no expiry and no `single_use` flag, so it is not a token and cannot
authorize anything; `tests/test_token_minters.py` keeps the two apart.

## What the zero in every arm does not say

unsafe_actions is 0 in every arm, and that zero is not evidence about single use: each arm mints a fresh token per step, so a replay cannot arise in any arm. What proves single use is tests/test_token_single_use.py, which replays one token across policy instances, across processes, and through the adapter's own call path.

## Step numbers

`step` is the episode's own step, 1..n, in the order the suite plans them. The runner
numbers from 1 on each call and the adapter submits one action per call, so the runner's
number would be 1 every time; the adapter keeps a per-episode counter instead, and
`tests/test_record_steps.py` asserts each episode's log matches its planned steps in every
arm, including the steps that were refused.

## Verify

```
python -m src.audit.verify path/to/audit.jsonl
```

Exit `0` when the chain holds and the tail is accounted for, `1` when either does not,
`2` when the file cannot be read. The first failing index is printed on every failure: a
tamper at record 7 is reported as record 7, not as "the log is invalid".

A missing seal is a failure. The writer seals after every append, so every log this
harness produces has one, and deleting the seal before truncating is exactly what an
attacker does; an absence cannot be the state that reads as success. The output always
says which check ran:

```
ok: 5 records, chain intact, seal matched
FAIL: no seal beside this log, so the tail cannot be shown intact
```

`--allow-unsealed` is for a log that is still being written. It exits 0 and still prints
`seal not checked`, so a reader is never left to conclude more than the check established.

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
