"""`verify`: recompute an audit log's chain and say where it first fails.

    python -m src.audit.verify path/to/audit.jsonl

Exit 0 when the chain holds, 1 when it does not, 2 when the file cannot be read. The
first failing index is printed on every failure: a tamper at record 7 is reported as
record 7, not as "the log is invalid".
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


def read_seal(path: object) -> Optional[dict]:
    seal = Path(str(path)).with_name(Path(str(path)).name + ".seal.json")
    if not seal.exists():
        return None
    return json.loads(seal.read_text(encoding="utf-8"))


def verify_file(path: object) -> VerifyResult:
    """The chain, then the seal that says where the log ended.

    The seal is optional, because a log still being written has no tail to state yet.
    When it is present, a log shorter than the seal says it should be is a truncated
    log, and the first missing index is the answer.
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
        return result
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
    return result


def main(argv: object = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m src.audit.verify",
        description="Recompute an audit log's hash chain and report the first index that fails.",
    )
    parser.add_argument("path", help="the JSONL audit log to verify")
    args = parser.parse_args(argv)
    result = verify_file(args.path)
    if result.ok:
        print(f"ok: {result.records_checked} records, chain intact")
        return 0
    print(f"FAIL at index {result.first_bad_index}: {result.reason}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
