# legacy-connector-entity-resolution-kit

Open-Core Forward Deployed Engineer (FDE) engine for **hostile legacy ingestion (`cp1252`, `UTF-8 BOM`, `CWE-1236`, `HTTP 429/401`)**, **ODCS v3.1 schema drift quarantine**, and **reversible MDM entity resolution** (`Multi-Pass Blocking + Fellegi-Sunter + SQLite WAL SHA-256 MergeAuditLedger`).

## Architecture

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
    SURV --> LEDGER[("MergeAuditLedger SHA-256<br/>lce unmerge Reversible")]
    LEDGER --> SDK["LegacyEntityResolutionKit + ClientPathShield POP_T_154"]
    SDK --> IFACES["CLI lce | Python SDK | FastAPI 127.0.0.1:8080 | lce-mcp"]
```

## 4-Interface Parity (`SDK == CLI == REST == MCP`)

### 1. Python SDK (`LegacyEntityResolutionKit`)
```python
from pathlib import Path
from lce_kit import LegacyEntityResolutionKit

kit = LegacyEntityResolutionKit()
kit.ingest(source_id="erp_customers_csv", input_path=Path("~/.lce-kit/staging/erp_customers_cp1252.csv").expanduser())
kit.check_drift(source_id="erp_customers_csv")
res = kit.resolve()
kit.unmerge(res["golden_records"][0]["cluster_id"])
```

### 2. Typer CLI (`lce`)
```bash
python scripts/generate_dirty_legacy_sources.py --seed 42 --entity-count 30
lce ingest --source-id erp_customers_csv --input-path ~/.lce-kit/staging/synthetic/erp_customers_cp1252.csv
lce check-drift --source-id erp_customers_csv
lce resolve
lce review-queue --status pending
lce unmerge CLU-xxxxxxxxxxxx
lce eval --entity-count 2000 --seed 42
```

### 3. FastAPI REST (`127.0.0.1:8080`)
- `GET /health`
- `POST /api/v1/ingest`, `POST /api/v1/check-drift`, `POST /api/v1/resolve`
- `GET /api/v1/review-queue`, `POST /api/v1/review-queue/{pair_id}`
- `POST /api/v1/unmerge/{cluster_id}`, `POST /api/v1/eval`

### 4. Governed MCP (`lce-mcp`)
- `stdio` JSON-RPC 2.0 server exposing `lce_ingest`, `lce_check_drift`, `lce_resolve`, `lce_review_queue`, `lce_unmerge`, `lce_eval`, wrapping all tool outputs inside `<untrusted_data source="lce_mcp:...">` (`OWASP LLM01`).

## Deterministic Benchmark (`6,000` Noisy Records, `seed=42`, `USD 0.00`)

| Metric | Gate | Observed |
| :--- | :---: | :---: |
| `BlockingReductionRate` | `>= 95.0%` | **`99.97%`** |
| `PairwisePrecision` | `>= 0.97` | **`1.0000`** |
| `PairwiseRecall` | `>= 0.94` | **`0.9670`** |
| `UnmergeExactRestoration` | `100.0%` | **`100.0%`** |
| `HashChainVerified` | `True` | **`True`** |

## Security & C.O.R.E. Guardrails
- **Stateless (`POP_T_154`):** Zero real PII, credentials, or client dumps in git; `ClientPathShield` isolates state in `~/.lce-kit/` (`Exit 2` / `HTTP 403` on protected paths).
- **Hostile Input Hardening (`POP_T_175`):** Disguised binary rejection, `cp1252`/`utf-8-sig` decoding, `CWE-1236` formula neutralization, and zero-`float` `DECIMAL(18,4)` parsing.
- **Docs & ADRs:** See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) and `docs/adr/ADR-001..005`.
