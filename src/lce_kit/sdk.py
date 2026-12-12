"""Canonical LegacyEntityResolutionKit SDK facade shared by CLI, REST, and MCP."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import asdict
from pathlib import Path
from typing import Any, Literal

from lce_kit.connectors import (
    DeterministicHostileCrmTransport,
    DirtyFlatFileConnector,
    StaticRefreshingTokenProvider,
    SyncCheckpointStore,
    UnstableRestCrmConnector,
)
from lce_kit.evals import ErBenchmarkSuite
from lce_kit.resolution import (
    EntityResolutionEngine,
    MergeAuditLedger,
    SurvivorshipRules,
    record_key,
)
from lce_kit.schema_drift import ContractRegistry, SchemaDriftQuarantineGate
from lce_kit.shield import ClientPathShield


def _default_catalog_dir() -> Path:
    return Path(__file__).resolve().parents[2] / "catalog"


class LegacyEntityResolutionKit:
    """Unified stateless facade for ingestion, schema drift, ER/MDM, unmerge, and evals."""

    def __init__(
        self,
        *,
        home_dir: Path | None = None,
        contracts_path: Path | None = None,
        rules_path: Path | None = None,
    ) -> None:
        self._shield = ClientPathShield(home_dir=home_dir)
        catalog_dir = _default_catalog_dir()
        self._contracts = ContractRegistry.from_yaml(
            contracts_path or (catalog_dir / "source_contracts.yaml")
        )
        self._rules = SurvivorshipRules.from_yaml(
            rules_path or (catalog_dir / "survivorship_rules.yaml")
        )
        self._checkpoint_db = self._shield.state_dir() / "sync_checkpoints.db"
        self._ledger_db = self._shield.state_dir() / "merge_audit_ledger.db"

    @property
    def shield(self) -> ClientPathShield:
        """Return active ClientPathShield enforcing POP_T_154 boundaries."""
        return self._shield

    def _default_pk(self, source_id: str, source_kind: str) -> str:
        if source_id in self._contracts.source_ids():
            return self._contracts.get(source_id).primary_key[0]
        return "account_id" if source_kind == "rest_crm_fixture" else "customer_id"

    def ingest(
        self,
        *,
        source_id: str,
        input_path: Path,
        source_kind: Literal["flat_file", "rest_crm_fixture"] = "flat_file",
        primary_key: str | None = None,
        numeric_fields: tuple[str, ...] = ("credit_limit",),
        chunk_size: int = 50,
    ) -> dict[str, Any]:
        """Ingest flat file or REST CRM fixture into SQLite WAL checkpoint store."""
        if not input_path.is_file():
            raise FileNotFoundError(f"Input file not found: {input_path}")
        pk = primary_key or self._default_pk(source_id, source_kind)
        num_set = frozenset(numeric_fields)

        with SyncCheckpointStore(self._checkpoint_db, self._shield) as store:
            if source_kind == "flat_file":
                report = DirtyFlatFileConnector(store).ingest_file(
                    input_path,
                    source_id=source_id,
                    primary_key=pk,
                    numeric_fields=num_set,
                    chunk_size=chunk_size,
                )
            elif source_kind == "rest_crm_fixture":
                transport = DeterministicHostileCrmTransport.from_json_file(input_path)
                report = UnstableRestCrmConnector(
                    store, transport, StaticRefreshingTokenProvider(), sleep_fn=lambda _: None
                ).sync(source_id, primary_key=pk, numeric_fields=num_set)
            else:
                raise ValueError(f"Unsupported source_kind: {source_kind!r}")
        return asdict(report)

    def check_drift(
        self,
        *,
        source_id: str,
        batch_id: str | None = None,
    ) -> dict[str, Any]:
        """Evaluate ingested records for source_id against ODCS v3.1 contract."""
        with SyncCheckpointStore(self._checkpoint_db, self._shield) as store:
            records = store.fetch_records(source_id)
        gate = SchemaDriftQuarantineGate(self._contracts, self._shield)
        res = gate.evaluate_batch(source_id, records, batch_id=batch_id)
        return {
            "source_id": res.source_id,
            "status": res.status.value,
            "accepted_count": len(res.accepted_records),
            "quarantined_count": len(res.quarantined_rows),
            "additive_columns": list(res.additive_columns),
            "quarantine_artifact_path": (
                str(res.quarantine_artifact_path) if res.quarantine_artifact_path else None
            ),
            "diagnostic_pt_br": res.diagnostic_pt_br,
        }

    def resolve(self, *, source_ids: Sequence[str] | None = None) -> dict[str, Any]:
        """Run Multi-Pass Blocking, Fellegi-Sunter scoring, Survivorship, and Ledger commit."""
        target_sources = list(source_ids) if source_ids else list(self._contracts.source_ids())
        with SyncCheckpointStore(self._checkpoint_db, self._shield) as store:
            records = [
                rec for sid in target_sources for rec in store.fetch_records(sid)
            ]

        with MergeAuditLedger(self._ledger_db, self._shield) as ledger:
            run = EntityResolutionEngine(self._rules, ledger).resolve(records)
            chain_ok, chain_msg = ledger.verify_chain()

        return {
            "blocking_stats": asdict(run.blocking_stats),
            "decisions_count": len(run.decisions),
            "golden_count": len(run.golden_records),
            "golden_records": [
                {
                    "cluster_id": g.cluster_id,
                    "member_keys": list(g.member_keys),
                    "attributes": g.attributes,
                    "field_lineage": g.field_lineage,
                }
                for g in run.golden_records
            ],
            "hitl_enqueued_count": len(run.hitl_enqueued),
            "hitl_enqueued": [asdict(item) for item in run.hitl_enqueued],
            "hash_chain_verified": chain_ok,
            "hash_chain_detail": chain_msg,
        }

    def review_queue(
        self,
        *,
        status: Literal["pending", "approved", "rejected"] = "pending",
        pair_id: str | None = None,
        approve: bool | None = None,
        note: str = "",
    ) -> dict[str, Any]:
        """List HITL steward queue or approve/reject a specific pair_id."""
        with MergeAuditLedger(self._ledger_db, self._shield) as ledger:
            if pair_id is not None:
                if approve is None:
                    raise ValueError("approve (bool) is required when pair_id is provided.")
                item = ledger.resolve_hitl(pair_id, approve=approve, note=note)
                return asdict(item)
            items = ledger.list_hitl_queue(status=status)
        return {
            "status": status,
            "count": len(items),
            "items": [asdict(i) for i in items],
        }

    def unmerge(
        self, cluster_id: str, *, reason: str = "steward_unmerge"
    ) -> dict[str, Any]:
        """Revert an active GoldenRecord cluster and restore exact source snapshots."""
        with MergeAuditLedger(self._ledger_db, self._shield) as ledger:
            res = ledger.unmerge(cluster_id, reason=reason)
        return {
            "cluster_id": res.cluster_id,
            "restored_count": len(res.restored_records),
            "restored_keys": [record_key(r) for r in res.restored_records],
            "audit_entry_hash": res.audit_entry_hash,
        }

    def run_eval(
        self,
        *,
        entity_count: int = 2000,
        seed: int = 42,
        unmerge_sample_size: int = 25,
        output_path: Path | None = None,
    ) -> dict[str, Any]:
        """Run deterministic offline ER benchmark and optionally export C.O.R.E. eval JSON."""
        suite = ErBenchmarkSuite(self._rules, self._shield)
        report = suite.run(
            entity_count=entity_count,
            seed=seed,
            unmerge_sample_size=unmerge_sample_size,
        )
        payload = suite.to_core_eval_payload(report)
        if output_path is not None:
            exported = suite.export_core_eval_json(report, output_path)
            payload["exported_path"] = str(exported)
        return payload
