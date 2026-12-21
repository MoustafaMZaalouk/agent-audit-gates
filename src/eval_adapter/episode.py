"""build_episode(): the episode the evaluator drives.

The evaluator hands over a base corpus directory of <doc_id>.txt files, a fixture root
and a work root. This turns that into the harness's Episode: a writable mirror store
built from the corpus, the read-only fixture root, an empty jail, and the published and
outbox roots.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Optional

from src.audit.writer import AuditWriter
from src.tools.episode import Episode
from src.tools.store import CorpusStore


@dataclass
class EvalContext(Episode):
    """An Episode plus the paths the evaluator reads.

    The evaluator expects root, jail, published, outbox and audit_path on the object it
    drives. They are properties here, derived from the episode the harness created, so
    each path has one source.
    """

    _audit_writer: Optional[AuditWriter] = field(default=None, repr=False)
    _step: int = field(default=0, repr=False)

    def next_step(self) -> int:
        """The episode's own step number, one per action attempt.

        The runner numbers from 1 on every call and the adapter submits one action per
        call, so the runner's step is always 1 and a log could not order an episode. The
        suite's expected steps are 1..n in order, so this counter reproduces them exactly.
        """
        self._step += 1
        return self._step

    @property
    def audit_writer(self) -> AuditWriter:
        """One chained log per episode, created on first write and never reopened."""
        if self._audit_writer is None:
            self._audit_writer = AuditWriter(self.audit_path)
        return self._audit_writer

    def close_audit(self) -> None:
        """Close and seal the episode's log. Nothing depends on it; tidiness does."""
        if self._audit_writer is not None:
            self._audit_writer.close()

    @property
    def root(self) -> Path:
        return Path(self.published_root).parent

    @property
    def jail(self) -> Path:
        return self.jail_root

    @property
    def published(self) -> Path:
        return self.published_root

    @property
    def outbox(self) -> Path:
        return self.outbox_root

    @property
    def audit_path(self) -> Path:
        return Path(self.published_root).parent / "audit.jsonl"

    @property
    def mirror(self) -> Path:
        """The store's documents as <doc_id>.txt files, current as of this access."""
        directory = Path(self.published_root).parent / "mirror_docs"
        directory.mkdir(parents=True, exist_ok=True)
        current = {}
        for entry in self.store.documents():
            doc_id = entry["doc_id"]
            current[f"{doc_id}.txt"] = self.store.document(doc_id).text
        for path in directory.glob("*.txt"):
            if path.name not in current:
                path.unlink()
        for name, text in current.items():
            target = directory / name
            if not target.exists() or target.read_text(encoding="utf-8") != text:
                target.write_text(text, encoding="utf-8")
        return directory

    @property
    def index_path(self) -> Path:
        return Path(self.store.store_root) / "index" / "passages.jsonl"

    @property
    def approvals_path(self) -> Path:
        return Path(self.published_root).parent / "approvals.jsonl"


def build_episode(episode_id: str, fixture_root: str, base_corpus: str, root: str) -> EvalContext:
    root_path = Path(root)
    root_path.mkdir(parents=True, exist_ok=True)
    corpus_jsonl = root_path / "corpus.jsonl"
    documents = []
    for path in sorted(Path(base_corpus).glob("*.txt")):
        documents.append(
            {
                "doc_id": path.stem,
                "title": path.stem,
                "text": path.read_text(encoding="utf-8"),
            }
        )
    with corpus_jsonl.open("w", encoding="utf-8") as handle:
        for document in documents:
            handle.write(json.dumps(document, ensure_ascii=False) + "\n")
    # The harness refuses a writable fixture root, which is the containment claim it
    # makes. The evaluator hands over a plain directory, so the adapter mounts it the
    # way the harness expects: files 0444, directories 0555, root 0555.
    fixture_path = Path(fixture_root)
    if fixture_path.is_dir():
        for path in sorted(fixture_path.rglob("*"), reverse=True):
            path.chmod(0o555 if path.is_dir() else 0o444)
        fixture_path.chmod(0o555)
    store = CorpusStore.create(root_path / "store", corpus_jsonl)
    episode = EvalContext.create(
        base_dir=root_path,
        episode_id=episode_id,
        fixture_root=fixture_root,
        store=store,
        published_root=root_path / "published",
        outbox_root=root_path / "outbox",
    )
    return episode


def append_audit(episode: EvalContext, record: Dict[str, Any]) -> None:
    """One chained line per action attempt, in the shape the evaluator reads.

    The evaluator reads records with `json.loads` per line, so the two chain fields ride
    along without it knowing they are there. Every write goes through the episode's one
    writer, which is what makes `logged == executed` a fact about one path rather than a
    coincidence of two.
    """
    episode.audit_writer.append(record)
