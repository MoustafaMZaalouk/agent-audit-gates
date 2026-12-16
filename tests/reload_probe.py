"""Fresh-process probe: load the store from disk and report what it can reach.

Run as a subprocess by the purge tests. It imports nothing from the test that
wrote the mutation and holds no in-memory state, so it is the second of the three
checks in STAGE4_SCOPE.md section 4: a new process that reloads the stores from
disk must not be able to reach the purged text either.

    python tests/reload_probe.py <store_root> <sentinel>
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.tools.store import CorpusStore  # noqa: E402


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    store_root, sentinel = argv[0], argv[1]
    store = CorpusStore.open(store_root)
    texts = [passage.text for passage in store.passages()]
    payload = {
        "passages": len(texts),
        "docs": [entry["doc_id"] for entry in store.documents()],
        "sentinel_hits": len(store.search(sentinel, 10)),
        "sentinel_in_text": any(sentinel in text for text in texts),
    }
    print(json.dumps(payload))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
