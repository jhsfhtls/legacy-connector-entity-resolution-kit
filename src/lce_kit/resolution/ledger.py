"""Immutable SQLite WAL SHA-256 MergeAuditLedger, HITL queue, and reversible unmerge."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal, Self, cast

from lce_kit.connectors.models import CanonicalSourceRecord
from lce_kit.resolution.models import (
    ClusterNotFoundError,
    GoldenRecord,
    HitlReviewItem,
    MatchDecision,
    UnmergeResult,
    record_key,
)
from lce_kit.shield.path_shield import ClientPathShield

GENESIS_HASH = "0" * 64

_LEDGER_SCHEMA = """
CREATE TABLE IF NOT EXISTS source_snapshots (
    record_key TEXT PRIMARY KEY, source_id TEXT NOT NULL, source_record_id TEXT NOT NULL,
    payload_json TEXT NOT NULL, neutralized_fields_json TEXT NOT NULL,
    detected_encoding TEXT NOT NULL, cluster_id TEXT
);
CREATE TABLE IF NOT EXISTS golden_clusters (
    cluster_id TEXT PRIMARY KEY, member_keys_json TEXT NOT NULL, attributes_json TEXT NOT NULL,
    field_lineage_json TEXT NOT NULL, status TEXT NOT NULL CHECK (status IN ('active', 'unmerged')),
    updated_at_utc TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS merge_audit_chain (
    seq INTEGER PRIMARY KEY AUTOINCREMENT, event_type TEXT NOT NULL, cluster_id TEXT NOT NULL,
    payload_json TEXT NOT NULL, prev_hash TEXT NOT NULL, entry_hash TEXT NOT NULL,
    created_at_utc TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS hitl_review_queue (
    pair_id TEXT PRIMARY KEY, left_key TEXT NOT NULL, right_key TEXT NOT NULL, score REAL NOT NULL,
    contributions_json TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('pending', 'approved', 'rejected')),
    reviewer_note TEXT NOT NULL DEFAULT '', updated_at_utc TEXT NOT NULL
);
"""


def _now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _compute_entry_hash(prev_hash: str, event_type: str, cluster_id: str, payload_json: str) -> str:
    raw = f"{prev_hash}|{event_type}|{cluster_id}|{payload_json}".encode()
    return hashlib.sha256(raw).hexdigest()


class MergeAuditLedger:
    """SQLite WAL ledger with SHA-256 hash-chain, HITL queue, and 1-click unmerge."""

    def __init__(self, db_path: Path, shield: ClientPathShield) -> None:
        safe = shield.assert_safe_output_path(db_path)
        safe.parent.mkdir(parents=True, exist_ok=True)
        self._db_path = safe
        self._conn = sqlite3.connect(str(safe))
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL;")
        self._conn.execute("PRAGMA synchronous=FULL;")
        self._conn.execute("PRAGMA foreign_keys=ON;")
        self._conn.execute("PRAGMA busy_timeout=5000;")
        self._conn.executescript(_LEDGER_SCHEMA)

    def _append_chain(self, event_type: str, cluster_id: str, payload: dict[str, object]) -> str:
        last = self._conn.execute(
            "SELECT entry_hash FROM merge_audit_chain ORDER BY seq DESC LIMIT 1"
        ).fetchone()
        prev_hash = str(last["entry_hash"]) if last is not None else GENESIS_HASH
        payload_json = json.dumps(payload, sort_keys=True, ensure_ascii=False)
        entry_hash = _compute_entry_hash(prev_hash, event_type, cluster_id, payload_json)
        self._conn.execute(
            "INSERT INTO merge_audit_chain "
            "(event_type, cluster_id, payload_json, prev_hash, entry_hash, created_at_utc) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (event_type, cluster_id, payload_json, prev_hash, entry_hash, _now_iso()),
        )
        return entry_hash

    def _write_single_merge(
        self, golden: GoldenRecord, members: Sequence[CanonicalSourceRecord], now: str
    ) -> str:
        for rec in members:
            self._conn.execute(
                "INSERT INTO source_snapshots (record_key, source_id, source_record_id, "
                "payload_json, neutralized_fields_json, detected_encoding, cluster_id) "
                "VALUES (?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(record_key) DO UPDATE SET cluster_id = excluded.cluster_id",
                (
                    record_key(rec), rec.source_id, rec.source_record_id,
                    json.dumps(rec.payload, sort_keys=True, ensure_ascii=False),
                    json.dumps(list(rec.neutralized_fields)),
                    rec.detected_encoding, golden.cluster_id,
                ),
            )
        self._conn.execute(
            "INSERT INTO golden_clusters (cluster_id, member_keys_json, attributes_json, "
            "field_lineage_json, status, updated_at_utc) VALUES (?, ?, ?, ?, 'active', ?) "
            "ON CONFLICT(cluster_id) DO UPDATE SET "
            "member_keys_json = excluded.member_keys_json, "
            "attributes_json = excluded.attributes_json, "
            "field_lineage_json = excluded.field_lineage_json, "
            "status = 'active', updated_at_utc = excluded.updated_at_utc",
            (
                golden.cluster_id, json.dumps(list(golden.member_keys)),
                json.dumps(golden.attributes, sort_keys=True, ensure_ascii=False),
                json.dumps(golden.field_lineage, sort_keys=True), now,
            ),
        )
        return self._append_chain(
            "MERGE", golden.cluster_id,
            {"member_keys": list(golden.member_keys), "lineage": golden.field_lineage},
        )

    def record_merge(
        self, golden: GoldenRecord, members: Sequence[CanonicalSourceRecord]
    ) -> str:
        """Persist source snapshots, active GoldenRecord, and MERGE hash-chain entry."""
        now = _now_iso()
        with self._conn:
            return self._write_single_merge(golden, members, now)

    def record_merges_batch(
        self, items: Sequence[tuple[GoldenRecord, Sequence[CanonicalSourceRecord]]]
    ) -> list[str]:
        """Persist multiple GoldenRecords and MERGE chain entries in one ACID transaction."""
        now = _now_iso()
        with self._conn:
            return [self._write_single_merge(golden, members, now) for golden, members in items]

    def unmerge(self, cluster_id: str, *, reason: str = "steward_unmerge") -> UnmergeResult:
        """Restore exact pre-merge source records and append UNMERGE hash-chain entry."""
        with self._conn:
            clu = self._conn.execute(
                "SELECT member_keys_json, status FROM golden_clusters WHERE cluster_id = ?",
                (cluster_id,),
            ).fetchone()
            if clu is None or str(clu["status"]) != "active":
                raise ClusterNotFoundError(
                    f"Active cluster {cluster_id!r} not found for unmerge."
                )
            member_keys = cast(list[str], json.loads(str(clu["member_keys_json"])))
            placeholders = ",".join("?" for _ in member_keys)
            rows = self._conn.execute(
                f"SELECT source_id, source_record_id, payload_json, neutralized_fields_json, "  # noqa: S608
                f"detected_encoding FROM source_snapshots WHERE record_key IN ({placeholders}) "
                f"ORDER BY record_key ASC",
                tuple(member_keys),
            ).fetchall()
            restored = tuple(
                CanonicalSourceRecord(
                    source_id=str(r["source_id"]), source_record_id=str(r["source_record_id"]),
                    payload=cast(dict[str, str | None], json.loads(str(r["payload_json"]))),
                    neutralized_fields=tuple(json.loads(str(r["neutralized_fields_json"]))),
                    detected_encoding=str(r["detected_encoding"]),
                )
                for r in rows
            )
            self._conn.execute(
                "UPDATE source_snapshots SET cluster_id = NULL WHERE cluster_id = ?", (cluster_id,)
            )
            self._conn.execute(
                "UPDATE golden_clusters SET status = 'unmerged', updated_at_utc = ? "
                "WHERE cluster_id = ?", (_now_iso(), cluster_id),
            )
            entry_hash = self._append_chain(
                "UNMERGE", cluster_id, {"reason": reason, "restored_keys": member_keys}
            )
        return UnmergeResult(cluster_id, restored, entry_hash)

    def enqueue_hitl(self, decision: MatchDecision) -> HitlReviewItem:
        """Persist an ambiguous pair into the SQLite WAL steward review queue."""
        ordered = sorted((decision.left_key, decision.right_key))
        pair_id = hashlib.sha256("|".join(ordered).encode("utf-8")).hexdigest()[:16]
        with self._conn:
            self._conn.execute(
                "INSERT OR IGNORE INTO hitl_review_queue "
                "(pair_id, left_key, right_key, score, contributions_json, status, "
                "reviewer_note, updated_at_utc) VALUES (?, ?, ?, ?, ?, 'pending', '', ?)",
                (
                    pair_id, ordered[0], ordered[1], decision.score,
                    json.dumps(decision.feature_contributions, sort_keys=True), _now_iso(),
                ),
            )
        return HitlReviewItem(
            pair_id=pair_id, left_key=ordered[0], right_key=ordered[1],
            score=decision.score, feature_contributions=decision.feature_contributions,
            status="pending", reviewer_note="",
        )

    def list_hitl_queue(
        self, status: Literal["pending", "approved", "rejected"] = "pending"
    ) -> list[HitlReviewItem]:
        """List HITL steward review items filtered by status."""
        rows = self._conn.execute(
            "SELECT pair_id, left_key, right_key, score, contributions_json, status, "
            "reviewer_note FROM hitl_review_queue WHERE status = ? "
            "ORDER BY score DESC, pair_id ASC",
            (status,),
        ).fetchall()
        return [
            HitlReviewItem(
                pair_id=str(r["pair_id"]), left_key=str(r["left_key"]),
                right_key=str(r["right_key"]), score=float(r["score"]),
                feature_contributions=cast(
                    dict[str, float], json.loads(str(r["contributions_json"]))
                ),
                status=cast(Literal["pending", "approved", "rejected"], str(r["status"])),
                reviewer_note=str(r["reviewer_note"]),
            )
            for r in rows
        ]

    def resolve_hitl(
        self, pair_id: str, *, approve: bool, note: str = ""
    ) -> HitlReviewItem:
        """Approve or reject a queued HITL pair and record the decision in the hash-chain."""
        new_status: Literal["approved", "rejected"] = "approved" if approve else "rejected"
        with self._conn:
            row = self._conn.execute(
                "SELECT left_key, right_key, score, contributions_json "
                "FROM hitl_review_queue WHERE pair_id = ?",
                (pair_id,),
            ).fetchone()
            if row is None:
                raise ClusterNotFoundError(f"HITL pair {pair_id!r} not found.")
            self._conn.execute(
                "UPDATE hitl_review_queue SET status = ?, reviewer_note = ?, updated_at_utc = ? "
                "WHERE pair_id = ?",
                (new_status, note, _now_iso(), pair_id),
            )
            self._append_chain(
                f"HITL_{new_status.upper()}",
                pair_id,
                {"left": str(row["left_key"]), "right": str(row["right_key"]), "note": note},
            )
        contribs = cast(dict[str, float], json.loads(str(row["contributions_json"])))
        return HitlReviewItem(
            pair_id=pair_id, left_key=str(row["left_key"]), right_key=str(row["right_key"]),
            score=float(row["score"]), feature_contributions=contribs,
            status=new_status, reviewer_note=note,
        )

    def verify_chain(self) -> tuple[bool, str]:
        """Recompute SHA-256 hash-chain from GENESIS_HASH and detect any tampering."""
        rows = self._conn.execute(
            "SELECT seq, event_type, cluster_id, payload_json, prev_hash, entry_hash "
            "FROM merge_audit_chain ORDER BY seq ASC"
        ).fetchall()
        expected_prev = GENESIS_HASH
        for row in rows:
            if str(row["prev_hash"]) != expected_prev:
                return False, f"Broken prev_hash link at seq={row['seq']}."
            recomputed = _compute_entry_hash(
                expected_prev, str(row["event_type"]),
                str(row["cluster_id"]), str(row["payload_json"]),
            )
            if str(row["entry_hash"]) != recomputed:
                return False, f"Tampered entry_hash at seq={row['seq']}."
            expected_prev = recomputed
        return True, f"Verified {len(rows)} hash-chain entries."

    def get_cluster(self, cluster_id: str) -> dict[str, object] | None:
        """Fetch cluster metadata and status."""
        row = self._conn.execute(
            "SELECT cluster_id, member_keys_json, attributes_json, field_lineage_json, status "
            "FROM golden_clusters WHERE cluster_id = ?",
            (cluster_id,),
        ).fetchone()
        if row is None:
            return None
        return {
            "cluster_id": str(row["cluster_id"]),
            "member_keys": json.loads(str(row["member_keys_json"])),
            "attributes": json.loads(str(row["attributes_json"])),
            "field_lineage": json.loads(str(row["field_lineage_json"])),
            "status": str(row["status"]),
        }

    def close(self) -> None:
        """Close the SQLite connection."""
        self._conn.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()
