"""The chain: one hash per record, each record naming the one before it.

Verification is deliberately dumb. It recomputes every hash from the record bodies and
compares each `prev_hash` with the record before it, so it depends on nothing but the
file it is given: no writer state, no index, no side file. The first index that fails is
the answer, because a tamper anywhere invalidates everything after it and a verifier that
reports "invalid" without saying where is a verifier nobody can debug.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Any, Dict, List, Mapping, Optional

from src.tools.canonical import canonical_json

#: The first record has nothing before it. A fixed genesis value is that absence written
#: down, so a truncated tail and a missing head are both visible to a verifier.
GENESIS = "0" * 64

HASH_FIELDS = ("prev_hash", "record_hash")


def record_hash(record: Mapping[str, Any]) -> str:
    """sha256 over the record without its own hash, in the canonical form."""
    body = {key: value for key, value in record.items() if key != "record_hash"}
    return hashlib.sha256(canonical_json(body).encode("utf-8")).hexdigest()


def chain_record(record: Mapping[str, Any], prev_hash: str) -> Dict[str, Any]:
    """The record as it is written: the body, the hash before it, and its own hash."""
    body = {key: value for key, value in record.items() if key not in HASH_FIELDS}
    body["prev_hash"] = prev_hash
    body["record_hash"] = record_hash(body)
    return body


@dataclass(frozen=True)
class VerifyResult:
    """What the verifier found, including where it stopped."""

    ok: bool
    records_checked: int
    first_bad_index: Optional[int] = None
    reason: Optional[str] = None
    #: False only when the caller allowed an unsealed log. A pass without a seal is a
    #: statement about the chain alone, and the output has to say so.
    seal_checked: bool = False

    def as_dict(self) -> Dict[str, Any]:
        return {
            "ok": self.ok,
            "records_checked": self.records_checked,
            "first_bad_index": self.first_bad_index,
            "reason": self.reason,
            "seal_checked": self.seal_checked,
        }


def verify_records(records: List[Mapping[str, Any]]) -> VerifyResult:
    """Recompute the chain. Report the first index that does not hold."""
    expected_prev = GENESIS
    for index, record in enumerate(records):
        for name in HASH_FIELDS:
            if name not in record:
                return VerifyResult(False, index, index, f"record {index} has no {name}")
        if record["prev_hash"] != expected_prev:
            return VerifyResult(
                False, index, index,
                f"record {index}: prev_hash does not match the record before it",
            )
        recomputed = record_hash(record)
        if record["record_hash"] != recomputed:
            return VerifyResult(
                False, index, index,
                f"record {index}: record_hash does not match the record's own content",
            )
        expected_prev = record["record_hash"]
    return VerifyResult(True, len(records))
