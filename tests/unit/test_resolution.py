"""Unit tests for MultiPassBlocker, FellegiSunterScorer, Survivorship, and HITL."""

from __future__ import annotations

from pathlib import Path

from lce_kit.connectors import (
    CanonicalSourceRecord,
    DeterministicHostileCrmTransport,
    DirtyFlatFileConnector,
    StaticRefreshingTokenProvider,
    SyncCheckpointStore,
    UnstableRestCrmConnector,
)
from lce_kit.fixtures import generate_dirty_legacy_sources
from lce_kit.resolution import (
    DecisionTier,
    EntityResolutionEngine,
    FellegiSunterScorer,
    MergeAuditLedger,
    MultiPassBlocker,
    SurvivorshipRules,
)
from lce_kit.shield import ClientPathShield


def _rules_path() -> Path:
    return Path(__file__).resolve().parents[2] / "catalog" / "survivorship_rules.yaml"


def test_multipass_blocker_achieves_95pct_reduction_on_multisource(tmp_path: Path) -> None:
    shield = ClientPathShield(home_dir=tmp_path / ".lce-kit")
    stage = shield.staging_dir() / "run"
    generate_dirty_legacy_sources(stage, shield, seed=42, entity_count=60)

    with SyncCheckpointStore(shield.state_dir() / "cp.db", shield) as store:
        flat = DirtyFlatFileConnector(store)
        flat.ingest_file(
            stage / "erp_customers_cp1252.csv",
            source_id="erp_customers_csv",
            primary_key="customer_id",
            numeric_fields=frozenset({"credit_limit"}),
        )
        flat.ingest_file(
            stage / "support_sheet.csv",
            source_id="support_sheet_csv",
            primary_key="ticket_account_id",
        )
        tr = DeterministicHostileCrmTransport.from_json_file(stage / "crm_accounts_pages.json")
        UnstableRestCrmConnector(
            store, tr, StaticRefreshingTokenProvider(), sleep_fn=lambda _: None
        ).sync("crm_accounts_rest")
        all_records = (
            store.fetch_records("erp_customers_csv")
            + store.fetch_records("crm_accounts_rest")
            + store.fetch_records("support_sheet_csv")
        )

    assert len(all_records) == 180
    rules = SurvivorshipRules.from_yaml(_rules_path())
    candidates, stats = MultiPassBlocker(rules.legal_suffixes).generate_candidates(all_records)
    assert stats.total_possible_pairs == 180 * 179 // 2
    assert len(candidates) == stats.candidate_pairs_count
    assert stats.reduction_rate >= 0.95


def test_fellegi_sunter_scorer_tiers_and_explainability() -> None:
    rules = SurvivorshipRules.from_yaml(_rules_path())
    scorer = FellegiSunterScorer(rules)

    erp = CanonicalSourceRecord("erp_customers_csv", "ERP-1", {
        "tax_id": "SYNTHETIC_INVALID-10000000001234",
        "legal_name": "ACME Indústria e Comércio LTDA",
        "contact_email": "contato@acme.invalid",
        "postal_code": "01000-100", "fiscal_address": "Av. Paulista, 100",
    })
    crm_same = CanonicalSourceRecord("crm_accounts_rest", "CRM-1", {
        "tax_id": "SYNTHETIC_INVALID-10000000001234",
        "legal_name": "ACME Industria e Comercio Ltda.",
        "contact_email": "vendas@acme.invalid",
        "postal_code": "01000-100", "fiscal_address": "Av. Paulista, 100",
    })
    ambiguous = CanonicalSourceRecord("support_sheet_csv", "SUP-9", {
        "legal_name": "ACME Logistica",
        "contact_email": "suporte@acme.invalid", "postal_code": "01000-100",
    })
    distinct = CanonicalSourceRecord("crm_accounts_rest", "CRM-99", {
        "tax_id": "SYNTHETIC_INVALID-99999999999999",
        "legal_name": "Beta Metalúrgica S/A", "contact_email": "contato@beta.invalid",
        "postal_code": "88000-999", "fiscal_address": "Rua Flores, 999",
    })

    d_auto = scorer.score_pair(erp, crm_same)
    assert d_auto.decision_tier == DecisionTier.AUTO_MERGE
    assert d_auto.score >= rules.t_high
    assert "tax_id_root" in d_auto.feature_contributions

    d_hitl = scorer.score_pair(erp, ambiguous)
    assert d_hitl.decision_tier == DecisionTier.HITL_STEWARD_REVIEW
    assert rules.t_low <= d_hitl.score < rules.t_high

    d_non = scorer.score_pair(erp, distinct)
    assert d_non.decision_tier == DecisionTier.NON_MATCH
    assert d_non.score < rules.t_low


def test_engine_survivorship_priority_and_hitl_queue(tmp_path: Path) -> None:
    shield = ClientPathShield(home_dir=tmp_path / ".lce-kit")
    rules = SurvivorshipRules.from_yaml(_rules_path())

    erp = CanonicalSourceRecord("erp_customers_csv", "ERP-1", {
        "customer_id": "ERP-1", "tax_id": "SYNTHETIC_INVALID-10000000001234",
        "legal_name": "Atlântica Engenharia LTDA", "fiscal_address": "Av. Paulista, 500",
        "credit_limit": "2500.5000", "contact_email": "old@atlantica.invalid",
        "postal_code": "01310-100", "updated_at": "2026-11-01",
    })
    crm = CanonicalSourceRecord("crm_accounts_rest", "CRM-1", {
        "account_id": "CRM-1", "tax_id": "SYNTHETIC_INVALID-10000000001234",
        "legal_name": "Atlantica Engenharia Ltda.", "fiscal_address": "Av Paulista 500",
        "credit_limit": "1000.0000", "contact_email": "novo@atlantica.invalid",
        "phone": "+55 11 91111-2222", "postal_code": "01310-100", "updated_at": "2026-11-05",
    })
    sup_ambig = CanonicalSourceRecord("support_sheet_csv", "SUP-1", {
        "ticket_account_id": "SUP-1", "legal_name": "Atlantica Logistica",
        "contact_email": "ajuda@atlantica.invalid", "postal_code": "01310-100",
        "updated_at": "2026-11-06",
    })

    with MergeAuditLedger(shield.state_dir() / "mdm.db", shield) as ledger:
        res = EntityResolutionEngine(rules, ledger).resolve([erp, crm, sup_ambig])
        assert len(res.golden_records) == 1
        g = res.golden_records[0]
        assert g.attributes["fiscal_address"] == "Av. Paulista, 500"
        assert g.attributes["credit_limit"] == "2500.5000"
        assert g.field_lineage["credit_limit"] == "erp_customers_csv:ERP-1"
        assert g.attributes["contact_email"] == "novo@atlantica.invalid"
        assert g.field_lineage["contact_email"] == "crm_accounts_rest:CRM-1"

        pending = ledger.list_hitl_queue("pending")
        assert len(pending) >= 1
        for item in pending:
            resolved = ledger.resolve_hitl(item.pair_id, approve=False, note="distinct BU")
            assert resolved.status == "rejected"
        assert ledger.list_hitl_queue("pending") == []
        assert ledger.verify_chain()[0] is True
