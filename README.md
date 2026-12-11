# legacy-connector-entity-resolution-kit

Open-Core Forward Deployed Engineer (FDE) kit for resilient legacy ingestion, ODCS v3.1 schema drift quarantine, and reversible Master Data Management (MDM) entity resolution.

## Stateless Design (`POP_T_154`)

- Zero real client PII, credentials, or ERP/CRM dumps are stored in this repository.
- All local runtime state, staging fixtures, quarantine batches, and SQLite WAL ledgers live exclusively outside protected repositories under `~/.lce-kit/`.

## Phased Rollout

- **Phase 00:** Foundation, ODCS v3.1 & survivorship catalogs, ADRs, hostile-payload sanitizers, and deterministic synthetic source generator (`seed=42`).
- **Phase 01–06:** Resilient checkpointed connectors, `SchemaDriftQuarantineGate`, `EntityResolutionEngine` with reversible `lce unmerge`, benchmark evals, and 4-interface parity (`SDK / CLI / FastAPI / MCP`).
