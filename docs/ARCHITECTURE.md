# Architecture — legacy-connector-entity-resolution-kit

Open-Core FDE integration engine structured for **100% stateless operation (`POP_T_154`)**, hostile-input defense (`POP_T_175`), ODCS v3.1 contract enforcement (`POP_T_181` / `POP_T_074`), durable checkpointing (`POP_T_190`), and reversible MDM entity resolution.

## End-to-End Flow

```mermaid
flowchart TD
    ERP["Hostile Flat-File (cp1252 / UTF-8 BOM)<br/>Mixed Decimals + CSV Formula Traps"] --> CONN["Resilient Connectors<br/>EncodingGuard + Checkpoint SQLite WAL"]
    CRM["Unstable REST CRM<br/>HTTP 429 + 401 Mid-Sync + Duplicate Cursor"] --> CONN
    CONN --> DRIFT{"SchemaDriftQuarantineGate<br/>ODCS v3.1 Contract"}
    DRIFT -- "Breaking Drift / Malformed Row" --> QUAR["Audited Quarantine<br/>~/.lce-kit/quarantine/"]
    DRIFT -- "Exact or Safe Additive" --> BLK["Multi-Pass Blocking<br/>Pair Reduction >= 95%"]
    BLK --> FS["Fellegi-Sunter Scoring<br/>Explainable Log-Odds"]
    FS -- "[T_low, T_high)" --> HITL["HITL Steward Queue<br/>SQLite WAL"]
    FS -- ">= T_high" --> SURV["Survivorship Engine<br/>GoldenRecord + DECIMAL(18,4)"]
    HITL -- "Approved" --> SURV
    SURV --> LEDGER[("MergeAuditLedger SHA-256<br/>Reversible lce unmerge")]
```

## Trust Boundaries (`POP_T_154` / `OWASP LLM01`)

- **Public Repo (`legacy-connector-entity-resolution-kit` & `core`):** Read-only code and synthetic `seed=42` fixtures (`SYNTHETIC_INVALID-*`, `@*.invalid`). `ClientPathShield` blocks writes to protected roots.
- **Local Runtime (`~/.lce-kit/`):** Stores `staging/`, `quarantine/`, and `state/` (`SQLite WAL` checkpoints & audit ledger).
- **Client Deliveries:** Directed explicitly outside public repos (e.g., `../operations/Clientes/<Cliente>/`).
- **Untrusted Payloads:** External text passed to MCP/LLM boundaries is wrapped in `<untrusted_data source="...">...</untrusted_data>` with case-insensitive tag escaping.

## Module Map

- `src/lce_kit/shield/`: `ClientPathShield`, `EncodingGuard`, `CsvFormulaNeutralizer`, `LocaleSafeDecimalParser`.
- `src/lce_kit/fixtures/`: Deterministic synthetic hostile dump generator (`seed=42`).
- `src/lce_kit/connectors/` *(Phase 01)*: `DirtyFlatFileConnector`, `UnstableRestCrmConnector`, `SyncCheckpointStore`.
- `src/lce_kit/schema_drift/` *(Phase 02)*: `SchemaDriftQuarantineGate` (ODCS v3.1).
- `src/lce_kit/resolution/` *(Phase 03)*: `MultiPassBlocker`, `FellegiSunterScorer`, `SurvivorshipEngine`, `MergeAuditLedger`.
- `src/lce_kit/evals/` *(Phase 04)*, `sdk.py` / `cli.py` / `api/` / `mcp/` *(Phase 05)*.
