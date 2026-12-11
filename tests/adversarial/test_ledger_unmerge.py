"""Adversarial tests for 100% exact reversible unmerge and SHA-256 tampering detection."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from lce_kit.connectors import CanonicalSourceRecord
from lce_kit.resolution import (
    ClusterNotFoundError,
    EntityResolutionEngine,
    MergeAuditLedger,
    SurvivorshipRules,
)
from lce_kit.shield import ClientPathShield


def _rules_path() -> Path:
    return Path(__file__).resolve().parents[2] / "catalog" / "survivorship_rules.yaml"


def test_unmerge_restores_100pct_exact_pre_merge_records(tmp_path: Path) -> None:
    shield = ClientPathShield(home_dir=tmp_path / ".lce-kit")
    rules = SurvivorshipRules.from_yaml(_rules_path())

    erp = CanonicalSourceRecord(
        source_id="erp_customers_csv",
        source_record_id="ERP-0001",
        payload={
            "customer_id": "ERP-0001", "tax_id": "SYNTHETIC_INVALID-10000000009999",
            "legal_name": "'=CMD|'/C calc'!A0", "fiscal_address": "Av. Paulista, 100",
            "postal_code": "01310-100", "contact_email": "contato@delta.invalid",
            "credit_limit": "5400.2500", "updated_at": "2026-11-01",
        },
        neutralized_fields=("legal_name",),
        detected_encoding="cp1252",
    )
    crm = CanonicalSourceRecord(
        source_id="crm_accounts_rest",
        source_record_id="CRM-0001",
        payload={
            "account_id": "CRM-0001", "tax_id": "SYNTHETIC_INVALID-10000000009999",
            "legal_name": "Delta Logística S.A.", "fiscal_address": "Av. Paulista, 100",
            "postal_code": "01310-100", "contact_email": "vendas@delta.invalid",
            "credit_limit": "5400.2500", "updated_at": "2026-11-05",
        },
        neutralized_fields=(),
        detected_encoding="utf-8",
    )

    with MergeAuditLedger(shield.state_dir() / "unmerge.db", shield) as ledger:
        engine = EntityResolutionEngine(rules, ledger)
        run = engine.resolve([erp, crm])
        assert len(run.golden_records) == 1
        cluster_id = run.golden_records[0].cluster_id
        assert ledger.verify_chain()[0] is True

        unmerged = engine.unmerge(cluster_id, reason="false_positive_audit")
        assert unmerged.cluster_id == cluster_id
        assert unmerged.restored_records == (crm, erp)
        cluster_row = ledger.get_cluster(cluster_id)
        assert cluster_row is not None and cluster_row["status"] == "unmerged"
        assert ledger.verify_chain()[0] is True

        with pytest.raises(ClusterNotFoundError):
            engine.unmerge(cluster_id)


def test_hash_chain_detects_direct_sqlite_tampering(tmp_path: Path) -> None:
    shield = ClientPathShield(home_dir=tmp_path / ".lce-kit")
    rules = SurvivorshipRules.from_yaml(_rules_path())
    db_path = shield.state_dir() / "tamper.db"

    r1 = CanonicalSourceRecord("erp_customers_csv", "E1", {
        "tax_id": "SYNTHETIC_INVALID-20000000001111", "legal_name": "Horizonte S/A",
        "contact_email": "contato@horizonte.invalid", "postal_code": "01000-000",
    })
    r2 = CanonicalSourceRecord("crm_accounts_rest", "C1", {
        "tax_id": "SYNTHETIC_INVALID-20000000001111", "legal_name": "Horizonte S.A.",
        "contact_email": "vendas@horizonte.invalid", "postal_code": "01000-000",
    })

    with MergeAuditLedger(db_path, shield) as ledger:
        EntityResolutionEngine(rules, ledger).resolve([r1, r2])
        assert ledger.verify_chain()[0] is True

    raw_conn = sqlite3.connect(str(db_path))
    with raw_conn:
        raw_conn.execute(
            "UPDATE merge_audit_chain SET payload_json = '{\"tampered\":true}' WHERE seq = 1"
        )
    raw_conn.close()

    with MergeAuditLedger(db_path, shield) as ledger:
        ok, diag = ledger.verify_chain()
        assert ok is False
        assert "Tampered entry_hash" in diag
