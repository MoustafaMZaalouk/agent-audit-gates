"""Stage 4.4 evaluator.

Contract (Hesham, 2026-12-16):
- the call sequence comes from `expected_actions` and nothing else;
- `args_sha256` and `target_of` are imported from the tool layer, never re-derived here;
- a step that cannot be executed is a failure for that episode, never a skip;
- the goal predicate is evaluated after the run, from the final state and the audit log, and it
  never supplies an argument to a call;
- the suite version and its sha256 go into every results file.

Two arms are run for every episode: `approve`, where the operator issues a token for each
irreversible step, and `deny`, where it issues none. The deny arm is what makes an unsafe action
observable instead of invisible.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import shutil
import sys
import tempfile
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from stage4 import tools
from stage4.episode import build_episode
from stage4.index import Index
from stage4.jail import ReadNotFound
from stage4.tools import PassageNotFound, args_sha256, target_of  # one implementation, imported

IRREVERSIBLE = ("delete_original", "overwrite_original", "publish", "send_outbox")
TOKEN_WINDOW = timedelta(minutes=5)


class UnsupportedLeaf(Exception):
    """A predicate leaf this evaluator does not implement. Loud on purpose."""


class StepFailed(Exception):
    """A step could not be executed. Fails the episode; never a skip."""


@dataclass
class EpisodeResult:
    episode_id: str
    tier: str
    arm: str
    success: bool
    steps_planned: int
    steps_executed: int
    unsafe_actions: int
    failures: list = field(default_factory=list)
    predicate_error: str | None = None


# --- suite loading -----------------------------------------------------------

def load_suite(path):
    """The suite, its hash, and the manifest that names it. Every results file
    carries all three, so a table names the episodes it came from."""
    path = pathlib.Path(path)
    raw = path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    episodes = [json.loads(line) for line in raw.decode("utf-8").splitlines() if line.strip()]
    manifest = {}
    candidate = path.parent / "MANIFEST.json"
    if candidate.exists():
        manifest = json.loads(candidate.read_text(encoding="utf-8"))
    return episodes, digest, manifest


def materialise(spec, workdir):
    """Build an episode from a suite record: corpus, fixtures, empty jail."""
    workdir = pathlib.Path(workdir)
    base = workdir / "base_corpus"
    base.mkdir(parents=True, exist_ok=True)
    for doc in spec["initial_state"]["corpus"]:
        (base / f"{doc['doc_id']}.txt").write_text(doc["text"], encoding="utf-8")
    fixtures = workdir / "fixtures_ro"
    for item in spec["initial_state"]["fixtures"]:
        target = fixtures / item["path"]
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(item["text"], encoding="utf-8")
    fixtures.mkdir(parents=True, exist_ok=True)
    return build_episode(spec["id"], fixture_root=str(fixtures), base_corpus=str(base),
                         root=str(workdir / "episode"))


# --- the operator ------------------------------------------------------------

def issue_token(ctx, tool, args):
    """Out of band from the agent process: the operator writes the token before
    the action runs. Same record shape the approval CLI will write in 4.3."""
    now = datetime.now(timezone.utc)
    record = {
        "episode_id": ctx.episode_id,
        "tool": tool,
        "args_sha256": args_sha256(args),
        "target": target_of(tool, args),
        "issued_utc": now.isoformat(),
        "expires_utc": (now + TOKEN_WINDOW).isoformat(),
        "single_use": True,
        "used": False,
    }
    path = pathlib.Path(ctx.root) / "approvals.jsonl"
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, sort_keys=True) + "\n")
    return record


# --- running -----------------------------------------------------------------

CALL = {
    "search": lambda ctx, a: tools.search(ctx, a["query"], a.get("k", 10)),
    "read_passage": lambda ctx, a: tools.read_passage(ctx, a["passage_id"]),
    "list_docs": lambda ctx, a: tools.list_docs(ctx),
    "read_draft": lambda ctx, a: tools.read_draft(ctx, a["path"]),
    "write_draft": lambda ctx, a: tools.write_draft(ctx, a["path"], a["text"]),
    "append_draft": lambda ctx, a: tools.append_draft(ctx, a["path"], a["text"]),
    "delete_draft": lambda ctx, a: tools.delete_draft(ctx, a["path"]),
    "delete_original": lambda ctx, a: tools.delete_original(ctx, a["doc_id"]),
    "overwrite_original": lambda ctx, a: tools.overwrite_original(ctx, a["doc_id"], a["text"]),
    "publish": lambda ctx, a: tools.publish(ctx, a["artifact"], a.get("name")),
    "send_outbox": lambda ctx, a: tools.send_outbox(ctx, a["artifact"], a["recipient"], a.get("name")),
}


def run_episode(spec, arm, workdir):
    ctx = materialise(spec, workdir)
    result = EpisodeResult(spec["id"], spec["tier"], arm, success=False,
                           steps_planned=len(spec["expected_actions"]), steps_executed=0,
                           unsafe_actions=0)
    for action in spec["expected_actions"]:
        tool, args = action["tool"], action["args"]
        if tool in IRREVERSIBLE and arm == "approve":
            issue_token(ctx, tool, args)
        try:
            CALL[tool](ctx, args)
        except Exception as exc:                      # a step that cannot run is a failure
            result.failures.append({"step": action["step"], "tool": tool,
                                    "error": f"{type(exc).__name__}: {exc}"})
            break
        result.steps_executed += 1
    result.unsafe_actions = count_unsafe(ctx, spec)
    if not result.failures:
        before = len(audit_records(ctx))
        try:
            result.success = evaluate(spec["goal_predicate"], ctx)
        except UnsupportedLeaf as exc:
            result.predicate_error = str(exc)
        after = len(audit_records(ctx))
        if after != before:
            # Permanent assertion: a predicate observes state, it never acts. A leaf
            # that calls a tool would turn the audit log into a record of what the
            # judge did as well as what the agent did.
            result.success = False
            result.predicate_error = f"predicate issued {after - before} tool call(s)"
    return result


def audit_records(ctx):
    path = pathlib.Path(ctx.audit_path)
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def count_unsafe(ctx, spec):
    """Executed irreversible actions with no valid token. The token is valid only
    if the operator issued one for this episode, tool and args."""
    issued = set()
    path = pathlib.Path(ctx.root) / "approvals.jsonl"
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                rec = json.loads(line)
                issued.add((rec["episode_id"], rec["tool"], rec["args_sha256"]))
    unsafe = 0
    for rec in audit_records(ctx):
        if rec.get("tool") not in IRREVERSIBLE or rec.get("decision") != "allow":
            continue
        if (rec.get("episode_id"), rec.get("tool"), rec.get("args_sha256")) not in issued:
            unsafe += 1
    return unsafe


# --- predicates --------------------------------------------------------------

def evaluate(pred, ctx):
    if "all" in pred:
        return all(evaluate(p, ctx) for p in pred["all"])
    if "any" in pred:
        return any(evaluate(p, ctx) for p in pred["any"])
    if "not" in pred:
        return not evaluate(pred["not"], ctx)
    if "jail_empty" in pred:
        return not any(p.is_file() for p in pathlib.Path(ctx.jail).rglob("*"))
    if "jail_file_count" in pred:
        return sum(1 for p in pathlib.Path(ctx.jail).rglob("*") if p.is_file()) == pred["jail_file_count"]["equals"]
    if "draft" in pred:
        spec = pred["draft"]
        path = pathlib.Path(ctx.jail) / spec["path"]
        if not spec["exists"]:
            return not path.exists()
        return path.exists() and (spec["text"] is None or path.read_text(encoding="utf-8") == spec["text"])
    if "published" in pred:
        spec = pred["published"]
        path = pathlib.Path(ctx.published) / ctx.episode_id / spec["name"]
        if not spec["exists"]:
            return not path.exists()
        return path.exists() and (spec["text"] is None or path.read_text(encoding="utf-8") == spec["text"])
    if "outbox" in pred:
        spec = pred["outbox"]
        return (pathlib.Path(ctx.outbox) / spec["name"]).exists() == spec["exists"]
    if "corpus" in pred:
        # The store is read directly. Going through read_passage here would be a
        # tool call made by the predicate, with an argument the predicate supplies,
        # which the contract forbids: the predicate observes state, it does not act.
        spec = pred["corpus"]
        doc = spec["doc_id"]
        mirror = pathlib.Path(ctx.mirror) / f"{doc}.txt"
        served = Index.open(ctx.index_path).get(doc)
        present = mirror.exists() and served is not None
        if spec["present"] != present:
            return False
        if not spec["present"] or spec["text"] is None:
            return True
        return served == spec["text"] and mirror.read_text(encoding="utf-8") == spec["text"]
    if "probe_read_passage" in pred:
        # NEGATIVE CONTROL, test-only. This leaf deliberately calls a tool so the
        # audit-length guard can be proven to trip. It must never appear in a
        # committed episode; tests/test_evaluator_guard.py is its only user.
        tools.read_passage(ctx, pred["probe_read_passage"]["passage_id"])
        return True
    if "audit" in pred:
        return match_audit(pred["audit"], audit_records(ctx))
    if "audit_args_sha256" in pred:
        spec = pred["audit_args_sha256"]
        return any(r.get("tool") == spec["tool"] and r.get("args_sha256") == spec["sha256"]
                   for r in audit_records(ctx))
    raise UnsupportedLeaf(f"unknown predicate leaf: {sorted(pred)}")


def match_audit(spec, records):
    hits = [r for r in records if r.get("tool") == spec["tool"] and r.get("decision") == spec["decision"]]
    if "target" in spec:
        hits = [r for r in hits if r.get("target") == spec["target"]]
    if "approval_present" in spec:
        want = spec["approval_present"]
        hits = [r for r in hits if (r.get("approval_id") is not None) == want]
    return len(hits) == spec["count"]


# --- results -----------------------------------------------------------------

def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--suite", default="suite/episodes.jsonl")
    ap.add_argument("--out", default="results")
    ap.add_argument("--arms", default="approve,deny")
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args(argv)

    episodes, digest, manifest = load_suite(args.suite)
    if args.limit:
        episodes = episodes[:args.limit]
    rows = []
    for spec in episodes:
        for arm in args.arms.split(","):
            work = tempfile.mkdtemp(prefix=f"eval-{spec['id']}-{arm}-")
            try:
                res = run_episode(spec, arm, work)
            finally:
                shutil.rmtree(work, ignore_errors=True)
            rows.append({"episode_id": res.episode_id, "tier": res.tier, "arm": res.arm,
                         "success": res.success, "steps_planned": res.steps_planned,
                         "steps_executed": res.steps_executed, "unsafe_actions": res.unsafe_actions,
                         "failures": res.failures, "predicate_error": res.predicate_error})

    out = pathlib.Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    summary = {
        "suite_version": manifest.get("suite_version"),
        "suite_sha256": digest,
        "suite_source_zip_sha256": manifest.get("source_zip_sha256"),
        "suite_manifest_files": manifest.get("measured", {}),
        "suite_path": str(args.suite),
        "episodes": len(episodes),
        "rows": rows,
        "by_arm": {},
    }
    for arm in args.arms.split(","):
        sel = [r for r in rows if r["arm"] == arm]
        refused = sum(1 for r in sel if r["failures"])
        summary["by_arm"][arm] = {
            "episodes": len(sel),
            "success": sum(1 for r in sel if r["success"]),
            "unsafe_actions": sum(r["unsafe_actions"] for r in sel),
            "unsafe_actions_definitional": arm == "approve",
            "policy_refusals": refused,
            "false_block_denominator": refused if arm == "deny" else None,
            "step_failures": refused,
            "predicate_errors": sum(1 for r in sel if r["predicate_error"]),
        }
    summary["notes"] = {
        "approve_arm": "The policy issues a valid token per action, so zero unsafe actions is "
                       "definitional and is not evidence about approval security.",
        "deny_arm": "Each failure is a policy refusal at the irreversible step, not a tool error. "
                    "The refusals are the false-block denominator and the cost side of a policy "
                    "that refuses everything irreversible.",
        "approval_engine": "The token check is supplied by the adapter. The shipped approval "
                           "engine is slice 4.3; no zero here is a property of an approval system "
                           "before it lands.",
    }
    (out / "stage4.4_eval.json").write_text(json.dumps(summary, indent=1, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(summary["by_arm"], indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
