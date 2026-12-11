"""Adversarial multi-source drift and contract policy tests."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from lce_kit.connectors import CanonicalSourceRecord
from lce_kit.schema_drift import (
    ContractError,
    ContractNotFoundError,
    ContractRegistry,
    DriftEventType,
    DriftStatus,
    SchemaDriftQuarantineGate,
)
from lce_kit.shield import ClientPathShield


def _catalog_path() -> Path:
    return Path(__file__).resolve().parents[2] / "catalog" / "source_contracts.yaml"


def test_mixed_multi_source_batch_quarantines_broken_without_halting_healthy(
    tmp_path: Path,
) -> None:
    shield = ClientPathShield(home_dir=tmp_path / ".lce-kit")
    gate = SchemaDriftQuarantineGate(ContractRegistry.from_yaml(_catalog_path()), shield)

    # Source 1: missing primary key customer_id -> full batch quarantined.
    broken_erp = [
        CanonicalSourceRecord(
            "erp_customers_csv",
            "ERP-X",
            {
                "tax_id": "SYNTHETIC_INVALID-100",
                "legal_name": "Quebrada LTDA",
                "updated_at": "2026-11-01",
            },
        )
    ]
    # Source 2: safe additive column segment_code.
    additive_crm = [
        CanonicalSourceRecord(
            "crm_accounts_rest",
            "CRM-1",
            {
                "account_id": "CRM-1",
                "legal_name": "Horizonte S/A",
                "contact_email": "contato@horizonte.invalid",
                "updated_at": "2026-11-05",
                "segment_code": "ENT",
            },
        )
    ]
    # Source 3: exact match.
    clean_support = [
        CanonicalSourceRecord(
            "support_sheet_csv",
            "SUP-1",
            {
                "ticket_account_id": "SUP-1",
                "legal_name": "Horizonte",
                "updated_at": "2026-11-06",
            },
        )
    ]

    report = gate.evaluate_multi_source(
        {
            "erp_customers_csv": broken_erp,
            "crm_accounts_rest": additive_crm,
            "support_sheet_csv": clean_support,
        },
        batch_id="multi-01",
    )

    assert report.quarantined_sources == ("erp_customers_csv",)
    assert report.healthy_sources == ("crm_accounts_rest", "support_sheet_csv")
    assert report.total_accepted == 2
    assert report.total_quarantined == 1

    erp_res = report.results["erp_customers_csv"]
    assert erp_res.status == DriftStatus.BREAKING_DRIFT
    assert erp_res.accepted_records == ()
    assert erp_res.quarantine_artifact_path is not None
    assert "Chave primária obrigatória" in erp_res.diagnostic_pt_br
    artifact = json.loads(erp_res.quarantine_artifact_path.read_text(encoding="utf-8"))
    assert artifact["issues"][0]["event_type"] == DriftEventType.MISSING_PRIMARY_KEY.value


def test_strict_policy_blocks_additive_columns_and_invalid_contracts(tmp_path: Path) -> None:
    shield = ClientPathShield(home_dir=tmp_path / ".lce-kit")
    strict_yaml = tmp_path / "strict.yaml"
    strict_yaml.write_text(
        """apiVersion: v3.1.0
kind: DataContract
drift_policy:
  allow_additive_nullable_columns: false
sources:
  strict_src:
    primary_key: [id]
    columns:
      - {name: id, type: string, nullable: false}
""",
        encoding="utf-8",
    )
    gate = SchemaDriftQuarantineGate(ContractRegistry.from_yaml(strict_yaml), shield)
    res = gate.evaluate_batch(
        "strict_src",
        [CanonicalSourceRecord("strict_src", "1", {"id": "1", "rogue_col": "x"})],
        batch_id="strict01",
    )
    assert res.status == DriftStatus.BREAKING_DRIFT
    assert res.accepted_records == ()
    assert any(i.event_type == DriftEventType.DISALLOWED_ADDITIVE_COLUMN for i in res.issues)

    bad_yaml = tmp_path / "bad.yaml"
    bad_yaml.write_text("apiVersion: v2.0.0\nkind: DataContract\n", encoding="utf-8")
    with pytest.raises(ContractError):
        ContractRegistry.from_yaml(bad_yaml)

    with pytest.raises(ContractNotFoundError):
        gate.evaluate_batch("unknown_source", [])
