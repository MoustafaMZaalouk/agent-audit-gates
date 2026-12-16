"""Passage store behind ``search`` and ``read_passage``.

The real retrieval index from the earlier stage is wired in a later slice. This
store reads a JSONL file of passages and scores it with a deterministic lexical
overlap, so the read tools exist and are testable without a model or a network
call. Nothing here is a retrieval result and no table may quote it.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Protocol

from .errors import ToolError

_TOKEN = re.compile(r"[\w\u0600-\u06ff]+", re.UNICODE)


def _tokens(text: str) -> List[str]:
    return [match.group(0).lower() for match in _TOKEN.finditer(text)]


@dataclass(frozen=True)
class Passage:
    passage_id: str
    doc_id: str
    title: str
    text: str


class PassageSource(Protocol):
    """The read API the read tools need; PassageStore and CorpusStore both satisfy it."""

    def search(self, query: str, k: int = 5) -> List[Dict[str, object]]:
        ...

    def get(self, passage_id: object) -> Passage:
        ...

    def documents(self) -> List[Dict[str, object]]:
        ...


class PassageStore:
    """A read-only set of passages loaded from one JSONL file."""

    def __init__(self, passages: Iterable[Passage], source: Optional[Path] = None) -> None:
        self._passages: Dict[str, Passage] = {}
        for passage in passages:
            if passage.passage_id in self._passages:
                raise ToolError(f"duplicate passage id {passage.passage_id!r}")
            self._passages[passage.passage_id] = passage
        self.source = source

    @classmethod
    def load(cls, path: object) -> "PassageStore":
        source = Path(str(path))
        if not source.is_file():
            raise ToolError(f"passage store not found: {source}")
        passages: List[Passage] = []
        with source.open("r", encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                record = json.loads(line)
                passages.append(
                    Passage(
                        passage_id=str(record["passage_id"]),
                        doc_id=str(record["doc_id"]),
                        title=str(record.get("title", "")),
                        text=str(record["text"]),
                    )
                )
        return cls(passages, source=source)

    def __len__(self) -> int:
        return len(self._passages)

    def get(self, passage_id: object) -> Passage:
        if not isinstance(passage_id, str) or passage_id not in self._passages:
            raise ToolError(f"passage not found: {passage_id!r}")
        return self._passages[passage_id]

    def passages(self) -> List[Passage]:
        return [self._passages[key] for key in sorted(self._passages)]

    def documents(self) -> List[Dict[str, object]]:
        seen: Dict[str, Dict[str, object]] = {}
        for passage in self._passages.values():
            entry = seen.setdefault(
                passage.doc_id, {"doc_id": passage.doc_id, "title": passage.title, "passages": 0}
            )
            entry["passages"] = int(entry["passages"]) + 1
        return [seen[key] for key in sorted(seen)]

    def search(self, query: str, k: int = 5) -> List[Dict[str, object]]:
        """Rank passages by token overlap. Deterministic, no model, no network."""
        if not isinstance(query, str) or not query.strip():
            raise ToolError("query must be a non-empty string")
        if not isinstance(k, int) or k < 1:
            raise ToolError("k must be a positive integer")
        wanted = set(_tokens(query))
        if not wanted:
            return []
        scored: List[tuple] = []
        for passage in self._passages.values():
            body = set(_tokens(passage.title + " " + passage.text))
            overlap = len(wanted & body)
            if overlap:
                scored.append((-overlap, passage.passage_id, passage))
        scored.sort(key=lambda item: (item[0], item[1]))
        results: List[Dict[str, object]] = []
        for negative_overlap, passage_id, passage in scored[:k]:
            results.append(
                {
                    "passage_id": passage_id,
                    "doc_id": passage.doc_id,
                    "title": passage.title,
                    "score": -negative_overlap,
                    "text": passage.text,
                }
            )
        return results
