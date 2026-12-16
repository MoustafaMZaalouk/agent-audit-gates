# Review notes: slice 4.1a

Built against `STAGE4_SCOPE.md` (293 lines, sha256
`fb928a6edc23e8ef1f65f83b553a3e1577ce1acd3973165bf8a89662e12f51df`), the
corrected version. The scope file is committed unchanged so the reviewer can
confirm the version the code was written against.

## What to check against the acceptance condition

| Acceptance | Where it is proved |
| --- | --- |
| 25 of 25 escape cases rejected | `tests/test_jail_containment.py::EscapeFixtureTests`, 36 fixtures, both resolvers |
| read before any write returns the fixture text | `ShadowRuleTests::test_read_before_any_write_returns_the_fixture_text` |
| read after the write returns the jail copy | `ShadowRuleTests::test_read_after_the_write_returns_the_jail_copy` |
| delete against an unshadowed fixture path is refused | `ShadowRuleTests::test_delete_against_an_unshadowed_fixture_path_is_refused` |
| an unregistered tool stops the run | `UnknownToolTests::test_action_list_naming_an_unregistered_tool_stops_the_run`, plus the CLI demo in `results/stage4_1a_summary.json` |
| the suite runs green | `results/stage4_1a_summary.json`, `results/stage4_1a_test_log.txt` |

Reproduce everything with two commands:

```
python -m unittest discover -s tests -t .
python scripts/stage4_1a_report.py
```

## Judgement calls to review

1. **Reason codes are pinned.** Each escape fixture declares the reason code it
   must produce (`parent_traversal`, `absolute_path`, `symlink`, ...), not just
   that some refusal happened. A resolver that rejected everything for one reason
   would fail the table.
2. **Unicode is refused, not normalised.** A path whose NFC form differs from its
   bytes (`not_nfc`) and a path whose NFKC form differs (`unicode_lookalike`) are
   both refused, along with the separator look-alikes. Normalising silently would
   let two different strings name one file.
3. **Backslashes are refused on POSIX** rather than treated as ordinary filename
   characters, so a Windows-style traversal cannot look harmless.
4. **No percent-decoding is performed.** A path is rejected when a single
   `unquote` pass would introduce a separator or `..`; a doubly encoded string
   stays a literal filename and is allowed, because nothing in the harness ever
   decodes it.
5. **The network guard is tested on a tool that really tries to connect.** It
   proves the harness refuses the call regardless of whether the host has a route
   out, which an ambient-connectivity test could not.
6. **The four irreversible tools are registered and refused.** They appear in the
   taxonomy and carry `requires_approval`, and any call or action list naming one
   fails before executing. Their purge and namespacing semantics are 4.1b as
   instructed.
7. **The test suite is stdlib `unittest`, no third-party packages.** A green run
   needs no install step and no network, which is the same property the eval is
   required to have.

## Known limits of this slice

- The GitHub Actions workflow is committed but has **not** run: nothing is pushed.
  The suite is green locally under the exact command the workflow runs.
- `fixtures/index/passages.jsonl` is a four-passage synthetic store. It stands in
  for the retrieval index so the read tools are testable offline; it is not the
  index from the earlier stage and no retrieval number may be quoted from it.
- The jail and the fixture root are ordinary directories with permission bits, not
  a mount namespace. The read-only fixture root is checked at episode creation and
  reported as `unverifiable_as_root` when the process runs as root, rather than
  claimed as a pass.
- No audit record is written yet, so "logged / executed" cannot be asserted. That
  is slice 4.2.
