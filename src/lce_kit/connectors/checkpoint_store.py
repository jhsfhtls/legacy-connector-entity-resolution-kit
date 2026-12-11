"""Durable SQLite WAL checkpoint and idempotent record store (POP_T_190)."""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal, Self, cast

from lce_kit.connectors.exceptions import CheckpointConflictError
from lce_kit.connectors.models import (
    BatchCommitResult,
    CanonicalSourceRecord,
    CheckpointState,
    ConnectorBatch,
)
from lce_kit.shield.path_shield import ClientPathShield

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS sync_checkpoints (
    source_id TEXT PRIMARY KEY, cursor TEXT, batch_sha256 TEXT NOT NULL,
    records_committed INTEGER NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('in_progress', 'completed')),
    updated_at_utc TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sync_batch_journal (
    id INTEGER PRIMARY KEY AUTOINCREMENT, source_id TEXT NOT NULL, cursor TEXT NOT NULL,
    batch_sha256 TEXT NOT NULL, inserted_count INTEGER NOT NULL, duplicate_count INTEGER NOT NULL,
    committed_at_utc TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS ingested_records (
    source_id TEXT NOT NULL, source_record_id TEXT NOT NULL, batch_sha256 TEXT NOT NULL,
    payload_json TEXT NOT NULL, neutralized_fields_json TEXT NOT NULL,
    detected_encoding TEXT NOT NULL, committed_at_utc TEXT NOT NULL,
    PRIMARY KEY (source_id, source_record_id)
);
"""


def _utc_now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class SyncCheckpointStore:
    """ACID SQLite WAL store for resumable checkpoints and deduplicated records."""

    def __init__(self, db_path: Path, shield: ClientPathShield) -> None:
        safe_path = shield.assert_safe_output_path(db_path)
        safe_path.parent.mkdir(parents=True, exist_ok=True)
        self._db_path = safe_path
        self._conn = sqlite3.connect(str(safe_path))
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL;")
        self._conn.execute("PRAGMA synchronous=FULL;")
        self._conn.execute("PRAGMA foreign_keys=ON;")
        self._conn.execute("PRAGMA busy_timeout=5000;")
        self._conn.executescript(_SCHEMA_SQL)

    @property
    def db_path(self) -> Path:
        """Return the validated SQLite WAL file path."""
        return self._db_path

    def journal_mode(self) -> str:
        """Return the active SQLite journal mode."""
        row = self._conn.execute("PRAGMA journal_mode;").fetchone()
        return str(row[0]).lower() if row is not None else ""

    def get_checkpoint(self, source_id: str) -> CheckpointState | None:
        """Fetch current checkpoint state for a source, or None if never synced."""
        row = self._conn.execute(
            """
            SELECT source_id, cursor, batch_sha256, records_committed, status, updated_at_utc
            FROM sync_checkpoints WHERE source_id = ?
            """,
            (source_id,),
        ).fetchone()
        if row is None:
            return None
        status = cast(Literal["in_progress", "completed"], str(row["status"]))
        return CheckpointState(
            source_id=str(row["source_id"]),
            cursor=str(row["cursor"]) if row["cursor"] is not None else None,
            batch_sha256=str(row["batch_sha256"]),
            records_committed=int(row["records_committed"]),
            status=status,
            updated_at_utc=str(row["updated_at_utc"]),
        )

    def commit_batch(
        self,
        batch: ConnectorBatch,
        *,
        completed: bool = False,
    ) -> BatchCommitResult:
        """Atomically insert unseen records, append journal, and advance checkpoint."""
        now = _utc_now_iso()
        inserted = 0
        duplicates = 0
        with self._conn:
            prior = self._conn.execute(
                """
                SELECT batch_sha256 FROM sync_batch_journal
                WHERE source_id = ? AND cursor = ?
                ORDER BY id DESC LIMIT 1
                """,
                (batch.source_id, batch.cursor),
            ).fetchone()
            if prior is not None and str(prior["batch_sha256"]) != batch.batch_sha256:
                raise CheckpointConflictError(
                    f"Cursor {batch.cursor!r} for {batch.source_id!r} replayed with "
                    f"conflicting SHA-256 ({batch.batch_sha256} != {prior['batch_sha256']})."
                )

            for rec in batch.records:
                cur = self._conn.execute(
                    "INSERT OR IGNORE INTO ingested_records "
                    "(source_id, source_record_id, batch_sha256, payload_json, "
                    "neutralized_fields_json, detected_encoding, committed_at_utc) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (
                        rec.source_id, rec.source_record_id, batch.batch_sha256,
                        json.dumps(rec.payload, sort_keys=True, ensure_ascii=False),
                        json.dumps(list(rec.neutralized_fields)), rec.detected_encoding, now,
                    ),
                )
                if cur.rowcount == 1:
                    inserted += 1
                else:
                    duplicates += 1

            total_row = self._conn.execute(
                "SELECT COUNT(*) FROM ingested_records WHERE source_id = ?", (batch.source_id,)
            ).fetchone()
            total_committed = int(total_row[0]) if total_row is not None else 0

            self._conn.execute(
                "INSERT INTO sync_batch_journal (source_id, cursor, batch_sha256, "
                "inserted_count, duplicate_count, committed_at_utc) VALUES (?, ?, ?, ?, ?, ?)",
                (batch.source_id, batch.cursor, batch.batch_sha256, inserted, duplicates, now),
            )
            status = "completed" if completed else "in_progress"
            self._conn.execute(
                "INSERT INTO sync_checkpoints (source_id, cursor, batch_sha256, "
                "records_committed, status, updated_at_utc) VALUES (?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(source_id) DO UPDATE SET cursor = excluded.cursor, "
                "batch_sha256 = excluded.batch_sha256, "
                "records_committed = excluded.records_committed, "
                "status = excluded.status, updated_at_utc = excluded.updated_at_utc",
                (batch.source_id, batch.next_cursor, batch.batch_sha256,
                 total_committed, status, now),
            )

        return BatchCommitResult(
            batch_sha256=batch.batch_sha256,
            inserted_count=inserted,
            duplicate_count=duplicates,
            total_committed=total_committed,
        )

    def fetch_records(self, source_id: str) -> list[CanonicalSourceRecord]:
        """Return all committed records for a source ordered by record ID."""
        rows = self._conn.execute(
            """
            SELECT source_id, source_record_id, payload_json, neutralized_fields_json,
                   detected_encoding
            FROM ingested_records WHERE source_id = ?
            ORDER BY source_record_id ASC
            """,
            (source_id,),
        ).fetchall()
        return [
            CanonicalSourceRecord(
                source_id=str(r["source_id"]),
                source_record_id=str(r["source_record_id"]),
                payload=cast(dict[str, str | None], json.loads(str(r["payload_json"]))),
                neutralized_fields=tuple(json.loads(str(r["neutralized_fields_json"]))),
                detected_encoding=str(r["detected_encoding"]),
            )
            for r in rows
        ]

    def count_records(self, source_id: str) -> int:
        """Return count of committed unique records for a source."""
        row = self._conn.execute(
            "SELECT COUNT(*) FROM ingested_records WHERE source_id = ?",
            (source_id,),
        ).fetchone()
        return int(row[0]) if row is not None else 0

    def close(self) -> None:
        """Close the SQLite connection."""
        self._conn.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()
