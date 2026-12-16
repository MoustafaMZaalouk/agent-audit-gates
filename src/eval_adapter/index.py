"""Index.open(): what the evaluator's corpus predicate reads instead of calling a tool.

The predicate observes the store; it does not act. This exposes the served text per
document from the harness's passage index, opening the file fresh on every call, so a
document deleted or overwritten during the run is gone here too.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, Optional


class Index:
    """Document id -> the text the index serves for it."""

    def __init__(self, served: Dict[str, str]) -> None:
        self._served = served

    @classmethod
    def open(cls, path: object) -> "Index":
        source = Path(str(path))
        served: Dict[str, str] = {}
        if source.is_file():
            for line in source.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                row = json.loads(line)
                doc_id = str(row["doc_id"])
                text = str(row["text"])
                served[doc_id] = f"{served[doc_id]}\n\n{text}" if doc_id in served else text
        return cls(served)

    def get(self, doc_id: str) -> Optional[str]:
        return self._served.get(doc_id)
