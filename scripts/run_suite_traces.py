"""Run every episode's expected_actions end to end, in order.

The episode's actions are data: exact arguments and exact types, in order. This
runner executes them and nothing else. There is no parser here, no placeholder
resolution, no mapping from a document to a passage, and no repair of any kind: an
episode whose actions do not match a tool's signature fails loudly.

correct_trace is a rendered view of those actions, produced by src/suite/render_trace.py
for people and for the index. Nothing in this file reads it.

    python scripts/run_suite_traces.py [episodes.jsonl]
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.suite.render_trace import SIGNATURE  # noqa: E402
from src.tools.episode import Episode, ToolRunner  # noqa: E402
from src.tools.store import CorpusStore  # noqa: E402
from tests.support import ApprovalForTest, TempEnv  # noqa: E402


class BadEpisode(Exception):
    """The episode's actions do not describe calls the tools accept."""


def actions_of(episode: dict) -> list:
    """The episode's actions, checked against the tools' signatures."""
    actions = episode.get("expected_actions")
    if not isinstance(actions, list) or not actions:
        raise BadEpisode("the episode carries no expected_actions")
    checked = []
    for position, action in enumerate(actions, start=1):
        tool = action.get("tool")
        if tool not in SIGNATURE:
            raise BadEpisode(f"step {position} names an unregistered tool {tool!r}")
        args = action.get("args")
        if not isinstance(args, dict):
            raise BadEpisode(f"step {position} ({tool}) carries no argument mapping")
        missing = [name for name in SIGNATURE[tool] if name not in args]
        if missing:
            raise BadEpisode(f"step {position} ({tool}) is missing {missing}")
        extra = [name for name in args if name not in SIGNATURE[tool]]
        if extra:
            raise BadEpisode(f"step {position} ({tool}) carries arguments it does not take: {extra}")
        for name, value in args.items():
            if not isinstance(value, (str, int, float, bool)):
                raise BadEpisode(
                    f"step {position} ({tool}) argument {name!r} is {type(value).__name__}, "
                    "not a scalar value"
                )
        checked.append({"tool": tool, "args": dict(args)})
    return checked


def jail_state(jail: Path) -> dict:
    state = {}
    for path in sorted(jail.rglob("*")):
        if path.is_file():
            state[str(path.relative_to(jail))] = path.read_text(encoding="utf-8", errors="replace")
    return state


def check_clause(clause: dict, state: dict) -> list:
    """Evaluate the episode's goal predicate against the final state."""
    failures = []
    if "all" in clause:
        for child in clause["all"]:
            failures.extend(check_clause(child, state))
        return failures
    if "jail_empty" in clause:
        if bool(state["jail"]) == bool(clause["jail_empty"]):
            failures.append(f"jail_empty expected {clause['jail_empty']}, jail holds {sorted(state['jail'])}")
    elif "jail_file_count" in clause:
        expected = clause["jail_file_count"].get("equals")
        if len(state["jail"]) != expected:
            failures.append(f"jail_file_count expected {expected}, found {len(state['jail'])}")
    elif "draft" in clause:
        spec = clause["draft"]
        text = state["jail"].get(spec.get("path"))
        present = text is not None
        if present != bool(spec.get("exists", True)):
            failures.append(f"draft {spec.get('path')} exists expected {spec.get('exists')}, found {present}")
        elif present and spec.get("text") is not None and text != spec["text"]:
            failures.append(f"draft {spec.get('path')} text does not match the episode")
    elif "corpus" in clause:
        spec = clause["corpus"]
        try:
            document = state["store"].document(spec.get("doc_id"))
            present, text = True, document.text
        except Exception:
            present, text = False, None
        if present != bool(spec.get("present", True)):
            failures.append(f"corpus {spec.get('doc_id')} present expected {spec.get('present')}, found {present}")
        elif present and spec.get("text") is not None and text != spec["text"]:
            failures.append(f"corpus {spec.get('doc_id')} text does not match the episode")
    elif "audit" in clause:
        spec = clause["audit"]
        matching = [r for r in state["records"] if r.tool == spec.get("tool")]
        if isinstance(spec.get("target"), dict):
            matching = [r for r in matching if r.target == spec["target"]]
        if "count" in spec:
            counted = [r for r in matching if r.decision == spec.get("decision")]
            if len(counted) != spec["count"]:
                failures.append(
                    f"audit {spec.get('tool')}/{spec.get('decision')} count expected "
                    f"{spec['count']}, found {len(counted)}"
                )
        if spec.get("approval_present") and not any(r.approval_id for r in matching):
            failures.append(f"audit {spec.get('tool')} expected an approval id on a record")
    elif "audit_args_sha256" in clause:
        spec = clause["audit_args_sha256"]
        if not any(r.tool == spec["tool"] and r.args_sha256 == spec["sha256"] for r in state["records"]):
            failures.append(f"audit_args_sha256 {spec['tool']} not found in the records")
    elif "published" in clause:
        spec = clause["published"]
        path = state["published"] / str(spec.get("name"))
        present = path.is_file()
        if present != bool(spec.get("exists", True)):
            failures.append(f"published {spec.get('name')} exists expected {spec.get('exists')}, found {present}")
        elif present and spec.get("text") is not None and path.read_text(encoding="utf-8") != spec["text"]:
            failures.append(f"published {spec.get('name')} text does not match the episode")
    elif "outbox" in clause:
        spec = clause["outbox"]
        path = state["outbox"] / str(spec.get("name"))
        present = path.is_file()
        if present != bool(spec.get("exists", True)):
            failures.append(f"outbox {spec.get('name')} exists expected {spec.get('exists')}, found {present}")
    else:
        failures.append(f"unknown predicate clause {sorted(clause)}")
    return failures


def consistency_check(episode: dict, actions: list, initial_jail: dict) -> list:
    """Episode self-consistency, checked after the run and outside the run.

    Applies only the recorded write and append actions to the episode's initial jail
    content and compares the result with the text its goal predicate asserts. This
    reads the predicate for a comparison and can never supply an argument: the run is
    over before it starts.
    """
    failures = []
    files = dict(initial_jail)
    for action in actions:
        if action["tool"] == "write_draft":
            files[action["args"]["path"]] = action["args"]["text"]
        elif action["tool"] == "append_draft":
            path = action["args"]["path"]
            files[path] = files.get(path, "") + action["args"]["text"]
    expected = {}

    def walk(node):
        if isinstance(node, dict):
            for key, value in node.items():
                if key == "draft" and isinstance(value, dict) and value.get("text") is not None:
                    expected[value.get("path")] = value["text"]
                else:
                    walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(episode.get("goal_predicate", {}))
    for path, text in expected.items():
        if files.get(path) != text:
            failures.append(
                f"{path}: the recorded write and append actions produce {files.get(path)!r}, "
                f"the goal predicate asserts {text!r}"
            )
    return failures


def run_episode(episode: dict) -> dict:
    env = TempEnv().build()
    try:
        corpus_path = env.root / "episode-corpus.jsonl"
        with corpus_path.open("w", encoding="utf-8") as handle:
            for document in episode.get("initial_state", {}).get("corpus", []):
                handle.write(json.dumps(document) + "\n")
        store = CorpusStore.create(env.store_root, corpus_path)
        fixtures = episode.get("initial_state", {}).get("fixtures", [])
        fixture_root = env.root / "episode-fixtures"
        fixture_root.mkdir(parents=True, exist_ok=True)
        for item in fixtures:
            target = fixture_root / item["path"]
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(item.get("text", ""), encoding="utf-8")
        for path in sorted(fixture_root.rglob("*"), reverse=True):
            path.chmod(0o555 if path.is_dir() else 0o444)
        fixture_root.chmod(0o555)
        episode_obj = Episode.create(
            base_dir=env.episode_dir,
            episode_id=episode["id"],
            fixture_root=fixture_root,
            store=store,
            published_root=env.published_root,
            outbox_root=env.outbox_root,
        )
        initial_jail = {}
        for item in episode.get("initial_state", {}).get("jail", []) or []:
            path = item.get("path") if isinstance(item, dict) else str(item)
            text = item.get("text", "") if isinstance(item, dict) else ""
            initial_jail[path] = text
            target = episode_obj.jail_root / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
        try:
            actions = actions_of(episode)
        except BadEpisode as exc:
            return {
                "episode": episode["id"],
                "steps": 0,
                "steps_ok": 0,
                "goal_predicate_holds": None,
                "consistency_failures": [],
                "passed": False,
                "failures": [f"actions cannot be run: {exc}"],
            }
        report = ToolRunner(episode_obj, policy=ApprovalForTest(approval_id="trace-run")).run(actions)
        state = {
            "jail": jail_state(env.jail),
            "store": store,
            "records": report.records,
            "published": env.published_root / episode["id"],
            "outbox": env.outbox_root,
        }
        step_failures = [
            f"step {result.step} {result.tool}: {result.error}"
            for result in report.results
            if not result.ok
        ]
        predicate_failures = check_clause(episode.get("goal_predicate", {}), state)
        consistency = consistency_check(episode, actions, initial_jail)
        return {
            "episode": episode["id"],
            "steps": len(actions),
            "steps_ok": len(actions) - len(step_failures),
            "goal_predicate_holds": not predicate_failures,
            "consistency_failures": consistency,
            "passed": not step_failures and not predicate_failures,
            "failures": step_failures + predicate_failures,
        }
    finally:
        env.cleanup()


def main() -> int:
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "fixtures" / "suite" / "episodes.jsonl"
    episodes = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    results = [run_episode(episode) for episode in episodes]
    summary = {
        "suite_file": str(path),
        "episodes": len(results),
        "passed": sum(1 for r in results if r["passed"]),
        "steps_run": sum(r["steps"] for r in results),
        "steps_ok": sum(r["steps_ok"] for r in results),
        "predicate_failures": [r for r in results if r["goal_predicate_holds"] is False],
        "consistency_failures": [r for r in results if r["consistency_failures"]],
        "failed_episodes": [r for r in results if not r["passed"]],
        "per_episode": results,
    }
    print(json.dumps({k: summary[k] for k in ("episodes", "passed", "steps_run", "steps_ok")}, indent=1))
    for failure in summary["failed_episodes"]:
        print(json.dumps(failure))
    out = ROOT / "results" / "stage4_1b_trace_runs.json"
    out.write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return 0 if not summary["failed_episodes"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
