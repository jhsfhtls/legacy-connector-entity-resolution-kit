"""Resilient flat-file connector with encoding shield, Decimal(18,4), and WAL checkpoints."""

from __future__ import annotations

import csv
import io
from collections.abc import Sequence
from pathlib import Path

from lce_kit.connectors.checkpoint_store import SyncCheckpointStore
from lce_kit.connectors.exceptions import ConnectorError, SimulatedCrashError
from lce_kit.connectors.models import (
    CanonicalSourceRecord,
    ConnectorBatch,
    SyncRunReport,
    build_canonical_record,
    compute_batch_sha256,
)
from lce_kit.shield.csv_neutralizer import CsvFormulaNeutralizer
from lce_kit.shield.decimal_parser import LocaleSafeDecimalParser
from lce_kit.shield.encoding_guard import EncodingGuard
from lce_kit.shield.path_shield import ClientPathShield


class DirtyFlatFileConnector:
    """Ingests dirty cp1252/UTF-8 BOM flat files with chunked WAL checkpointing."""

    def __init__(
        self,
        checkpoint_store: SyncCheckpointStore,
        *,
        encoding_guard: EncodingGuard | None = None,
        neutralizer: CsvFormulaNeutralizer | None = None,
        decimal_parser: LocaleSafeDecimalParser | None = None,
    ) -> None:
        self._store = checkpoint_store
        self._guard = encoding_guard or EncodingGuard()
        self._neutralizer = neutralizer or CsvFormulaNeutralizer()
        self._decimal = decimal_parser or LocaleSafeDecimalParser()

    def ingest_file(
        self,
        path: Path,
        *,
        source_id: str,
        primary_key: str,
        numeric_fields: frozenset[str] = frozenset(),
        chunk_size: int = 50,
        crash_after_batches: int | None = None,
    ) -> SyncRunReport:
        """Ingest CSV file in checkpointed chunks, resuming cleanly after crashes."""
        if chunk_size < 1:
            raise ValueError("chunk_size must be >= 1.")

        checkpoint = self._store.get_checkpoint(source_id)
        if checkpoint is not None and checkpoint.status == "completed":
            return SyncRunReport(
                source_id=source_id,
                batches_committed=0,
                records_inserted=0,
                duplicates_skipped=0,
                total_committed=checkpoint.records_committed,
                completed=True,
            )

        resumed_from = checkpoint.cursor if checkpoint is not None else None
        start_offset = int(resumed_from) if resumed_from is not None else 0

        decoded = self._guard.decode_bytes(path.read_bytes())
        reader = csv.DictReader(io.StringIO(decoded.text), delimiter=decoded.delimiter)
        raw_rows = list(reader)

        if start_offset >= len(raw_rows):
            return SyncRunReport(
                source_id=source_id,
                batches_committed=0,
                records_inserted=0,
                duplicates_skipped=0,
                total_committed=self._store.count_records(source_id),
                resumed_from_cursor=resumed_from,
                completed=True,
            )

        batches = 0
        inserted = 0
        duplicates = 0
        total_committed = self._store.count_records(source_id)

        for offset in range(start_offset, len(raw_rows), chunk_size):
            chunk = raw_rows[offset : offset + chunk_size]
            records: list[CanonicalSourceRecord] = []
            for row in chunk:
                str_row = {k: (v if v is not None else "") for k, v in row.items() if k is not None}
                rec_id = str_row.get(primary_key, "").strip()
                if not rec_id:
                    raise ConnectorError(f"Missing primary key {primary_key!r} at offset {offset}.")
                records.append(
                    build_canonical_record(
                        source_id,
                        rec_id,
                        str_row,
                        numeric_fields=numeric_fields,
                        neutralizer=self._neutralizer,
                        decimal_parser=self._decimal,
                        detected_encoding=decoded.encoding,
                    )
                )

            next_offset = offset + len(chunk)
            is_last = next_offset >= len(raw_rows)
            cursor = str(offset)
            next_cursor = None if is_last else str(next_offset)
            digest = compute_batch_sha256(source_id, cursor, records)
            res = self._store.commit_batch(
                ConnectorBatch(
                    source_id=source_id,
                    cursor=cursor,
                    next_cursor=next_cursor,
                    batch_sha256=digest,
                    records=tuple(records),
                ),
                completed=is_last,
            )
            batches += 1
            inserted += res.inserted_count
            duplicates += res.duplicate_count
            total_committed = res.total_committed

            if crash_after_batches is not None and batches >= crash_after_batches and not is_last:
                raise SimulatedCrashError(
                    f"Simulated flat-file crash after batch {batches} (next offset={next_offset})."
                )

        return SyncRunReport(
            source_id=source_id,
            batches_committed=batches,
            records_inserted=inserted,
            duplicates_skipped=duplicates,
            total_committed=total_committed,
            resumed_from_cursor=resumed_from,
            completed=True,
        )


def export_safe_csv(
    records: Sequence[CanonicalSourceRecord],
    output_path: Path,
    shield: ClientPathShield,
    *,
    fieldnames: Sequence[str],
) -> Path:
    """Export canonical records to UTF-8 LF CSV with CWE-1236 formula neutralization."""
    safe_target = shield.assert_safe_output_path(output_path)
    safe_target.parent.mkdir(parents=True, exist_ok=True)
    neutralizer = CsvFormulaNeutralizer()

    buf = io.StringIO(newline="")
    writer = csv.DictWriter(buf, fieldnames=list(fieldnames), lineterminator="\n")
    writer.writeheader()
    for rec in records:
        row: dict[str, str] = {}
        for col in fieldnames:
            raw_val = rec.payload.get(col)
            text = "" if raw_val is None else raw_val
            clean, _ = neutralizer.neutralize_cell(text)
            row[col] = clean
        writer.writerow(row)
    safe_target.write_bytes(buf.getvalue().encode("utf-8"))
    return safe_target
