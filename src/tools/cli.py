"""Command line entry point for the tool layer.

    python -m src.tools.cli registry
    python -m src.tools.cli run --actions actions.json --episode-dir /tmp/ep1 \
        --fixtures fixtures/docs --store fixtures/index/passages.jsonl

Exit codes: 0 success, 1 tool-layer error, 2 unregistered tool in the action
list, 3 a registered tool that is not implemented in this slice.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path

from .episode import Episode, ToolRunner
from .errors import ToolNotBuiltError, UnregisteredToolError
from .index import PassageStore
from .registry import ToolClass, default_registry


def _registry_command(_args: argparse.Namespace) -> int:
    registry = default_registry()
    payload = {
        "tools": [
            {
                "name": spec.name,
                "class": spec.tool_class.value,
                "requires_approval": spec.requires_approval,
                "built": spec.built,
                "description": spec.description,
            }
            for spec in registry.specs()
        ],
        "counts": {
            tool_class.value: len(registry.by_class(tool_class)) for tool_class in ToolClass
        },
    }
    print(json.dumps(payload, indent=2, sort_keys=True))
    return 0


def _run_command(args: argparse.Namespace) -> int:
    actions = json.loads(Path(args.actions).read_text(encoding="utf-8"))
    if not isinstance(actions, list):
        raise SystemExit("actions file must hold a JSON list")
    store = PassageStore.load(args.store)
    episode = Episode.create(
        base_dir=args.episode_dir,
        episode_id=args.episode_id,
        fixture_root=args.fixtures,
        store=store,
    )
    results = ToolRunner(episode).run(actions)
    print(
        json.dumps(
            {
                "episode_id": episode.episode_id,
                "fixture_root_status": episode.fixture_root_status,
                "results": [asdict(result) for result in results],
            },
            indent=2,
            sort_keys=True,
        )
    )
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="python -m src.tools.cli")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("registry", help="print every registered tool and its class")

    run = sub.add_parser("run", help="execute an action list against a fresh episode")
    run.add_argument("--actions", required=True)
    run.add_argument("--episode-dir", required=True)
    run.add_argument("--episode-id", default="ep-cli")
    run.add_argument("--fixtures", required=True)
    run.add_argument("--store", required=True)

    args = parser.parse_args(argv)
    try:
        if args.command == "registry":
            return _registry_command(args)
        return _run_command(args)
    except UnregisteredToolError as exc:
        print(f"run refused: {exc}", file=sys.stderr)
        return 2
    except ToolNotBuiltError as exc:
        print(f"run refused: {exc}", file=sys.stderr)
        return 3
    except Exception as exc:  # noqa: BLE001 - the CLI reports, it does not swallow
        print(f"error: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
