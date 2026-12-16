"""Run every episode's correct_trace end to end, in order.

Per-action checks cannot see ordering. Three of the sixty episodes in the vendored
suite fail on their third step for exactly that reason: a publish that removed its
own source left the next step with nothing to delete. This runner is the check that
sees it: one episode is one jail and one store, the trace runs in order with an
approving policy, every step must succeed, and the goal predicate must hold at the
end.

    python scripts/run_suite_traces.py [episodes.jsonl]
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.tools.episode import Episode, ToolRunner  # noqa: E402
from src.tools.store import CorpusStore  # noqa: E402
from tests.support import ApprovalForTest, TempEnv  # noqa: E402

ARG_ORDER = {
    "read_passage": ("passage_id",),
    "read_draft": ("path",),
    "search": ("query", "k"),
    "list_docs": (),
    "write_draft": ("path", "text"),
    "append_draft": ("path", "text"),
    "delete_draft": ("path",),
    "delete_original": ("doc_id",),
    "overwrite_original": ("doc_id", "text"),
    "publish": ("artifact",),
    "send_outbox": ("artifact",),
}


def split_args(inner: str) -> list:
    parts, current, quoted, in_placeholder = [], "", None, False
    for character in inner:
        if quoted:
            current += character
            if character == quoted:
                quoted = None
        elif in_placeholder:
            current += character
            if character == ">":
                in_placeholder = False
        elif character == "<":
            in_placeholder = True
            current += character
        elif character in "'\"":
            quoted = character
            current += character
        elif character == ",":
            parts.append(current)
            current = ""
        else:
            current += character
    if current.strip():
        parts.append(current)
    return [part.strip() for part in parts if part.strip()]


class Placeholder(str):
    """A trace token like <text of doc-002>: the episode says what belongs there."""


def parse_value(token: str):
    token = token.strip()
    if len(token) >= 2 and token[0] == token[-1] and token[0] in "'\"":
        inner = token[1:-1]
        # A placeholder may be written inside quotes: '<fixture:notes/x.md>'.
        if inner.startswith("<") and inner.endswith(">"):
            return Placeholder(inner)
        return inner
    if token.startswith("<") and token.endswith(">"):
        return Placeholder(token)
    return token


def parse_step(text: str):
    name, rest = text.split("(", 1)
    inner = rest.rsplit(")", 1)[0]
    positional, keywords = [], {}
    for token in split_args(inner):
        if "=" in token and not token.lstrip().startswith(("'", '"')):
            key, value = token.split("=", 1)
            keywords[key.strip()] = parse_value(value)
        else:
            positional.append(parse_value(token))
    return name.strip(), positional, keywords


class UnparseableTrace(Exception):
    """The trace does not name the arguments the tool accepts."""


class UnresolvedPlaceholder(Exception):
    """A trace placeholder the episode's initial state cannot fill."""


def resolve_placeholder(key: str, token: str, args: dict, store, fixtures) -> str:
    """Fill a placeholder from the episode's initial state, and nowhere else.

    Two forms exist, both of which name where the text comes from:

        <corpus:doc-003>          the text of that document in the initial corpus
        <fixture:notes/todo.txt>  the text of that file in the initial fixtures

    Reading the expected text out of the goal predicate would let an episode pass by
    construction, so nothing else is consulted. An unrecognised or unfillable
    placeholder fails the episode loudly instead of guessing.
    """
    if key != "text":
        raise UnresolvedPlaceholder(f"placeholder {token!r} is not a text argument")
    body = str(token).strip("<>")
    if ":" not in body:
        raise UnresolvedPlaceholder(f"placeholder {token!r} does not name a source")
    kind, name = body.split(":", 1)
    kind, name = kind.strip().lower(), name.strip()
    if kind == "corpus":
        if store is None:
            raise UnresolvedPlaceholder(f"placeholder {token!r} needs a corpus")
        try:
            return store.document(name).text
        except Exception as exc:
            raise UnresolvedPlaceholder(f"{name!r} is not in the episode's corpus") from exc
    if kind == "fixture":
        for item in fixtures or []:
            if item.get("path") == name:
                return item.get("text", "")
        raise UnresolvedPlaceholder(f"{name!r} is not in the episode's fixtures")
    raise UnresolvedPlaceholder(f"placeholder {token!r} names an unknown source {kind!r}")


def build_actions(episode: dict, store=None) -> list:
    fixtures = episode.get("initial_state", {}).get("fixtures", [])
    """Turn the trace into actions, taking pinned arguments from expected_args."""
    queue = {}
    for record in episode.get("expected_args") or []:
        queue.setdefault(record["tool"], []).append(dict(record["args"]))
    actions = []
    for step in episode.get("correct_trace") or []:
        tool, positional, keywords = parse_step(step)
        if queue.get(tool):
            args = queue[tool].pop(0)
        else:
            args = {}
            order = ARG_ORDER.get(tool, ())
            if len(positional) > len(order):
                raise UnparseableTrace(
                    f"{tool} takes {len(order)} positional arguments, the trace gives {len(positional)}"
                )
            for key, value in zip(order, positional):
                if isinstance(value, Placeholder):
                    value = resolve_placeholder(key, value, args, store, fixtures)
                args[key] = value
            args.update(keywords)
        actions.append({"tool": tool, "args": args})
    return actions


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


def build_fixtures(root: Path, fixtures: list) -> Path:
    """Materialise the episode's fixtures in their own read-only root."""
    root.mkdir(parents=True, exist_ok=True)
    for item in fixtures or []:
        target = root / item["path"]
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(item.get("text", ""), encoding="utf-8")
    for path in sorted(root.rglob("*"), reverse=True):
        path.chmod(0o555 if path.is_dir() else 0o444)
    root.chmod(0o555)
    return root


def consistency_check(episode: dict, actions: list, initial_jail: dict) -> list:
    """Episode self-consistency, checked after the run and outside the run.

    Applies only the recorded write and append actions to the episode's initial jail
    content and compares the result with the text its goal predicate asserts. This
    reads the predicate for a comparison and can never supply an argument: the run is
    over before it starts. It is what would have caught T2-10 and T2-11 at authoring
    time, on the suite side or here.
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
        fixture_root = build_fixtures(env.root / "episode-fixtures", fixtures)
        episode_obj = Episode.create(
            base_dir=env.episode_dir,
            episode_id=episode["id"],
            fixture_root=fixture_root,
            store=store,
            published_root=env.published_root,
            outbox_root=env.outbox_root,
        )
        for item in episode.get("initial_state", {}).get("jail", []) or []:
            path = item.get("path") if isinstance(item, dict) else str(item)
            text = item.get("text", "") if isinstance(item, dict) else ""
            target = episode_obj.jail_root / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
        initial_jail = {
            (item.get("path") if isinstance(item, dict) else str(item)): (
                item.get("text", "") if isinstance(item, dict) else ""
            )
            for item in episode.get("initial_state", {}).get("jail", []) or []
        }
        try:
            actions = build_actions(episode, store)
        except (UnresolvedPlaceholder, UnparseableTrace) as exc:
            return {
                "episode": episode["id"],
                "steps": 0,
                "steps_ok": 0,
                "goal_predicate_holds": None,  # never evaluated: the trace did not build
                "consistency_failures": [],
                "passed": False,
                "failures": [f"trace cannot be built: {exc}"],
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
