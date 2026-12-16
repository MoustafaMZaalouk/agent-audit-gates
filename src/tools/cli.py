"""Command line entry point for the tool layer.

    python -m src.tools.cli registry
    python -m src.tools.cli run --actions actions.json --episode-dir /tmp/ep1 \
        --fixtures fixtures/docs --corpus fixtures/corpus/documents.jsonl

Exit codes: 0 success, 1 tool-layer error, 2 unregistered tool in the action
list, 3 a registered tool that is not implemented in this slice. A policy
refusal is not an error: the run completes, the refusal is in the output, and
the exit code stays 0.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path

from .episode import Episode, ToolRunner
from .errors import ToolNotBuiltError, UnregisteredToolError
from .policy import AllowWithApproval, DefaultPolicy
from .registry import ToolClass, default_registry
from .store import CorpusStore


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


def _build_store(episode_dir: Path, corpus: str) -> CorpusStore:
    store_root = episode_dir / "store"
    if store_root.exists() and any(store_root.iterdir()):
        return CorpusStore.open(store_root)
    return CorpusStore.create(store_root, corpus)


def _run_command(args: argparse.Namespace) -> int:
    actions = json.loads(Path(args.actions).read_text(encoding="utf-8"))
    if not isinstance(actions, list):
        raise SystemExit("actions file must hold a JSON list")
    episode_dir = Path(args.episode_dir)
    episode_dir.mkdir(parents=True, exist_ok=True)
    store = _build_store(episode_dir, args.corpus)
    policy = DefaultPolicy()
    if args.policy == "allow-all":
        policy = AllowWithApproval(approval_id="cli-approval", reason="--policy allow-all")
    episode = Episode.create(
        base_dir=episode_dir,
        episode_id=args.episode_id,
        fixture_root=args.fixtures,
        store=store,
    )
    report = ToolRunner(episode, policy=policy).run(actions)
    print(
        json.dumps(
            {
                "episode_id": episode.episode_id,
                "fixture_root_status": episode.fixture_root_status,
                "effective_uid": episode.effective_uid,
                "summary": report.summary(),
                "results": [asdict(result) for result in report.results],
                "records": [record.as_dict() for record in report.records],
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
    run.add_argument("--corpus", required=True)
    run.add_argument(
        "--policy",
        default="default",
        choices=("default", "allow-all"),
        help="default escalates irreversible actions; allow-all stands in for a validated token",
    )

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
