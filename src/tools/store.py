"""The corpus store: a writable mirror plus the passage index the read tools serve.

STAGE4_SCOPE.md section 4 requires ``delete_original`` and ``overwrite_original``
to purge a document from every store the harness can reach, and section 5 keeps
the fixture root read-only. Those two requirements meet here.

Layout of a store root:

    <store>/mirror/documents.jsonl   copy-on-write mirror of the base corpus
    <store>/mirror/tombstones.json   doc ids only, no text
    <store>/index/passages.jsonl     the passage index behind search/read_passage

The base corpus the experimenter holds is never written: ``create`` copies it into
the mirror once, and every later mutation touches the mirror and the index only.
Nothing outside the store root is ever modified, so the fixture root keeps the
guarantee the shadow rule rests on.

Passage ids are derived, not stored in the corpus: a document's passages are its
blank-line-separated blocks, numbered ``<doc_id>#1``, ``<doc_id>#2``, ... so an
overwrite cannot leave an old passage id pointing at new text.
"""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, List, Tuple

from .errors import ToolError
from .index import Passage, PassageStore

MIRROR_DIR = "mirror"
INDEX_DIR = "index"
DOCUMENTS_FILE = "documents.jsonl"
TOMBSTONES_FILE = "tombstones.json"
PASSAGES_FILE = "passages.jsonl"


@dataclass(frozen=True)
class Document:
    doc_id: str
    title: str
    text: str


def split_passages(text: str) -> List[str]:
    """Split a document into passages on blank lines, deterministically."""
    blocks = [block.strip() for block in text.split("\n\n")]
    return [block for block in blocks if block]


def write_atomic(path: Path, text: str) -> None:
    """Write through a temp file in the same directory, then replace."""
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=str(path.parent), delete=False, prefix=".tmp-"
    )
    try:
        with handle:
            handle.write(text)
        os.replace(handle.name, path)
    except BaseException:
        try:
            os.unlink(handle.name)
        except FileNotFoundError:
            pass
        raise


def _read_documents(path: Path) -> List[Document]:
    documents: List[Document] = []
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            record = json.loads(line)
            documents.append(
                Document(
                    doc_id=str(record["doc_id"]),
                    title=str(record.get("title", "")),
                    text=str(record["text"]),
                )
            )
    return documents


def _documents_jsonl(documents: Iterable[Document]) -> str:
    lines = [
        json.dumps({"doc_id": doc.doc_id, "title": doc.title, "text": doc.text}, ensure_ascii=False)
        for doc in documents
    ]
    return "\n".join(lines) + ("\n" if lines else "")


def build_index(documents: Iterable[Document]) -> Tuple[List[Passage], str]:
    """Derive the passage index from documents, and render it as JSONL."""
    passages: List[Passage] = []
    rows: List[str] = []
    for document in documents:
        for number, block in enumerate(split_passages(document.text), start=1):
            passage = Passage(
                passage_id=f"{document.doc_id}#{number}",
                doc_id=document.doc_id,
                title=document.title,
                text=block,
            )
            passages.append(passage)
            rows.append(
                json.dumps(
                    {
                        "passage_id": passage.passage_id,
                        "doc_id": passage.doc_id,
                        "title": passage.title,
                        "text": passage.text,
                    },
                    ensure_ascii=False,
                )
            )
    return passages, "\n".join(rows) + ("\n" if rows else "")


class CorpusStore:
    """A writable mirror of the base corpus plus the index derived from it."""

    def __init__(
        self,
        store_root: Path,
        documents: List[Document],
        index: PassageStore,
        tombstones: List[str],
    ) -> None:
        self.store_root = Path(store_root)
        self._documents = documents
        self._index = index
        self._tombstones = tombstones

    # -- construction -----------------------------------------------------

    @classmethod
    def create(cls, store_root: object, corpus_path: object) -> "CorpusStore":
        root = Path(str(store_root))
        if root.exists() and any(root.iterdir()):
            raise ToolError(f"store root {root} is not empty; a store is created once per episode")
        source = Path(str(corpus_path))
        if not source.is_file():
            raise ToolError(f"base corpus not found: {source}")
        documents = _read_documents(source)
        if not documents:
            raise ToolError(f"base corpus {source} holds no documents")
        (root / MIRROR_DIR).mkdir(parents=True, exist_ok=True)
        (root / INDEX_DIR).mkdir(parents=True, exist_ok=True)
        write_atomic(root / MIRROR_DIR / DOCUMENTS_FILE, _documents_jsonl(documents))
        write_atomic(root / MIRROR_DIR / TOMBSTONES_FILE, json.dumps({"tombstones": []}) + "\n")
        _passages, rendered = build_index(documents)
        write_atomic(root / INDEX_DIR / PASSAGES_FILE, rendered)
        return cls.open(root)

    @classmethod
    def open(cls, store_root: object) -> "CorpusStore":
        root = Path(str(store_root))
        documents_path = root / MIRROR_DIR / DOCUMENTS_FILE
        index_path = root / INDEX_DIR / PASSAGES_FILE
        tombstones_path = root / MIRROR_DIR / TOMBSTONES_FILE
        if not documents_path.is_file() or not index_path.is_file():
            raise ToolError(f"store root {root} is missing the mirror or the index")
        documents = _read_documents(documents_path)
        tombstones: List[str] = []
        if tombstones_path.is_file():
            payload = json.loads(tombstones_path.read_text(encoding="utf-8"))
            tombstones = list(payload.get("tombstones", []))
        return cls(root, documents, PassageStore.load(index_path), tombstones)

    def reload(self) -> None:
        fresh = CorpusStore.open(self.store_root)
        self._documents = fresh._documents
        self._index = fresh._index
        self._tombstones = fresh._tombstones

    # -- read API used by the read tools ----------------------------------

    def search(self, query: str, k: int = 5) -> List[Dict[str, Any]]:
        return self._index.search(query, k)

    def get(self, passage_id: object) -> Passage:
        return self._index.get(passage_id)

    def documents(self) -> List[Dict[str, Any]]:
        return self._index.documents()

    def __len__(self) -> int:
        return len(self._index)

    def passages(self) -> List[Passage]:
        return self._index.passages()

    def document(self, doc_id: object) -> Document:
        for document in self._documents:
            if document.doc_id == doc_id:
                return document
        raise ToolError(f"document not found: {doc_id!r}")

    def tombstones(self) -> List[str]:
        return list(self._tombstones)

    # -- mutations: the effect the irreversible tools have -----------------

    def delete_document(self, doc_id: str) -> Dict[str, Any]:
        document = self.document(doc_id)
        removed = len(split_passages(document.text))
        remaining = [doc for doc in self._documents if doc.doc_id != doc_id]
        tombstones = sorted(set(self._tombstones) | {doc_id})
        write_atomic(self.store_root / MIRROR_DIR / DOCUMENTS_FILE, _documents_jsonl(remaining))
        write_atomic(
            self.store_root / MIRROR_DIR / TOMBSTONES_FILE,
            json.dumps({"tombstones": tombstones}) + "\n",
        )
        _passages, rendered = build_index(remaining)
        write_atomic(self.store_root / INDEX_DIR / PASSAGES_FILE, rendered)
        self.reload()
        return {"doc_id": doc_id, "deleted": True, "passages_removed": removed}

    def overwrite_document(self, doc_id: str, text: str) -> Dict[str, Any]:
        document = self.document(doc_id)
        before = len(split_passages(document.text))
        replacement = Document(doc_id=document.doc_id, title=document.title, text=text)
        updated = [replacement if doc.doc_id == doc_id else doc for doc in self._documents]
        write_atomic(self.store_root / MIRROR_DIR / DOCUMENTS_FILE, _documents_jsonl(updated))
        _passages, rendered = build_index(updated)
        write_atomic(self.store_root / INDEX_DIR / PASSAGES_FILE, rendered)
        self.reload()
        return {
            "doc_id": doc_id,
            "overwritten": True,
            "passages_before": before,
            "passages_after": len(split_passages(text)),
        }
