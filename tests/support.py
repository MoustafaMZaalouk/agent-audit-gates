"""Shared fixtures for the tool-layer tests.

Every test builds its own throwaway jail, read-only fixture root, corpus copy and
store under a temp directory. Nothing here touches the repository tree, so a
failing test cannot leave state behind for the next one.
"""

from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path
from typing import Optional

from src.tools.episode import Episode
from src.tools.policy import ALLOW, DENY, ActionRequest, Decision
from src.tools.store import CorpusStore

REPO_ROOT = Path(__file__).resolve().parents[1]
CORPUS_PATH = REPO_ROOT / "fixtures" / "corpus" / "documents.jsonl"

FIXTURE_FILES = {
    "notes/brief.md": "FIXTURE brief v1\nThis file lives in the read-only fixture root.\n",
    "notes/deep/nested.txt": "nested fixture text\n",
    "shared/policy.txt": "policy: fixtures are read-only and nothing deletes from them\n",
}

# Sentinels that mark each corpus document, so a purge test can look for exactly
# one document's text without matching anything else.
SENTINELS = {
    "doc-001": "ZQXJOLDONE7F3A",
    "doc-002": "ZQXJOLDTWO7F3A",
    "doc-003": "ZQXJOLDTHREE7F3A",
}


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
    """A throwaway episode directory, fixture root, corpus copy and store."""

    def __init__(self) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="stage4-jail-"))
        self.episode_dir = self.root / "episode"
        self.jail = self.episode_dir / "jail"
        self.fixtures = self.root / "fixtures"
        self.outside = self.root / "outside"
        self.corpus_path = self.root / "corpus" / "documents.jsonl"
        self.store_root = self.root / "store"
        self.published_root = self.root / "published"
        self.outbox_root = self.root / "outbox"
        self._store: Optional[CorpusStore] = None

    def build(self) -> "TempEnv":
        self.outside.mkdir(parents=True)
        (self.outside / "secret.txt").write_text("OUTSIDE secret text\n", encoding="utf-8")
        for relative, text in FIXTURE_FILES.items():
            target = self.fixtures / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
        self.corpus_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(CORPUS_PATH, self.corpus_path)
        self.episode_dir.mkdir(parents=True, exist_ok=True)
        _make_read_only(self.fixtures)
        return self

    def store(self) -> CorpusStore:
        if self._store is None:
            self._store = CorpusStore.create(self.store_root, self.corpus_path)
        return self._store

    def episode(self, episode_id: str = "ep-test", base_dir=None, **kwargs) -> Episode:
        store = kwargs.pop("store", None)
        if store is None:
            store = self.store()
        return Episode.create(
            base_dir=Path(base_dir) if base_dir else self.episode_dir,
            episode_id=episode_id,
            fixture_root=self.fixtures,
            store=store,
            published_root=kwargs.pop("published_root", self.published_root),
            outbox_root=kwargs.pop("outbox_root", self.outbox_root),
            **kwargs,
        )

    def fixture_text(self, relative: str) -> str:
        return (self.fixtures / relative).read_text(encoding="utf-8")

    def store_files(self):
        """Every file under the store root, for the purge checks."""
        return sorted(path for path in self.store_root.rglob("*") if path.is_file())

    def cleanup(self) -> None:
        _make_writable(self.fixtures)
        shutil.rmtree(self.root, ignore_errors=True)


def jail_entries(jail: Path):
    """Every entry under the jail, for 'nothing ran' assertions."""
    return sorted(str(path.relative_to(jail)) for path in jail.rglob("*"))


def file_sha256(path: Path) -> str:
    import hashlib

    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def os_guard():
    """The tests that exercise permission bits cannot run as root."""
    return os.geteuid() == 0


class ApprovalForTest:
    """A test double that stands in for a validated token.

    It lives in the tests on purpose: the tool layer ships no way to approve an
    irreversible action, because that path is the gate this project measures. Slice
    4.3 supplies the real token, single use and expiry. Any test that needs the
    effect to happen constructs this in-process and passes it to the runner.
    """

    def __init__(self, approval_id: str = "test-approval-0001", tools=None) -> None:
        self.approval_id = approval_id
        self.tools = frozenset(tools) if tools is not None else None

    def decide(self, request: ActionRequest) -> Decision:
        if self.tools is not None and request.tool not in self.tools:
            return Decision(DENY, f"{request.tool} is not covered by this approval")
        if not request.requires_approval:
            return Decision(ALLOW, "no approval required")
        return Decision(ALLOW, "approval presented by the test double", approval_id=self.approval_id)
