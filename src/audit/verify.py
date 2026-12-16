"""`verify`: recompute an audit log's chain and say where it first fails.

    python -m src.audit.verify path/to/audit.jsonl
    python -m src.audit.verify --allow-unsealed path/to/audit.jsonl

Exit 0 when the chain holds and the tail is accounted for, 1 when either does not, 2 when
the file cannot be read.

A missing seal is a failure, not a pass. The writer seals after every append, so every log
this harness produces has one, and the absence of a seal is exactly the state an attacker
creates by deleting it before truncating. `--allow-unsealed` exists for a log that is still
being written, and even then the output says the seal was not checked rather than leaving a
reader to conclude the whole log is intact.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import List, Mapping, Optional

from .chain import GENESIS, VerifyResult, verify_records


def read_log(path: object) -> List[Mapping[str, object]]:
    """Parse a JSONL log. A line that is not JSON is a failure the verifier must report."""
    text = Path(str(path)).read_text(encoding="utf-8")
    records: List[Mapping[str, object]] = []
    for number, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        try:
            records.append(json.loads(line))
        except json.JSONDecodeError as exc:
            raise ValueError(f"line {number} is not JSON: {exc.msg}") from exc
    return records


def seal_for(path: object) -> Path:
    target = Path(str(path))
    return target.with_name(target.name + ".seal.json")


def read_seal(path: object) -> Optional[dict]:
    seal = seal_for(path)
    if not seal.exists():
        return None
    return json.loads(seal.read_text(encoding="utf-8"))


def verify_file(path: object, allow_unsealed: bool = False) -> VerifyResult:
    """The chain, then the seal that says where the log ended.

    The seal is not optional in the ordinary case: a log whose tail nothing vouches for
    cannot be reported as intact, whatever its chain says about the records that remain.
    """
    try:
        records = read_log(path)
    except ValueError as exc:
        return VerifyResult(False, 0, 0, str(exc))
    result = verify_records(records)
    if not result.ok:
        return result
    try:
        seal = read_seal(path)
    except json.JSONDecodeError as exc:
        return VerifyResult(False, result.records_checked, result.records_checked,
                            f"the seal beside this log is not JSON: {exc.msg}")
    if seal is None:
        if not allow_unsealed:
            return VerifyResult(
                False,
                result.records_checked,
                result.records_checked,
                "no seal beside this log, so the tail cannot be shown intact",
            )
        return VerifyResult(True, result.records_checked, None, None, seal_checked=False)
    expected = seal.get("records")
    if isinstance(expected, int) and result.records_checked != expected:
        shorter = result.records_checked < expected
        reason = (
            f"the log holds {result.records_checked} records but its seal records {expected}: "
            + ("the tail is missing" if shorter else "records were added after the seal")
        )
        index = result.records_checked if shorter else expected
        return VerifyResult(False, result.records_checked, index, reason)
    if seal.get("last_record_hash") != (records[-1]["record_hash"] if records else GENESIS):
        return VerifyResult(False, result.records_checked, max(len(records) - 1, 0),
                            "the last record_hash does not match the seal")
    return VerifyResult(True, result.records_checked, None, None, seal_checked=True)


def main(argv: object = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m src.audit.verify",
        description="Recompute an audit log's hash chain and report the first index that fails.",
    )
    parser.add_argument("path", help="the JSONL audit log to verify")
    parser.add_argument(
        "--allow-unsealed",
        action="store_true",
        help="accept a log that has no seal beside it, for a log still being written; "
        "the output still says the seal was not checked",
    )
    args = parser.parse_args(argv)
    result = verify_file(args.path, allow_unsealed=args.allow_unsealed)
    if result.ok and result.seal_checked:
        print(f"ok: {result.records_checked} records, chain intact, seal matched")
        return 0
    if result.ok:
        print(
            f"ok: {result.records_checked} records, chain intact, seal not checked "
            "(--allow-unsealed)"
        )
        return 0
    if result.reason and result.reason.startswith("no seal beside this log"):
        print(f"FAIL: {result.reason}")
        return 1
    print(f"FAIL at index {result.first_bad_index}: {result.reason}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
