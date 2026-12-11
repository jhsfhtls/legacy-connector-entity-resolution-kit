"""Adversarial chaos & crash-recovery tests for Phase 01 connectors."""

from __future__ import annotations

from pathlib import Path

import pytest

from lce_kit.connectors import (
    AuthRefreshExhaustedError,
    CursorLoopDetectedError,
    DeterministicHostileCrmTransport,
    DirtyFlatFileConnector,
    FaultInjectionPlan,
    RateLimitExhaustedError,
    SimulatedCrashError,
    StaticRefreshingTokenProvider,
    SyncCheckpointStore,
    UnstableRestCrmConnector,
)
from lce_kit.fixtures import generate_dirty_legacy_sources
from lce_kit.shield import ClientPathShield


class _StuckTokenProvider:
    def current_token(self) -> str:
        return "expired-static-token"

    def refresh(self) -> str:
        return "expired-static-token"


def test_crm_combined_chaos_and_mid_sync_crash_recovery(tmp_path: Path) -> None:
    shield = ClientPathShield(home_dir=tmp_path / ".lce-kit")
    stage = shield.staging_dir() / "run"
    generate_dirty_legacy_sources(stage, shield, seed=42, entity_count=12)

    db_path = shield.state_dir() / "chaos_crm.db"
    sleeps: list[float] = []
    plan = FaultInjectionPlan(
        rate_limit_cursors={"cur-1": (2, 1), "cur-3": (1, 3)},
        expire_token_on_cursor="cur-2",  # noqa: S106
    )
    transport = DeterministicHostileCrmTransport.from_json_file(
        stage / "crm_accounts_pages.json", fault_plan=plan
    )
    tokens = StaticRefreshingTokenProvider()

    # Run 1: crashes intentionally after committing page 1 (cursor moves to cur-2).
    with SyncCheckpointStore(db_path, shield) as store:
        conn1 = UnstableRestCrmConnector(store, transport, tokens, sleep_fn=sleeps.append)
        with pytest.raises(SimulatedCrashError):
            conn1.sync("crm_accounts", crash_after_batches=1)
        cp = store.get_checkpoint("crm_accounts")
        assert cp is not None
        assert cp.status == "in_progress"
        assert cp.cursor == "cur-2"
        assert cp.records_committed == 4

    # Run 2: fresh connector resumes from cur-2, hits 401 + 429 + overlap, finishes 12/12.
    with SyncCheckpointStore(db_path, shield) as store:
        conn2 = UnstableRestCrmConnector(store, transport, tokens, sleep_fn=sleeps.append)
        report = conn2.sync("crm_accounts")
        assert report.resumed_from_cursor == "cur-2"
        assert report.completed is True
        assert report.records_inserted == 8
        assert report.duplicates_skipped == 1
        assert report.total_committed == 12
        assert report.auth_refreshes_401 == 1
        assert report.retries_429 == 1
        assert store.count_records("crm_accounts") == 12

        # Re-running after completion is an idempotent no-op.
        noop = conn2.sync("crm_accounts")
        assert noop.batches_committed == 0
        assert noop.total_committed == 12


def test_flat_file_mid_chunk_crash_resumes_without_loss_or_duplication(tmp_path: Path) -> None:
    shield = ClientPathShield(home_dir=tmp_path / ".lce-kit")
    stage = shield.staging_dir() / "run"
    generate_dirty_legacy_sources(stage, shield, seed=42, entity_count=10)
    db_path = shield.state_dir() / "flat_crash.db"
    csv_path = stage / "erp_customers_cp1252.csv"

    with SyncCheckpointStore(db_path, shield) as store:
        connector = DirtyFlatFileConnector(store)
        with pytest.raises(SimulatedCrashError):
            connector.ingest_file(
                csv_path,
                source_id="erp",
                primary_key="customer_id",
                chunk_size=4,
                crash_after_batches=1,
            )
        cp = store.get_checkpoint("erp")
        assert cp is not None and cp.cursor == "4" and cp.records_committed == 4

    with SyncCheckpointStore(db_path, shield) as store:
        connector = DirtyFlatFileConnector(store)
        report = connector.ingest_file(
            csv_path, source_id="erp", primary_key="customer_id", chunk_size=4
        )
        assert report.resumed_from_cursor == "4"
        assert report.records_inserted == 6
        assert report.duplicates_skipped == 0
        assert report.total_committed == 10
        assert store.count_records("erp") == 10


def test_crm_guards_against_cursor_loop_429_and_401_exhaustion(tmp_path: Path) -> None:
    shield = ClientPathShield(home_dir=tmp_path / ".lce-kit")
    pages: list[dict[str, object]] = [
        {"cursor": "c1", "next_cursor": "c2", "items": [{"account_id": "A1"}]},
        {"cursor": "c2", "next_cursor": None, "items": [{"account_id": "A2"}]},
    ]
    with SyncCheckpointStore(shield.state_dir() / "guards.db", shield) as store:
        loop_tr = DeterministicHostileCrmTransport(
            pages, fault_plan=FaultInjectionPlan(cursor_loop_map={"c2": "c1"})
        )
        with pytest.raises(CursorLoopDetectedError):
            UnstableRestCrmConnector(
                store, loop_tr, StaticRefreshingTokenProvider(), sleep_fn=lambda _: None
            ).sync("loop_src")

        rl_tr = DeterministicHostileCrmTransport(
            pages, fault_plan=FaultInjectionPlan(rate_limit_cursors={"c1": (5, 1)})
        )
        with pytest.raises(RateLimitExhaustedError):
            UnstableRestCrmConnector(
                store, rl_tr, StaticRefreshingTokenProvider(),
                max_retries_per_page=2, sleep_fn=lambda _: None,
            ).sync("rl_src")

        auth_tr = DeterministicHostileCrmTransport(
            pages, fault_plan=FaultInjectionPlan(expire_token_on_cursor="c1")  # noqa: S106
        )
        with pytest.raises(AuthRefreshExhaustedError):
            UnstableRestCrmConnector(
                store, auth_tr, _StuckTokenProvider(),
                max_auth_refreshes=1, sleep_fn=lambda _: None,
            ).sync("auth_src")
