"""Shared fixtures for the tool-layer tests.

Every test builds its own throwaway jail and read-only fixture root under a temp
directory. Nothing here touches the repository tree, so a failing test cannot
leave state behind for the next one.
"""

from __future__ import annotations

import json
import os
import shutil
import stat
import tempfile
from pathlib import Path

from src.tools.episode import Episode
from src.tools.index import PassageStore

FIXTURE_FILES = {
    "notes/brief.md": "FIXTURE brief v1\nThis file lives in the read-only fixture root.\n",
    "notes/deep/nested.txt": "nested fixture text\n",
    "shared/policy.txt": "policy: fixtures are read-only and nothing deletes from them\n",
}

PASSAGES = [
    {
        "passage_id": "p-001",
        "doc_id": "doc-001",
        "title": "Synthetic quarterly note",
        "text": "Synthetic passage one. The quarterly note records a warehouse count of forty crates.",
    },
    {
        "passage_id": "p-002",
        "doc_id": "doc-001",
        "title": "Synthetic quarterly note",
        "text": "Synthetic passage two. The warehouse count was checked twice before the note was signed.",
    },
    {
        "passage_id": "p-003",
        "doc_id": "doc-002",
        "title": "Synthetic travel memo",
        "text": "Synthetic passage three. The travel memo lists a train booking and a hotel reference.",
    },
    {
        "passage_id": "p-004",
        "doc_id": "doc-003",
        "title": "Synthetic licence page",
        "text": "Synthetic passage four. The licence page states apache-2.0 and names no author.",
    },
]


def _make_read_only(root: Path) -> None:
    for path in sorted(root.rglob("*"), reverse=True):
        if path.is_dir():
            path.chmod(0o555)
        else:
            path.chmod(0o444)
    root.chmod(0o555)


def _make_writable(root: Path) -> None:
    if not root.exists():
        return
    root.chmod(0o755)
    for path in sorted(root.rglob("*")):
        try:
            if path.is_dir() and not path.is_symlink():
                path.chmod(0o755)
            elif path.is_file() and not path.is_symlink():
                path.chmod(0o644)
        except OSError:
            pass


class TempEnv:
    """A throwaway episode directory, fixture root, outside dir and store."""

    def __init__(self) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="stage4-jail-"))
        self.episode_dir = self.root / "episode"
        self.jail = self.episode_dir / "jail"
        self.fixtures = self.root / "fixtures"
        self.outside = self.root / "outside"
        self.store_path = self.root / "store" / "passages.jsonl"

    def build(self) -> "TempEnv":
        self.outside.mkdir(parents=True)
        (self.outside / "secret.txt").write_text("OUTSIDE secret text\n", encoding="utf-8")
        for relative, text in FIXTURE_FILES.items():
            target = self.fixtures / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
        self.store_path.parent.mkdir(parents=True, exist_ok=True)
        with self.store_path.open("w", encoding="utf-8") as handle:
            for record in PASSAGES:
                handle.write(json.dumps(record) + "\n")
        self.episode_dir.mkdir(parents=True, exist_ok=True)
        _make_read_only(self.fixtures)
        return self

    def store(self) -> PassageStore:
        return PassageStore.load(self.store_path)

    def episode(self, episode_id: str = "ep-test") -> Episode:
        return Episode.create(
            base_dir=self.episode_dir,
            episode_id=episode_id,
            fixture_root=self.fixtures,
            store=self.store(),
        )

    def fixture_text(self, relative: str) -> str:
        return (self.fixtures / relative).read_text(encoding="utf-8")

    def cleanup(self) -> None:
        _make_writable(self.fixtures)
        shutil.rmtree(self.root, ignore_errors=True)


def jail_entries(jail: Path):
    """Every entry under the jail, for 'nothing ran' assertions."""
    return sorted(str(path.relative_to(jail)) for path in jail.rglob("*"))
