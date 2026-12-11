# ADR-003: ODCS v3.1 Schema Drift Quarantine Gate

- **Status:** Accepted | **Date:** 2026-12-11
- **Context:** Silent schema changes break downstream pipelines or corrupt Gold tables (`POP_T_074`, `POP_T_181`). Halting an entire multi-source batch for one broken source violates operational resilience.
- **Decision:** Validate every batch against `catalog/source_contracts.yaml` (ODCS v3.1). Compatible nullable additions emit `SAFE_ADDITIVE_DRIFT`; breaking changes or malformed rows isolate into `~/.lce-kit/quarantine/` with PT-BR diagnostics without blocking healthy sources.
- **Consequences:** Auditable dead-letter isolation and uninterrupted ingestion of compliant sources.
