"""Unit tests for ODCS v3.1 ContractRegistry and SchemaDriftQuarantineGate."""

from __future__ import annotations

import json
from pathlib import Path

from lce_kit.connectors import CanonicalSourceRecord, DirtyFlatFileConnector, SyncCheckpointStore
from lce_kit.fixtures import generate_dirty_legacy_sources
from lce_kit.schema_drift import (
    ContractRegistry,
    DriftEventType,
    DriftStatus,
    SchemaDriftQuarantineGate,
)
from lce_kit.shield import ClientPathShield


def _catalog_path() -> Path:
    return Path(__file__).resolve().parents[2] / "catalog" / "source_contracts.yaml"


def test_contract_registry_loads_odcs_v31_catalog() -> None:
    registry = ContractRegistry.from_yaml(_catalog_path())
    assert registry.source_ids() == ("crm_accounts_rest", "erp_customers_csv", "support_sheet_csv")
    erp = registry.get("erp_customers_csv")
    assert erp.primary_key == ("customer_id",)
    assert erp.drift_policy.allow_additive_nullable_columns is True


def test_exact_match_on_ingested_flat_file_records(tmp_path: Path) -> None:
    shield = ClientPathShield(home_dir=tmp_path / ".lce-kit")
    stage = shield.staging_dir() / "run"
    generate_dirty_legacy_sources(stage, shield, seed=42, entity_count=6)

    with SyncCheckpointStore(shield.state_dir() / "cp.db", shield) as store:
        DirtyFlatFileConnector(store).ingest_file(
            stage / "erp_customers_cp1252.csv",
            source_id="erp_customers_csv",
            primary_key="customer_id",
            numeric_fields=frozenset({"credit_limit"}),
        )
        records = store.fetch_records("erp_customers_csv")

    gate = SchemaDriftQuarantineGate(ContractRegistry.from_yaml(_catalog_path()), shield)
    res = gate.evaluate_batch("erp_customers_csv", records, batch_id="b01")
    assert res.status == DriftStatus.EXACT_MATCH
    assert len(res.accepted_records) == 6
    assert res.quarantined_rows == ()
    assert res.quarantine_artifact_path is None
    assert "EXACT_MATCH" in res.diagnostic_pt_br


def test_safe_additive_drift_promotes_with_pt_br_alert(tmp_path: Path) -> None:
    shield = ClientPathShield(home_dir=tmp_path / ".lce-kit")
    gate = SchemaDriftQuarantineGate(ContractRegistry.from_yaml(_catalog_path()), shield)

    records = [
        CanonicalSourceRecord(
            source_id="support_sheet_csv",
            source_record_id="SUP-0001",
            payload={
                "ticket_account_id": "SUP-0001",
                "legal_name": "Atlântica LTDA",
                "contact_email": "contato@atlantica.invalid",
                "phone": "+55 11 91000-2000",
                "postal_code": "01000-100",
                "updated_at": "2026-11-06",
                "loyalty_tier": "GOLD",
            },
        )
    ]
    res = gate.evaluate_batch("support_sheet_csv", records, batch_id="add01")
    assert res.status == DriftStatus.SAFE_ADDITIVE_DRIFT
    assert res.additive_columns == ("loyalty_tier",)
    assert len(res.accepted_records) == 1
    assert res.quarantine_artifact_path is None
    assert any(i.event_type == DriftEventType.SAFE_ADDITIVE_EVOLUTION for i in res.issues)
    assert "loyalty_tier" in res.diagnostic_pt_br


def test_row_level_malformed_values_quarantined_without_blocking_valid_rows(tmp_path: Path) -> None:
    shield = ClientPathShield(home_dir=tmp_path / ".lce-kit")
    gate = SchemaDriftQuarantineGate(ContractRegistry.from_yaml(_catalog_path()), shield)

    valid = CanonicalSourceRecord(
        "erp_customers_csv",
        "ERP-1",
        {
            "customer_id": "ERP-1",
            "tax_id": "SYNTHETIC_INVALID-001",
            "legal_name": "Bandeirante S/A",
            "credit_limit": "1500.0000",
            "updated_at": "2026-11-01",
        },
    )
    bad_decimal = CanonicalSourceRecord(
        "erp_customers_csv",
        "ERP-2",
        {
            "customer_id": "ERP-2",
            "tax_id": "SYNTHETIC_INVALID-002",
            "legal_name": "Delta LTDA",
            "credit_limit": "NOT_A_DECIMAL",
            "updated_at": "2026-11-01",
        },
    )
    bad_date = CanonicalSourceRecord(
        "erp_customers_csv",
        "ERP-3",
        {
            "customer_id": "ERP-3",
            "tax_id": "SYNTHETIC_INVALID-003",
            "legal_name": "Estrela EPP",
            "credit_limit": "200.0000",
            "updated_at": "2026-99-99",
        },
    )

    res = gate.evaluate_batch("erp_customers_csv", [valid, bad_decimal, bad_date], batch_id="mix01")
    assert res.status == DriftStatus.BREAKING_DRIFT
    assert [r.source_record_id for r in res.accepted_records] == ["ERP-1"]
    assert [q.record_id for q in res.quarantined_rows] == ["ERP-2", "ERP-3"]
    assert res.quarantine_artifact_path is not None
    assert res.quarantine_artifact_path.parent == shield.quarantine_dir()

    artifact = json.loads(res.quarantine_artifact_path.read_text(encoding="utf-8"))
    assert artifact["quarantined_count"] == 2
    assert "tipo 'decimal_18_4'" in artifact["rows"][0]["errors"][0]
