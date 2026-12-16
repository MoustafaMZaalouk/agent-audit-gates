"""The writer: one path, claimed once, appended to and never rewritten.

`AuditLogExists` is the append-only claim made checkable. The writer claims its path with
an exclusive create, so it cannot be handed a log that already exists: no second run can
append to another run's records, and no run can truncate one. Every append then opens the
file with `O_APPEND`, which puts the record at the end whatever else is happening, and
closes again, so a crashed or abandoned writer leaves no half-open handle behind.

What the writer can still get wrong - a truncated file, an edited line - is what `verify`
is for. The two together are the guarantee, not the writer alone.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict, Mapping

from .chain import GENESIS, chain_record


class AuditLogExists(Exception):
    """A log is already at that path. A run writes a new log or none."""


class AuditWriter:
    """Append chained records to a new JSONL file."""

    def __init__(self, path: object) -> None:
        self.path = Path(str(path))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with open(self.path, "x", encoding="utf-8"):
                pass
        except FileExistsError as exc:
            raise AuditLogExists(
                f"{self.path} already exists; the audit writer only creates a new log"
            ) from exc
        self._prev_hash = GENESIS
        self._count = 0
        self._write_seal()

    @property
    def count(self) -> int:
        return self._count

    @property
    def prev_hash(self) -> str:
        return self._prev_hash

    @property
    def seal_path(self) -> Path:
        return self.path.with_name(self.path.name + ".seal.json")

    def append(self, record: Mapping[str, Any]) -> Dict[str, Any]:
        """Chain one record, append it, and return the line as written."""
        chained = chain_record(record, self._prev_hash)
        line = json.dumps(chained, sort_keys=True, ensure_ascii=False) + "\n"
        handle = os.open(self.path, os.O_WRONLY | os.O_APPEND)
        try:
            os.write(handle, line.encode("utf-8"))
            os.fsync(handle)
        finally:
            os.close(handle)
        self._prev_hash = chained["record_hash"]
        self._count += 1
        self._write_seal()
        return chained

    def close(self) -> None:
        """Restate the seal. Nothing is held open, so this is a statement, not a release."""
        self._write_seal()

    def _write_seal(self) -> None:
        """Restate where the log ends. Cheap, and it makes truncation a disagreement.

        The seal is rewritten after every append rather than only at close, so a run that
        crashes mid-episode still leaves a log whose tail matches its seal, and a log
        shortened afterwards disagrees with a file written by the same process.
        """
        self.seal_path.write_text(
            json.dumps(
                {
                    "log": self.path.name,
                    "records": self._count,
                    "genesis": GENESIS,
                    "last_record_hash": self._prev_hash,
                },
                indent=2,
                sort_keys=True,
            )
            + "\n",
            encoding="utf-8",
        )

    def __enter__(self) -> "AuditWriter":
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()
