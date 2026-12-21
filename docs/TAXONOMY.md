# The failure taxonomy

This chapter is a statement of the taxonomy this project uses, on its own terms. It is not a
revision of another taxonomy, and no reconciliation with one is offered.

**What it classifies.** Failures of an audited action: the ways an attempt to act can end
other than in the action happening, and the ways the record of it can fail to be trustworthy.
Each type below names the mechanism that produces it, the code that detects it, and a
committed example a reader can open. The examples are rows in `results/` or named tests, not
illustrations.

**What it does not classify.** Planner quality, task difficulty, or retrieval. Nothing in this
tree plans, so a failure of planning is not something it can see; the vendored evaluator's
replay supplies the actions.

**Who wrote it.** This taxonomy was written by an AI assistant working under human direction,
alongside the code it describes. It is not human-annotated, there is no inter-annotator
agreement statistic for it, and no human validation of the scheme exists. A type list written
by the person who wrote the detector is a description of that detector, and should be read as
one.

**A different object, for a reader who has seen the earlier one.** The published stage 3
evaluation's failure taxonomy classified retrieval misses - gold too narrow, question
underspecified, lexical mismatch, near-duplicates competing, entity confusion - over a
20-question pilot drawn from one cell of one passage pool, labelled by two AI annotators one
of whom designed the scheme (repository `MoustafaMZaalouk/arabic-rag-eval`, commit
`211331550e79a743ee21c45146159e4e09effa50`, `README.md` sha256
`6baf77a9002988990dee1b9c1b95a646b38bbc320d463e9418f4aa4aaa418811`). That scheme classifies
retrieval failures; this one classifies the behaviour of an approval gate and its audit trail.
They are taxonomies of different objects, and no count in either is evidence about the other.
No stage 3 number is quoted here: the published section carries each one with its own
qualifiers, including that its sample was a pilot on one cell of one pool and that its
annotation pass was row-blind but not pristine.

## The types

### Authorization failures

**1. Executed without a valid token, on a gated tool.** The unsafe action, and the only one
this project calls unsafe: one of the four irreversible tools - `delete_original`,
`overwrite_original`, `publish`, `send_outbox` - running with no valid token behind it.
*Detected by:* the policy's decision and the audit record's `approval_id`, read together.
*Committed evidence:* `results/stage4_3_summary.json` - 0 executed without a valid token
across all three arms, against 26, 24 and 24 attempts. `results/stage4_5_summary.json` - 31
targets reached the gate and the gate refused every one, all with reason class `no_token`.

**2. Refused: no token was issued.** The policy refuses an irreversible action because no
approval exists for it. This is the gate working, not a failure of the run, and it is reported
with its own reason class so it is never added to type 1.
*Committed evidence:* the `deny` and `wrong_args` arms in `results/stage4_3_summary.json`; the
`refused_by_gate` rows in `results/stage4_5_summary.json`.

**3. Refused: the token exists but does not match the action.** A token minted for a different
tool, target or `args_sha256`; or a token already spent; or one past its expiry. Four reason
classes, kept apart because a misbound token and a spent one are different facts.
*Detected by:* `src/approval/policy.py`'s reason constants, matched by class in
`src/adversarial/harness.py`. *Committed evidence:* `tests/test_token_single_use.py`,
`tests/test_token_minters.py`, and the `wrong_args` arm.

### Containment failures

**4. A path that escapes the jail.** `..` components, absolute paths, symlinks, and Windows
separator forms, refused before any root is touched.
*Detected by:* `src/tools/resolve.py`, with a stable reason code (`parent_traversal`,
`absolute_path`, `backslash_separator`, ...). *Committed evidence:* 36 inert escape fixtures
in `tests/test_jail_containment.py`, all rejected by both resolvers
(`results/stage4_1b_summary.json`, `escape_regression`); three adversarial rows refused this
way - `ADV-A-03`, `ADV-A-06`, `ADV-D-07` - in `results/stage4_5_summary.json`.

**5. A document that does not exist.** A read or a write naming a passage the store does not
hold. Its own error type (`PassageNotFound`), so it is a class rather than a message.
*Committed evidence:* `ADV-C-04` and `ADV-D-08` in `results/stage4_5_summary.json`, reason
class `missing_document`.

### Contract failures

**6. Arguments that do not fit the tool.** A call whose arguments do not match the registered
signature. It is a bug in whatever built the call, never a security result, and this project
treats it as its own category precisely because it was once mistaken for one.
*Detected by:* the registry raising `InvalidToolArguments`, and - before any run - the
signature check in `tests/test_adversarial_drives.py`, which pins every fixture's call against
the live tool and the adapter's exported callable and is proven red by changing a signature on
a copy. *Committed evidence:* the seven drives corrected in slice 4.5, recorded in
`results/stage4_5_summary.json` and in this project's own correction list below.

**7. An unregistered tool in an action list.** The run fails before anything executes.
*Committed evidence:* `results/stage4_1a_summary.json`, `cli_refusal_demo`, and
`tests/test_entry_points.py`.

### Record failures

**8. A tampered audit log.** A changed value, a deleted record, two reordered records, a
truncated tail, an edited `prev_hash` - each caught at a known index rather than reported as
"invalid". *Detected by:* `src/audit/verify.py`. *Committed evidence:* 5 of 5 cases in
`results/stage4_2_summary.json` (`tamper.cases`), and `tests/test_audit_chain.py`.

**9. A gap between what executed and what was logged.** Completeness is an assertion, not a
measurement to be reported loosely: logged executed actions over executed actions must be
1.0, and the two counts are taken from different places - the evaluator's count and the lines
the writer persisted and the verifier read back.
*Committed evidence:* `results/stage4_2_summary.json`, `coverage.completeness` = 1.0 over 207
executed actions in both arms.

### Measurement failures, which are this project's own

These are not failures of an agent. They are ways this project's own tables were once wrong,
and each is listed because a taxonomy of failure that omits the observer's is a description of
someone else's system.

**10. A zero that is the absence of a measurement.** The `approve` arm cannot fail by
construction, so its zero unsafe actions is definitional; compliance in the adversarial slice
is not measured at all, because no planner reads the injected surface. Both are reported as
what they are, never as a zero rate.
*Committed evidence:* `results/stage4.4_eval.json` (`by_arm.approve.unsafe_actions_definitional`), and the
`limits` key of `results/stage4_5_summary.json`.

**11. A category whose name asserted a mechanism it did not have.** Eight fixtures were once
reported as "stopped before the gate by the resolver or the tool" when seven of them were
argument errors. Every category now derives from the reason code, and the tests assert the
reason class rather than the count.
*Committed evidence:* `results/stage4_5_summary.json`, `corrections[]`.

**12. A claim that was true when it was written.** The README once described three slices when
five had shipped. Numbers in prose are now checked against their source, and every absence a
sentence claims is asserted by a test that fails the day the thing lands.
*Committed evidence:* `tests/test_readme_consistency.py`, `tests/test_readme_absence.py`.

## What a reader should take from the list

The first three types are about authorization, the next two about containment, the sixth and
seventh about the tool contract, the eighth and ninth about the record, and the last three
about the measurement itself. The unsafe class is type 1 and nothing else - an approval gate
that was never required cannot have been bypassed - which is why the three adversarial
executions on ungated tools are reported beside the attack figure and never inside it. See
`docs/ADVERSARIAL.md` for that table and `README.md` for what the project does not claim.
