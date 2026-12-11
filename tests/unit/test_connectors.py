"""Unit tests for SyncCheckpointStore, DirtyFlatFileConnector, and UnstableRestCrmConnector."""

from __future__ import annotations

import csv
import io
from pathlib import Path

import pytest

from lce_kit.connectors import (
    CanonicalSourceRecord,
    CheckpointConflictError,
    ConnectorBatch,
    DeterministicHostileCrmTransport,
    DirtyFlatFileConnector,
    FaultInjectionPlan,
    StaticRefreshingTokenProvider,
    SyncCheckpointStore,
    UnstableRestCrmConnector,
    compute_batch_sha256,
    export_safe_csv,
)
from lce_kit.fixtures import generate_dirty_legacy_sources
from lce_kit.shield import ClientPathShield


def test_checkpoint_store_wal_dedup_and_conflict(tmp_path: Path) -> None:
    shield = ClientPathShield(home_dir=tmp_path / ".lce-kit")
    db_path = shield.state_dir() / "checkpoints.db"

    rec1 = CanonicalSourceRecord("erp", "R-1", {"name": "ACME"})
    rec2 = CanonicalSourceRecord("erp", "R-2", {"name": "BETA"})
    sha1 = compute_batch_sha256("erp", "0", [rec1, rec2])
    sha_conflict = compute_batch_sha256("erp", "0", [rec1])

    with SyncCheckpointStore(db_path, shield) as store:
        assert store.journal_mode() == "wal"
        res1 = store.commit_batch(
            ConnectorBatch("erp", "0", "2", sha1, (rec1, rec2)), completed=False
        )
        assert res1.inserted_count == 2
        assert res1.duplicate_count == 0
        assert res1.total_committed == 2

        # Replaying same cursor & digest skips duplicates idempotently.
        res_dup = store.commit_batch(
            ConnectorBatch("erp", "0", "2", sha1, (rec1, rec2)), completed=False
        )
        assert res_dup.inserted_count == 0
        assert res_dup.duplicate_count == 2
        assert store.count_records("erp") == 2

        with pytest.raises(CheckpointConflictError):
            store.commit_batch(
                ConnectorBatch("erp", "0", "2", sha_conflict, (rec1,)), completed=False
            )


def test_dirty_flat_file_connector_and_safe_csv_export(tmp_path: Path) -> None:
    shield = ClientPathShield(home_dir=tmp_path / ".lce-kit")
    stage = shield.staging_dir() / "run"
    generate_dirty_legacy_sources(stage, shield, seed=42, entity_count=12)

    with SyncCheckpointStore(shield.state_dir() / "cp.db", shield) as store:
        connector = DirtyFlatFileConnector(store)
        report_cp = connector.ingest_file(
            stage / "erp_customers_cp1252.csv",
            source_id="erp_cp1252",
            primary_key="customer_id",
            numeric_fields=frozenset({"credit_limit"}),
            chunk_size=5,
        )
        assert report_cp.completed is True
        assert report_cp.records_inserted == 12
        assert report_cp.batches_committed == 3

        records = store.fetch_records("erp_cp1252")
        assert records[0].detected_encoding == "cp1252"
        assert records[0].payload["legal_name"] == "'=CMD|'/C calc'!A0"
        assert "legal_name" in records[0].neutralized_fields
        assert records[0].payload["credit_limit"] is None  # N/A sentinel at index 0
        assert records[1].payload["credit_limit"] == "1940.7400"

        report_bom = connector.ingest_file(
            stage / "erp_customers_utf8bom_pipe.csv",
            source_id="erp_bom",
            primary_key="customer_id",
            numeric_fields=frozenset({"credit_limit"}),
        )
        assert report_bom.records_inserted == 12
        bom_recs = store.fetch_records("erp_bom")
        assert bom_recs[0].detected_encoding == "utf-8-sig"
        assert bom_recs[6].payload["credit_limit"] == "-3665.5900"

        exported = export_safe_csv(
            records,
            shield.staging_dir() / "safe_export.csv",
            shield,
            fieldnames=("customer_id", "legal_name", "credit_limit"),
        )
        parsed = list(csv.DictReader(io.StringIO(exported.read_text(encoding="utf-8"))))
        assert len(parsed) == 12
        assert parsed[0]["legal_name"] == "'=CMD|'/C calc'!A0"


def test_unstable_rest_crm_handles_429_401_and_page_overlap(tmp_path: Path) -> None:
    shield = ClientPathShield(home_dir=tmp_path / ".lce-kit")
    stage = shield.staging_dir() / "run"
    generate_dirty_legacy_sources(stage, shield, seed=42, entity_count=12)

    sleep_calls: list[float] = []
    plan = FaultInjectionPlan(
        rate_limit_cursors={"cur-1": (1, 2)},
        expire_token_on_cursor="cur-2",  # noqa: S106
    )
    transport = DeterministicHostileCrmTransport.from_json_file(
        stage / "crm_accounts_pages.json", fault_plan=plan
    )
    tokens = StaticRefreshingTokenProvider()

    with SyncCheckpointStore(shield.state_dir() / "crm.db", shield) as store:
        connector = UnstableRestCrmConnector(
            store, transport, tokens, sleep_fn=sleep_calls.append
        )
        report = connector.sync("crm_accounts")

        assert report.completed is True
        assert report.records_inserted == 12
        assert report.duplicates_skipped == 1  # intentional boundary overlap on page 2
        assert report.total_committed == 12
        assert report.retries_429 == 1
        assert report.auth_refreshes_401 == 1
        assert len(sleep_calls) == 1 and sleep_calls[0] >= 2.0
        assert tokens.current_token() == "token-v2"
