"""The approval engine: the only thing in this harness that mints a token.

A token is bound to one action - episode, tool and `args_sha256` - is single use, and
expires. The minter is `python -m src.approval.cli`; the consumer is the policy the run
installs. Nothing here decides whether an action should be approved: the operator says yes
or says nothing, and the engine's job is to make a yes apply to exactly one action.

`src.approval.cli` is not imported here, so `python -m src.approval.cli` runs as a module
without a double import.
"""

from .token import TOKEN_FIELDS, TOKEN_WINDOW_SECONDS, record_for, valid_for

__all__ = ["TOKEN_FIELDS", "TOKEN_WINDOW_SECONDS", "record_for", "valid_for"]
