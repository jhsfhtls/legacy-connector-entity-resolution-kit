# ADR-005: Reversible Golden Record Survivorship & SHA-256 Hash-Chain

- **Status:** Accepted | **Date:** 2026-12-11
- **Context:** Naive MDM deduplication overwrites source records irreversibly, preventing auditability and recovery from false-positive merges.
- **Decision:** Compute `GoldenRecord` views via declarative field priorities (`catalog/survivorship_rules.yaml`) while preserving immutable source snapshots in `MergeAuditLedger` (`SQLite WAL` + `SHA-256` hash-chain), exposing deterministic `lce unmerge <cluster_id>`.
- **Consequences:** `100%` exact pre-merge state restoration and tamper-evident merge lineage.
