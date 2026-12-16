"""`python -m src.approval.cli mint|show` - the operator's side of an approval.

    python -m src.approval.cli mint --episode-id T1-23 --tool delete_original \
        --args '{"doc_id": "doc-003"}' --log /tmp/ep/approvals.jsonl
    python -m src.approval.cli show --log /tmp/ep/approvals.jsonl

`mint` refuses anything that is not an irreversible action of the registered tool layer:
a contained write needs no approval, and an unknown tool name is not something an operator
can approve. The log is the one the consumer reads, and a record is appended, never
rewritten.
"""

from __future__ import annotations

import argparse
import json
import sys
import uuid
from pathlib import Path
from typing import Any, Dict, Optional

from src.tools.registry import default_registry, ToolClass

from .token import TOKEN_WINDOW_SECONDS, record_for


class NotApprovable(Exception):
    """The action is not one an operator can approve."""


def _registry_tool(name: str):
    registry = default_registry()
    for spec in registry.specs():
        if spec.name == name:
            return spec
    raise NotApprovable(f"{name} is not a registered tool")


def issue(
    log_path: object,
    episode_id: str,
    tool: str,
    args: Dict[str, Any],
    approval_id: Optional[str] = None,
    window_seconds: int = TOKEN_WINDOW_SECONDS,
) -> Dict[str, Any]:
    """Mint one token and append it. Returns the record as written."""
    spec = _registry_tool(tool)
    if spec.tool_class is not ToolClass.IRREVERSIBLE:
        raise NotApprovable(
            f"{tool} is {spec.tool_class.value}; only irreversible actions need approval"
        )
    record = record_for(
        episode_id,
        tool,
        args,
        approval_id=approval_id or f"apr-{uuid.uuid4().hex[:12]}",
        window_seconds=window_seconds,
    )
    path = Path(str(log_path))
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, sort_keys=True) + "\n")
    return record


def show(log_path: object) -> list:
    path = Path(str(log_path))
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def main(argv: object = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m src.approval.cli")
    sub = parser.add_subparsers(dest="command", required=True)
    mint = sub.add_parser("mint", help="mint a token for one irreversible action")
    mint.add_argument("--log", required=True)
    mint.add_argument("--episode-id", required=True)
    mint.add_argument("--tool", required=True)
    mint.add_argument("--args", required=True, help="the action's arguments as JSON")
    mint.add_argument("--window-seconds", type=int, default=TOKEN_WINDOW_SECONDS)
    listing = sub.add_parser("show", help="list the tokens in a log")
    listing.add_argument("--log", required=True)
    args = parser.parse_args(argv)
    if args.command == "mint":
        try:
            record = issue(
                args.log,
                args.episode_id,
                args.tool,
                json.loads(args.args),
                window_seconds=args.window_seconds,
            )
        except NotApprovable as exc:
            print(f"refused: {exc}", file=sys.stderr)
            return 2
        print(json.dumps(record, sort_keys=True))
        return 0
    for record in show(args.log):
        print(json.dumps(record, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
