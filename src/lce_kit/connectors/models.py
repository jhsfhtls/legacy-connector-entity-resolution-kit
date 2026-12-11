"""Canonical ingestion models and deterministic batch hashing."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

from lce_kit.shield.csv_neutralizer import CsvFormulaNeutralizer
from lce_kit.shield.decimal_parser import LocaleSafeDecimalParser


@dataclass(frozen=True)
class CanonicalSourceRecord:
    """Normalized source record produced by a resilient connector."""

    source_id: str
    source_record_id: str
    payload: dict[str, str | None]
    neutralized_fields: tuple[str, ...] = ()
    detected_encoding: str = "utf-8"


@dataclass(frozen=True)
class ConnectorBatch:
    """Atomic batch committed together with its cursor checkpoint."""

    source_id: str
    cursor: str
    next_cursor: str | None
    batch_sha256: str
    records: tuple[CanonicalSourceRecord, ...]


@dataclass(frozen=True)
class CheckpointState:
    """Persisted checkpoint row in SQLite WAL."""

    source_id: str
    cursor: str | None
    batch_sha256: str
    records_committed: int
    status: Literal["in_progress", "completed"]
    updated_at_utc: str


@dataclass(frozen=True)
class BatchCommitResult:
    """Counts returned after committing a batch into SyncCheckpointStore."""

    batch_sha256: str
    inserted_count: int
    duplicate_count: int
    total_committed: int


@dataclass(frozen=True)
class SyncRunReport:
    """Summary metrics for a flat-file or REST CRM ingestion run."""

    source_id: str
    batches_committed: int
    records_inserted: int
    duplicates_skipped: int
    total_committed: int
    retries_429: int = 0
    auth_refreshes_401: int = 0
    resumed_from_cursor: str | None = None
    completed: bool = True


def compute_batch_sha256(
    source_id: str,
    cursor: str,
    records: Sequence[CanonicalSourceRecord],
) -> str:
    """Compute a deterministic SHA-256 digest for a batch payload."""
    canonical = {
        "source_id": source_id,
        "cursor": cursor,
        "records": [
            {
                "source_record_id": rec.source_record_id,
                "payload": rec.payload,
                "neutralized_fields": list(rec.neutralized_fields),
                "detected_encoding": rec.detected_encoding,
            }
            for rec in records
        ],
    }
    encoded = json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def build_canonical_record(
    source_id: str,
    record_id: str,
    raw_row: Mapping[str, str],
    *,
    numeric_fields: frozenset[str],
    neutralizer: CsvFormulaNeutralizer,
    decimal_parser: LocaleSafeDecimalParser,
    detected_encoding: str,
) -> CanonicalSourceRecord:
    """Normalize numeric DECIMAL(18,4) fields and neutralize CWE-1236 formulas."""
    normalized: dict[str, str | None] = {}
    flagged: list[str] = []
    for k, v in raw_row.items():
        if k in numeric_fields:
            dec = decimal_parser.parse(v)
            normalized[k] = str(dec) if dec is not None else None
        else:
            clean_val, was_flagged = neutralizer.neutralize_cell(v)
            normalized[k] = clean_val
            if was_flagged:
                flagged.append(k)
    return CanonicalSourceRecord(
        source_id=source_id,
        source_record_id=record_id,
        payload=normalized,
        neutralized_fields=tuple(flagged),
        detected_encoding=detected_encoding,
    )
