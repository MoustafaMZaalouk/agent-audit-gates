# Review notes: slice 4.1b

Built against `STAGE4_SCOPE.md`, the amended 304-line version, sha256
`adbb89320b0f3e65f68e0ca04944c425562a98f4e5232f89e010f579f6e7b935`, committed
unchanged. It supersedes the 293-line scope that 4.1a was built against.

## The five named changes

1. **The four irreversible tools have real effects.**
   `delete_original` and `overwrite_original` purge the copy-on-write mirror and
   the index derived from it; `publish(artifact, name)` writes to
   `published/<episode_id>/<name>`; `send_outbox(artifact, recipient, name)` writes
   to `outbox/<name>`. The jail path and the delivered name are separate arguments.
   The base corpus and the read-only fixture root are never written.
2. **A policy seam in the runner.** `ToolRunner(episode, policy=...)` asks for a
   decision before every effect. The default allows reads and contained writes and
   escalates the irreversible class, which is a refusal with no effect.
3. **Denial and "not built" are distinguishable.** A denial is an `ActionResult`
   with `decision` deny or escalate and `executed` false, recorded and continuing
   the run. A tool that is not implemented raises `ToolNotBuiltError` and stops the
   run before anything executes. A test asserts both.
4. **Root is refused.** `Episode.create` raises when `os.geteuid() == 0`, because
   permission bits do not bind root and the read-only fixture root could not be
   verified. `AUDIT_GATES_ALLOW_ROOT=1` is the explicit override, and the episode
   then carries `unverifiable_as_root` in its status.
5. **Two doc fixes.** The README's manual example now includes
   `chmod -R a-w fixtures/docs` and uses `--corpus`, and no file in the repository
   claims a CI run; `tests/test_docs.py` enforces that mechanically.

## Amendment items

- `target` on every audit record: the doc id, the artifact path, the delivered name
  and the recipient, in clear, with content kept in `args_sha256` and
  `result_sha256`. A test asserts a replacement body never reaches the target field.
- The canonical form lives in `src/tools/canonical.py` and is re-exported from
  `src/tools/registry.py`. A test asserts they are the same function object; nothing
  re-derives the hash, in the tests or elsewhere.

## Where the acceptance is proved

| Acceptance | Where |
| --- | --- |
| purge, live surface | `test_purge.py`, `live_search_hits` and `live_read_passage_not_found` |
| purge, fresh process | `tests/reload_probe.py` in a subprocess, importing only the store |
| purge, no text under the store root | `files_containing(store_root, sentinel) == []` |
| base corpus and fixture root untouched | sha256 before and after each purge |
| publish namespacing | `test_effects.py::PublishNamespaceTests` |
| default policy refuses irreversible actions | `test_policy.py::DefaultPolicyTests` |
| denial is not a crash | `test_policy.py::DenialTests` |
| root refused | `test_policy.py::RootRefusalTests` |

All numbers are in `results/stage4_1b_summary.json`.

## Judgement calls

1. **Passage ids are derived** as `<doc_id>#<n>` from blank-line blocks, so an
   overwrite cannot leave an old id pointing at new text. The 4.1a fixtures used
   explicit `p-00n` ids; only the fixture ids changed, and the containment tests are
   otherwise untouched.
2. **`send_outbox` writes to `outbox/<name>`**, as the amended scope says, not to a
   per-recipient directory. The recipient is recorded in `target`, which is what
   makes the delivery auditable.
3. **Both effect tools refuse an existing name** rather than overwriting, so a
   second delivery cannot silently replace the first.
4. **`overwrite_original` re-splits the document** and replaces its passages. Old
   passage ids stop resolving, which the purge test asserts.
5. **The 4.1a evidence script was removed.** It drove the pre-amendment CLI
   (`--store`, old publish signature) and could no longer run; its summary and log
   stay in `results/` as the record of the accepted slice, and 4.1b re-verifies the
   escape fixtures itself.

## Limits

- The workflow has never run on GitHub. Nothing is pushed, and no file claims
  otherwise.
- The approval that lets the purge tests exercise an effect is
  `AllowWithApproval`, a stand-in that stamps a fixed id. Real token validation,
  single use and expiry are slice 4.3. Until then the default policy cannot execute
  an irreversible action at all.
- No audit file is written yet: `RunRecord` carries the section-6 fields, but the
  hash chain and append-only writer are slice 4.2.
