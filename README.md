# legacy-connector-entity-resolution-kit

> **Stateless Open-Core Forward Deployed Data Engine:** Hostile Legacy Ingestion (`cp1252`, `UTF-8 BOM`, `CWE-1236`, `HTTP 429/401`), `ODCS v3.1` Schema Drift Quarantine, and Reversible MDM Entity Resolution (`Python`, `SQLite WAL`, `FastAPI`, `MCP`).

---

## 1. Key Guarantees

- **Hostile Legacy Ingestion Hardening:** Safe `cp1252` / `utf-8-sig` decoding, disguised binary rejection, CSV formula injection neutralization (`CWE-1236`), strict `DECIMAL(18,4)` normalization (`0` binary `float`), and resumable `SQLite WAL` sync checkpoints across `HTTP 429/401` interruptions.
- **Schema Drift Quarantine (`ODCS v3.1`):** Declarative schema contracts validate incoming payloads before downstream processing, isolating breaking drift or malformed rows into an audited quarantine store (`~/.lce-kit/quarantine/`).
- **Reversible MDM Entity Resolution:** Multi-pass blocking (`99.97%` pair reduction on `6,000` synthetic records) combined with explainable Fellegi-Sunter log-odds scoring, Human-in-the-Loop (HITL) steward review queues, and a `SHA-256` hash-chained `MergeAuditLedger` supporting full unmerge restoration (`100.0%`).
- **Deterministic Offline Benchmarks (`seed=42`, `USD 0.00`):** Verified `1.0000` pairwise precision, `0.9670` pairwise recall, `100.0%` unmerge restoration, and intact `SHA-256` ledger hash chain.

---

## 2. Architecture

```mermaid
flowchart TD
    ERP["Hostile Flat-File (cp1252 / UTF-8 BOM / CWE-1236)"] --> CONN["Resilient Connectors (EncodingGuard + SQLite WAL)"]
    CRM["Unstable REST CRM (HTTP 429/401 + Duplicate Cursor)"] --> CONN
    CONN --> DRIFT{"SchemaDriftQuarantineGate (ODCS v3.1)"}
    DRIFT -- "Breaking Drift / Malformed" --> QUAR["Audited Quarantine (~/.lce-kit/quarantine/)"]
    DRIFT -- "Exact or Safe Additive" --> BLK["Multi-Pass Blocking (>= 95% Reduction)"]
    BLK --> FS["Fellegi-Sunter Scoring (Explainable Log-Odds)"]
    FS -- "[T_low, T_high)" --> HITL["HITL Steward Queue (SQLite WAL)"]
    FS -- ">= T_high" --> SURV["Survivorship Engine (GoldenRecord + DECIMAL 18,4)"]
    HITL -- "Approved" --> SURV
    SURV --> LEDGER[("MergeAuditLedger SHA-256 (Reversible Unmerge)")]
    LEDGER --> SDK["LegacyEntityResolutionKit (SDK | CLI | FastAPI | MCP)"]
```

---

## 3. Quickstart & Verification Gates

```bash
python -m venv .venv
source .venv/bin/activate  # Windows PowerShell: .\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"

pytest --cov=lce_kit -v
```

### 4-Interface Parity (`SDK == CLI == FastAPI == MCP`)

- **Python SDK (`LegacyEntityResolutionKit`):**
  ```python
  from pathlib import Path
  from lce_kit import LegacyEntityResolutionKit

  kit = LegacyEntityResolutionKit()
  kit.ingest(source_id="erp_customers_csv", input_path=Path("~/.lce-kit/staging/erp_customers_cp1252.csv").expanduser())
  kit.check_drift(source_id="erp_customers_csv")
  res = kit.resolve()
  kit.unmerge(res["golden_records"][0]["cluster_id"])
  ```
- **Typer CLI (`lce`):**
  ```bash
  python scripts/generate_dirty_legacy_sources.py --seed 42 --entity-count 30
  lce ingest --source-id erp_customers_csv --input-path ~/.lce-kit/staging/synthetic/erp_customers_cp1252.csv
  lce check-drift --source-id erp_customers_csv
  lce resolve
  lce review-queue --status pending
  lce unmerge CLU-xxxxxxxxxxxx
  lce eval --entity-count 2000 --seed 42
  ```
- **REST API (`FastAPI` bound to `127.0.0.1:8080`):** `GET /health`, `POST /api/v1/ingest`, `POST /api/v1/check-drift`, `POST /api/v1/resolve`, `GET /api/v1/review-queue`, `POST /api/v1/review-queue/{pair_id}`, `POST /api/v1/unmerge/{cluster_id}`, `POST /api/v1/eval`.
- **Governed MCP Server (`lce-mcp` stdio):** Exposes `lce_ingest`, `lce_check_drift`, `lce_resolve`, `lce_review_queue`, `lce_unmerge`, and `lce_eval`, wrapping tool outputs in `<untrusted_data>` envelopes.

---

## 4. Repository Map

| Path | Purpose |
| :--- | :--- |
| [`docs/`](docs/) | System architecture and ADRs covering normalization, checkpoints, ODCS v3.1 drift, Fellegi-Sunter blocking, and unmerge chains |
| [`catalog/`](catalog/) | Declarative `source_contracts.yaml` and `survivorship_rules.yaml` configurations |
| [`src/lce_kit/`](src/lce_kit/) | Core connectors, schema drift quarantine, entity resolution, ledger, SDK, CLI, FastAPI, and `lce-mcp` |
| [`scripts/`](scripts/) & [`tests/`](tests/) | Environment bootstrap, synthetic dirty-data generator, and automated unit/integration suite |

---

## 5. Stateless Design & Security

- Zero real PII, credentials, or production extracts are committed in version control; runtime state isolates inside `~/.lce-kit/` guarded by path validation.
- Strict fail-closed input sanitization prevents spreadsheet formula injection (`CWE-1236`), silent encoding corruption, and floating-point rounding drift.
