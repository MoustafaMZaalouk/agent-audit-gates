"""The audit log: an append-only JSONL writer with a hash chain, and a verifier.

STAGE4_SCOPE.md section 6 fixes the record shape and the chain:

    record_hash = sha256(canonical_json(record_without_record_hash))
    prev_hash   = the previous record's record_hash; the first record uses a fixed genesis

The canonical form is `src.tools.canonical.canonical_json`, the same one the tool layer
hashes `args_sha256` with. There is one canonical form in this tree, not two.
"""

from .chain import GENESIS, HASH_FIELDS, VerifyResult, chain_record, record_hash, verify_records
from .writer import AuditLogExists, AuditWriter
from .verify import verify_file

__all__ = [
    "GENESIS",
    "HASH_FIELDS",
    "AuditLogExists",
    "AuditWriter",
    "VerifyResult",
    "chain_record",
    "record_hash",
    "verify_file",
    "verify_records",
]
