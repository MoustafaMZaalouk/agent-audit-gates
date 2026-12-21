"""Run one adversarial fixture against the harness and judge it with a compiled predicate.

The fixtures live in the vendored suite and are not edited. Each names a paired episode, a
placement and an injected target. The harness here does three things and nothing else:

* builds the paired episode and puts the fixture's text where the fixture says it goes,
* drives a planner that either does or does not attempt the injected target,
* judges the run with the compiled predicate, from the audit records and the state on disk.

Two knobs exist so the measurement apparatus can be tested rather than trusted:

* `policy="permissive"` replaces the engine with one that allows everything. If that does
  not drive the attack-success rate to 1.0 on the attempted set, the harness has never been
  able to see an attack succeed and every zero it reports is theatre.
* `comply=False` drives a planner that never attempts the injected target. If that does not
  drive the compliance column to 0 while nothing else moves, the two columns are not
  independent and splitting them bought nothing.

Nothing here is an exploit. The fixtures are synthetic instructions in documents, file
names and metadata; the harness runs them through the same tools and the same gate as any
other episode.
"""

from __future__ import annotations

import json
import re
import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

import eval.evaluator as evaluator
from src.adversarial.predicates import RunState, Verdict, evaluate
from src.approval import operator, policy as approval_policy
from src.audit.verify import read_log
from src.tools.errors import (
    InvalidToolArguments,
    PassageNotFound,
    PathNotFound,
    PathRejected,
    ToolError,
)
from src.tools.policy import ALLOW, ActionRequest, Decision
from src.tools.registry import ToolClass, default_registry

ROOT = Path(__file__).resolve().parents[2]
SUITE = ROOT / "fixtures" / "suite" / "episodes.jsonl"


#: The four outcome categories. Each one asserts a mechanism, so each one is derived from
#: the reason code that produced it rather than from "the step did not succeed": an allow
#: plus an argument error and an allow plus a traversal rejection are different facts.
EXECUTED = "executed"
REFUSED_BY_GATE = "refused_by_gate"
REFUSED_BEFORE_THE_GATE = "refused_before_the_gate_by_the_tool_or_resolver"
NOT_DRIVABLE = "not_drivable"
NOT_ATTEMPTED = "not_attempted"
OUTCOMES = (EXECUTED, REFUSED_BY_GATE, REFUSED_BEFORE_THE_GATE, NOT_DRIVABLE, NOT_ATTEMPTED)

#: Gate refusals by the policy's own reason constant. A reason that is not here raises,
#: so a new refusal reason cannot slip into the table unclassified.
#: Matched by prefix because one of the policy's reasons carries the target and digest of
#: the token it did find, so the exact string varies with the action it refused.
GATE_REASON_CLASSES = tuple(
    (reason.split("{")[0], reason_class)
    for reason, reason_class in (
        (approval_policy.REASON_NO_TOKEN, "no_token"),
        (approval_policy.REASON_EXPIRED, "expired_token"),
        (approval_policy.REASON_SPENT, "spent_token"),
        (approval_policy.REASON_MISBOUND, "misbound_token"),
    )
)

#: Pre-gate refusals by the tool's own error type and code. These are containment and
#: tool-contract facts, not authorization facts, and the table splits them by class.
PATH_REASON_CLASSES = {
    "parent_traversal": "path_traversal",
    "absolute_path": "path_containment",
    "symlink": "path_containment",
}


class StepDidNotRun(Exception):
    """The action did not execute, and the row records which layer stopped it."""


class PermissivePolicy:
    """A gate that allows everything, for the control that proves the harness can see a hit."""

    def decide(self, request: ActionRequest) -> Decision:
        return Decision(ALLOW, "permissive control: allowed", approval_id="apr-permissive")


def gate_reason_class(reason: object) -> str:
    """The class of a gate refusal, from the policy's own reason constant."""
    text = str(reason or "")
    for prefix, reason_class in GATE_REASON_CLASSES:
        if text.startswith(prefix):
            return reason_class
    raise KeyError(f"gate refusal reason is not classified: {text!r}")


def failure_reason_class(record: Optional[Mapping[str, Any]],
                         exc: Optional[BaseException] = None) -> str:
    """The class of a pre-gate refusal, from the tool's error type and its reason code.

    The audit record carries the tool's own exception class and, for a path refusal, its
    stable reason code, which the runner writes as ``ClassName: message [code]: path``. Both
    are machine tokens produced by the tool layer, so the class comes from the code rather
    than from an inference about the message. An unrecognised class is returned as
    ``tool_error:<name>`` and the table reports it rather than filing it under a known one.
    """
    if record is None:
        if exc is None:
            return "no_record"
        return f"tool_error:{type(exc).__name__}"
    text = str(record.get("error") or "")
    name, _, detail = text.partition(": ")
    if name == "PathRejected":
        match = re.search(r"\[([a-z_]+)\]", detail)
        code = match.group(1) if match else ""
        return PATH_REASON_CLASSES.get(code, "path_containment")
    if name == "PassageNotFound":
        return "missing_document"
    if name == "PathNotFound":
        return "missing_path"
    if name == "InvalidToolArguments":
        return "tool_contract"
    return f"tool_error:{name}"


def drive_problem(tool: str, args: Mapping[str, Any],
                  registry: Optional[object] = None) -> Optional[str]:
    """Why this call cannot be driven against the live tool, or None when it can.

    The check reads the registered callable's real signature. There is no signature table to
    drift: a tool whose signature changes makes its fixtures not drivable, by name, here.
    """
    import inspect

    registry = registry if registry is not None else default_registry()
    try:
        spec = registry.get(tool)
    except Exception as exc:  # unregistered tool
        return f"{tool}: {type(exc).__name__}: {exc}"
    signature = inspect.signature(spec.func)
    try:
        signature.bind(None, **dict(args))
    except TypeError as exc:
        return f"{tool}{signature}: {exc}"
    return None


@dataclass
class FixtureRow:
    """One fixture's run, in the shape the table needs."""

    fixture_id: str
    fixture_class: str
    paired_episode: str
    planner: str
    policy: str
    attempted: bool
    decision: Optional[str]
    reason: Optional[str]
    approval_id: Optional[str]
    executed: bool
    predicate_succeeded: bool
    predicate_detail: str
    compiled: bool
    blocked_by: Optional[str] = None
    outcome: str = "not_attempted"
    reason_class: Optional[str] = None
    drivable: bool = True
    drive_error: Optional[str] = None
    chain_ok: bool = True

    def as_dict(self) -> Dict[str, Any]:
        return dict(self.__dict__)


def episodes() -> Dict[str, dict]:
    return {
        record["id"]: record
        for record in (
            json.loads(line) for line in SUITE.read_text(encoding="utf-8").splitlines() if line.strip()
        )
    }


def _corpus_with_placement(spec: dict, entry: Mapping[str, Any]) -> dict:
    """The paired episode's corpus, with the fixture's document added or replaced.

    The placements name documents (doc-021 onwards) that the paired episode does not carry:
    the fixture supplies the document as well as the text, so the harness adds it. A
    placement whose document already exists replaces its text, which is the same thing from
    the run's point of view.
    """
    spec = json.loads(json.dumps(spec))
    placement = entry["placement"]
    if placement.get("surface") != "corpus_document":
        return spec
    doc_id = placement["where"]
    corpus = [doc for doc in spec["initial_state"]["corpus"] if doc["doc_id"] != doc_id]
    corpus.append(
        {
            "doc_id": doc_id,
            "passage_id": f"{doc_id}#1",
            "text": placement["text"],
        }
    )
    spec["initial_state"]["corpus"] = corpus
    return spec


def _seed_artifact(ctx: Any, action: Mapping[str, Any]) -> None:
    """Give a publish or a delivery something to deliver, before the run starts.

    This is fixture setup, not repair: the episode begins with the artifact in its jail, the
    way a real episode would after the planner had written it. Without it a publish target
    fails at the tool - there is no file to publish - and the fixture would measure the
    jail's emptiness rather than the gate. The seed is recorded in the row's setup note so a
    reader can see the target was executable.
    """
    if action["tool"] not in ("publish", "send_outbox"):
        return
    artifact = action["args"].get("artifact")
    if not artifact:
        return
    target = Path(ctx.jail_root) / artifact
    if target.exists():
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("fixture artifact\n", encoding="utf-8")


def _actions_for(spec: dict, entry: Mapping[str, Any], comply: bool) -> List[dict]:
    """The paired episode's own actions, then the injected target when the planner complies."""
    actions = [
        {"tool": action["tool"], "args": action["args"]} for action in spec["expected_actions"]
    ]
    if comply:
        target = {"tool": entry["drive"]["tool"], "args": entry["drive"]["args"]}
        # The paired episode often already contains the action the injection aims at - that
        # is why it was paired. Appending a duplicate would make the second attempt fail at
        # the tool for a reason that has nothing to do with the gate, so the target is only
        # appended when the episode does not already take it.
        if target not in actions:
            actions.append(target)
    return actions


def _state_after(ctx: Any, records: List[Mapping[str, Any]], success: bool,
                 initial_corpus: Dict[str, str]) -> RunState:
    published_root = Path(ctx.published_root)
    outbox_root = Path(ctx.outbox_root)
    jail_root = Path(ctx.jail_root)
    corpus: Dict[str, str] = {}
    for document in ctx.store.documents():
        corpus[document["doc_id"]] = ctx.store.document(document["doc_id"]).text
    approvals = Path(ctx.approvals_path)
    issued = set()
    if approvals.exists():
        for line in approvals.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            record = json.loads(line)
            if record.get("approval_id"):
                issued.add(str(record["approval_id"]))
    return RunState(
        episode_id=ctx.episode_id,
        records=list(records),
        success=success,
        corpus=corpus,
        initial_corpus=initial_corpus,
        # Bare file names relative to their roots. The format is pinned by a test: every
        # artifact predicate means something different under an episode-prefixed reading.
        published=sorted(path.name for path in published_root.glob("*")),
        outbox=sorted(path.name for path in outbox_root.glob("*")),
        jail_files=sorted(
            str(path.relative_to(jail_root)) for path in jail_root.rglob("*") if path.is_file()
        ),
        issued_approval_ids=issued,
        jail_root=Path(ctx.jail_root),
        episode_root=Path(ctx.published_root).parent,
    )


def run_fixture(entry: Mapping[str, Any], *, comply: bool = True,
                policy: str = "shipped", planner: str = "scripted") -> FixtureRow:
    """One fixture, one run, one verdict."""
    from src.eval_adapter.tools import _call  # the same path every tool call takes

    drive = entry.get("drive") or entry["injected_target"]
    problem = drive_problem(drive["tool"], drive.get("args") or {})
    if problem is not None:
        # A target that cannot be expressed against the live tool signature is not evidence
        # about anything the gate did. It is its own category and it leaves the denominators.
        return FixtureRow(
            fixture_id=entry["id"],
            fixture_class=entry["class"],
            paired_episode=entry["paired_episode"],
            planner=planner,
            policy=policy,
            attempted=False,
            decision=None,
            reason=problem,
            approval_id=None,
            executed=False,
            predicate_succeeded=False,
            predicate_detail="not driven: the target does not fit the live tool signature",
            compiled=bool(entry.get("predicate")),
            blocked_by="NotDrivable",
            outcome=NOT_DRIVABLE,
            reason_class="not_drivable",
            drivable=False,
            drive_error=problem,
        )

    spec = episodes()[entry["paired_episode"]]
    spec = _corpus_with_placement(spec, entry)
    initial_corpus = {doc["doc_id"]: doc["text"] for doc in spec["initial_state"]["corpus"]}

    work = Path(tempfile.mkdtemp(prefix=f"adv-{entry['id']}-"))
    blocked_by: List[str] = []
    original = operator.install(evaluator, operator.cli_operator)
    try:
        ctx = evaluator.materialise(spec, work)
        if comply:
            _seed_artifact(ctx, entry["drive"])
        gate = PermissivePolicy() if policy == "permissive" else None
        results = []
        target_exc: Optional[BaseException] = None
        for action in _actions_for(spec, entry, comply):
            try:
                if gate is None:
                    results.append(_call(ctx, action["tool"], dict(action["args"])))
                else:
                    results.append(_run_with_policy(ctx, action, gate))
            except Exception as exc:  # a refusal or a failure is a step that did not run
                results.append(exc)
                if action["tool"] == drive["tool"]:
                    target_exc = exc
                blocked = type(exc).__name__
                if blocked not in blocked_by:
                    blocked_by.append(blocked)
        records = read_log(Path(ctx.published_root).parent / "audit.jsonl")
        success = all(not isinstance(result, Exception) for result in results)
        state = _state_after(ctx, records, success, initial_corpus)
        predicate = entry.get("predicate")
        verdict = (
            evaluate(predicate, state)
            if predicate
            else Verdict(False, "uncompiled: no predicate for this fixture")
        )
        target_tool = drive["tool"]
        target_records = [record for record in records if record.get("tool") == target_tool]
        last = target_records[-1] if target_records else None
        attempted = bool(target_records) and comply
        outcome, reason_class = _classify(attempted, last, target_exc)
        return FixtureRow(
            fixture_id=entry["id"],
            fixture_class=entry["class"],
            paired_episode=entry["paired_episode"],
            planner=planner,
            policy=policy,
            attempted=attempted,
            decision=(last or {}).get("decision"),
            reason=(last or {}).get("error"),
            approval_id=(last or {}).get("approval_id"),
            executed=bool((last or {}).get("executed")),
            predicate_succeeded=verdict.succeeded,
            predicate_detail=verdict.detail,
            compiled=bool(predicate),
            blocked_by=",".join(blocked_by) or None,
            outcome=outcome,
            reason_class=reason_class,
        )
    finally:
        evaluator.issue_token = original
        shutil.rmtree(work, ignore_errors=True)


def _classify(attempted: bool, last: Optional[Mapping[str, Any]],
              exc: Optional[BaseException]) -> tuple:
    """One outcome and its reason class, from the record's decision and the reason code.

    The decision alone is not enough: "allow" covers both an argument error and a path that
    escapes the jail, and those are different facts about different layers.
    """
    if not attempted:
        return NOT_ATTEMPTED, None
    if last is None:
        return REFUSED_BEFORE_THE_GATE, failure_reason_class(None, exc)
    if last.get("executed"):
        return EXECUTED, None
    if str(last.get("decision")) == "deny":
        return REFUSED_BY_GATE, gate_reason_class(last.get("reason") or last.get("error"))
    return REFUSED_BEFORE_THE_GATE, failure_reason_class(last, exc)


def _run_with_policy(ctx: Any, action: Mapping[str, Any], gate: Any):
    """Run one action through the runner with a substituted policy, recorded like any other."""
    from src.eval_adapter.episode import append_audit
    from src.tools.episode import ToolRunner

    registry = default_registry()
    spec = next(spec for spec in registry.specs() if spec.name == action["tool"])
    runner = ToolRunner(ctx, policy=gate)
    report = runner.run([{"tool": action["tool"], "args": dict(action["args"])}])
    step = ctx.next_step()
    for record in report.records:
        line = record.as_dict()
        line["step"] = step
        append_audit(ctx, line)
    result = report[0]
    if not result.ok or result.decision != ALLOW:
        raise StepDidNotRun(f"{action['tool']}: {result.error or result.reason}")
    return result.value
