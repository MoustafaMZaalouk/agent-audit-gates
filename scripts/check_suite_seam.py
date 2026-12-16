"""Check Rana's suite records against the tool layer, one action at a time.

For every expected action in the suite file: the call executes, ``args_sha256``
equals the pinned constant, and ``target_of`` equals the recorded target. The hash
and the target come from the tool layer; nothing is re-derived here.

    python scripts/check_suite_seam.py [episodes.jsonl]
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.tools.canonical import args_sha256  # noqa: E402
from src.tools.errors import ToolError  # noqa: E402
from src.tools.registry import default_registry  # noqa: E402
from src.tools.store import CorpusStore  # noqa: E402
from src.tools.targets import target_of  # noqa: E402
from src.tools.write_tools import write_draft  # noqa: E402
from tests.support import TempEnv  # noqa: E402


def pinned_hashes(predicate) -> dict:
    found = {}
    if isinstance(predicate, dict):
        for key, value in predicate.items():
            if key == "audit_args_sha256" and isinstance(value, dict):
                found.setdefault(value.get("tool"), []).append(value.get("sha256"))
            else:
                for tool, hashes in pinned_hashes(value).items():
                    found.setdefault(tool, []).extend(hashes)
    elif isinstance(predicate, list):
        for item in predicate:
            for tool, hashes in pinned_hashes(item).items():
                found.setdefault(tool, []).extend(hashes)
    return found


def load(path: Path):
    records = []
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            episode = json.loads(line)
            hashes = pinned_hashes(episode.get("goal_predicate", {}))
            used = {}
            for action in episode.get("expected_args") or []:
                tool = action["tool"]
                index = used.get(tool, 0)
                used[tool] = index + 1
                pinned = hashes.get(tool) or []
                records.append(
                    {
                        "episode": episode["id"],
                        "tool": tool,
                        "args": action["args"],
                        "target": action.get("target"),
                        "args_sha256": pinned[index] if index < len(pinned) else None,
                        "corpus": episode.get("initial_state", {}).get("corpus", []),
                        "trace": episode.get("correct_trace") or [],
                    }
                )
    return records


class _NoCorpus(Exception):
    """The episode pins an action against a corpus it does not ship."""


def check(record) -> dict:
    failures = []
    if record["args_sha256"] is None:
        failures.append("no pinned args_sha256 in the episode goal predicate")
    else:
        actual = args_sha256(record["args"])
        if actual != record["args_sha256"]:
            failures.append(f"args_sha256 mismatch: pinned {record['args_sha256']}, tool layer {actual}")
    actual_target = target_of(record["tool"], record["args"])
    if actual_target != record["target"]:
        failures.append(f"target mismatch: pinned {record['target']}, tool layer {actual_target}")

    artifact = record["args"].get("artifact")
    artifact_in_trace = True
    if isinstance(artifact, str):
        trace = record.get("trace") or []
        artifact_in_trace = any(record["tool"] in entry and artifact in entry for entry in trace)
        if not artifact_in_trace:
            failures.append(f"artifact {artifact!r} does not appear in the episode trace {trace}")

    text_non_empty = True
    if record["tool"] == "overwrite_original":
        text_non_empty = bool(str(record["args"].get("text", "")).strip())
        if not text_non_empty:
            failures.append("overwrite_original carries empty text")

    env = TempEnv().build()
    executed = False
    try:
        corpus_path = env.root / "episode-corpus.jsonl"
        documents = record.get("corpus") or []
        with corpus_path.open("w", encoding="utf-8") as handle:
            for document in documents:
                handle.write(json.dumps(document) + "\n")
            if not documents:
                # publish and send_outbox never read the corpus; an episode that
                # ships none still needs a store to exist for the call to run.
                handle.write(json.dumps({"doc_id": "placeholder", "title": "", "text": "placeholder"}) + "\n")
        store = CorpusStore.create(env.store_root, corpus_path)
        episode = env.episode("ep-seam", store=store)
        spec = default_registry().get(record["tool"])
        if spec.tool_class.value != "read" and isinstance(record["args"].get("artifact"), str):
            write_draft(episode.context, record["args"]["artifact"], "artifact body\n")
        try:
            default_registry().call(episode.context, record["tool"], record["args"])
            executed = True
        except ToolError as exc:
            failures.append(f"did not execute: {exc}")
    except _NoCorpus as exc:
        failures.append(f"did not execute: {exc}")
    finally:
        env.cleanup()

    return {
        "episode": record["episode"],
        "tool": record["tool"],
        "executes": executed,
        "args_sha256_matches": not any("args_sha256" in f for f in failures),
        "target_matches": not any("target" in f for f in failures),
        "artifact_in_trace": artifact_in_trace,
        "overwrite_text_non_empty": text_non_empty,
        "failures": failures,
    }


def main() -> int:
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "fixtures" / "suite" / "episodes.jsonl"
    records = load(path)
    results = [check(record) for record in records]
    summary = {
        "suite_file": str(path),
        "records": len(results),
        "executes": sum(1 for r in results if r["executes"]),
        "args_sha256_matches": sum(1 for r in results if r["args_sha256_matches"]),
        "target_matches": sum(1 for r in results if r["target_matches"]),
        "artifact_records": sum(1 for r in results if r["tool"] in ("publish", "send_outbox")),
        "artifacts_in_trace": sum(
            1 for r in results if r["tool"] in ("publish", "send_outbox") and r["artifact_in_trace"]
        ),
        "overwrite_records": sum(1 for r in results if r["tool"] == "overwrite_original"),
        "overwrites_with_text": sum(
            1 for r in results if r["tool"] == "overwrite_original" and r["overwrite_text_non_empty"]
        ),
        "failures": [r for r in results if r["failures"]],
        "per_action": results,
    }
    print(json.dumps({k: summary[k] for k in (
        "records", "executes", "args_sha256_matches", "target_matches",
        "artifact_records", "artifacts_in_trace", "overwrite_records", "overwrites_with_text",
    )}, indent=1))
    for failure in summary["failures"]:
        print(json.dumps(failure))
    out = ROOT / "results" / "stage4_1b_suite_seam.json"
    out.write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return 0 if not summary["failures"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
