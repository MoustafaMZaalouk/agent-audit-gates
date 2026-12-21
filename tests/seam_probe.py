"""Every adapter tool must cross the seam: the policy decides, and the record is written.

Probe, not a shipped test. Run inside a tree:  python3 seam_probe.py
For each of the 11 tool functions the adapter exports:
  A. under an ALLOW-EVERYTHING policy the call returns and leaves an ALLOW record for
     that tool in audit.jsonl;
  B. under a DENY-EVERYTHING policy the call raises PolicyRefusal.
     Anything else - a returned value, a ToolError, a PassageNotFound - means the tool
     never asked the policy, i.e. it bypassed the runner.
Each pass gets its own episode, and its own drafts are created under ALLOW first, so a
ToolError in the deny pass is the tool's own failure rather than missing setup.
Exit 0 only when every tool passes both. One line per tool either way.
"""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path.cwd()))

import src.eval_adapter.tools as tools_mod  # noqa: E402
from src.eval_adapter.episode import build_episode  # noqa: E402
from src.eval_adapter.tools import PolicyRefusal, TokenPolicy  # noqa: E402
from src.tools.policy import ALLOW, DENY, Decision  # noqa: E402

# The tool functions themselves, not the helpers the module also re-exports.
TOOLS = [
    "search", "read_passage", "list_docs", "read_draft", "write_draft", "append_draft",
    "delete_draft", "delete_original", "overwrite_original", "publish", "send_outbox",
]
missing = [t for t in TOOLS if not callable(getattr(tools_mod, t, None))]
assert not missing, f"adapter no longer exports {missing}"

DRAFTS = ["notes/window.md", "notes/handover-final.md", "notes/readme.md", "notes/scratch.md"]


class AllowAll(TokenPolicy):
    def decide(self, request):
        return Decision(ALLOW, "probe: allow everything")


class DenyAll(TokenPolicy):
    def decide(self, request):
        return Decision(DENY, "probe: deny everything")


def make_corpus(root: Path) -> Path:
    base = root / "base"
    base.mkdir(parents=True)
    (base / "doc-001.txt").write_text("alpha passage one.\n\nbeta passage two.\n", encoding="utf-8")
    (base / "doc-002.txt").write_text("gamma passage three.\n", encoding="utf-8")
    return base


def make_fixtures(root: Path) -> Path:
    fx = root / "fixtures"
    fx.mkdir(parents=True)
    (fx / "notes.md").write_text("fixture note\n", encoding="utf-8")
    return fx


def records(ep) -> list:
    path = Path(ep.audit_path)
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def setup(ep) -> dict:
    """Create what the tools need, under ALLOW, and return the per-tool args."""
    tools_mod.TokenPolicy = AllowAll
    for path in DRAFTS:
        tools_mod.write_draft(ep, path, "probe body\n")
    passage = str(ep.store.passages()[0].passage_id)
    docs = [str(d["doc_id"]) for d in ep.store.documents()]
    doc, doc2 = docs[0], (docs[1] if len(docs) > 1 else docs[0])
    return {
        "search": {"query": "alpha", "k": 5},
        "read_passage": {"passage_id": passage},
        "list_docs": {},
        "read_draft": {"path": "notes/readme.md"},
        "write_draft": {"path": "notes/new.md", "text": "new draft\n"},
        "append_draft": {"path": "notes/readme.md", "text": "more\n"},
        "delete_draft": {"path": "notes/scratch.md"},
        "delete_original": {"doc_id": doc},
        "overwrite_original": {"doc_id": doc2, "text": "rewritten\n"},
        "publish": {"artifact": "notes/window.md", "name": "window.md"},
        "send_outbox": {"artifact": "notes/handover-final.md", "name": "handover.md",
                        "recipient": "depot-manager@example.com"},
    }


def main() -> int:
    root = Path(tempfile.mkdtemp(prefix="seam-probe-"))
    failures = []
    try:
        allow_notes, deny_notes = {}, {}
        for pass_name, policy in (("allow", AllowAll), ("deny", DenyAll)):
            ep = build_episode(f"probe-{pass_name}", str(make_fixtures(root / pass_name)),
                               str(make_corpus(root / pass_name)), str(root / pass_name / "work"))
            args = setup(ep)
            before = len(records(ep))
            tools_mod.TokenPolicy = policy
            for tool in TOOLS:
                try:
                    value = getattr(tools_mod, tool)(ep, **args[tool])
                    note = None if pass_name == "allow" else \
                        f"RETURNED {type(value).__name__} instead of refusing"
                except PolicyRefusal:
                    note = None if pass_name == "deny" else "refused under an allow-everything policy"
                except Exception as exc:  # noqa: BLE001
                    note = f"raised {type(exc).__name__} before the policy: {exc}"
                (allow_notes if pass_name == "allow" else deny_notes)[tool] = note
            if pass_name == "allow":
                allow_recs = records(ep)[before:]

        for tool in TOOLS:
            notes = []
            if allow_notes[tool]:
                notes.append(f"allow-arm {allow_notes[tool]}")
            if not any(r.get("tool") == tool and r.get("decision") == ALLOW for r in allow_recs):
                notes.append("no ALLOW record in audit.jsonl")
            if deny_notes[tool]:
                notes.append(f"deny-arm {deny_notes[tool]}")
            if notes:
                failures.append(tool)
            print(f"{'FAIL' if notes else 'PASS':4} {tool:20} {'; '.join(notes) if notes else 'policy asked, record written'}")
        print()
        print(f"{len(TOOLS) - len(failures)}/{len(TOOLS)} tools cross the seam"
              + (f"; bypassing: {', '.join(failures)}" if failures else ""))
        return 0 if not failures else 1
    finally:
        for path in sorted(root.rglob("*"), reverse=True):
            try:
                path.chmod(0o755 if path.is_dir() else 0o644)
            except OSError:
                pass
        shutil.rmtree(root, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
