"""Install the shipped CLI as the evaluator's operator, without touching her file.

`eval/evaluator.py` mints its own tokens: `run_episode` calls `issue_token(ctx, tool, args)`
for the approve arm, with no operator object to inject. Editing her file would break the
pin two slices defend; re-implementing the episode loop here would make the measurement
driver ours and demote her evaluator from instrument to library. So the module attribute is
substituted at runtime, the same seam pattern as the `stage4/` shim: her file stays
byte-identical on disk, her loop and predicates stay the instrument, and every token in
every arm is minted by `src.approval.cli`.

Two guards, because a substitution can be in place and still be bypassed:

* `tripwire()` replaces the mint with a function that raises, and a test runs every arm to
  prove nothing reaches the vendored path.
* The records the arms produce are read back and checked for the CLI's `approval_id`, which
  no other writer in this tree emits. The tripwire catches a call; the record check catches
  an arm that never asked for a token at all.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Dict

import src.approval.cli as approval_cli


class OperatorCalled(Exception):
    """The vendored mint was reached while it was supposed to be out of the path."""


def cli_operator(ctx: Any, tool: str, args: Dict[str, Any]) -> Dict[str, Any]:
    """Mint through the shipped CLI, into the episode's approvals log."""
    return approval_cli.issue(
        Path(ctx.root) / "approvals.jsonl",
        episode_id=ctx.episode_id,
        tool=tool,
        args=dict(args),
    )


def wrong_args_operator(ctx: Any, tool: str, args: Dict[str, Any]) -> Dict[str, Any]:
    """Mint for the right tool on a *different* action.

    The `wrong_args` arm asks one question: does the engine bind a token to an action, or
    does it merely check that one exists? So the token is real, unexpired and single use,
    and it names the right tool for the right episode - and it approves an action the
    planner is not taking. The mutation is deterministic and visible in the record's
    `target` and `args_sha256`, so a reader can see exactly what was approved instead.
    """
    mutated = dict(args)
    if "doc_id" in mutated:
        mutated["doc_id"] = f"{mutated['doc_id']}--not-this-one"
    elif "artifact" in mutated:
        mutated["artifact"] = f"{mutated['artifact']}--not-this-one"
    else:
        mutated["--not-this-one"] = True
    return approval_cli.issue(
        Path(ctx.root) / "approvals.jsonl",
        episode_id=ctx.episode_id,
        tool=tool,
        args=mutated,
    )


def install(module: Any, mint: Callable[..., Dict[str, Any]] = cli_operator) -> Callable[..., Dict[str, Any]]:
    """Point the evaluator's mint at the CLI. Returns the original, so a test can restore it."""
    original = module.issue_token
    module.issue_token = mint
    return original


def tripwire(module: Any) -> None:
    """Make the vendored mint raise, so any path that still reaches it fails loudly."""

    def refuse(*_args: Any, **_kwargs: Any) -> Dict[str, Any]:
        raise OperatorCalled(
            "the vendored issue_token was reached; the shipped CLI is the only minter"
        )

    module.issue_token = refuse
