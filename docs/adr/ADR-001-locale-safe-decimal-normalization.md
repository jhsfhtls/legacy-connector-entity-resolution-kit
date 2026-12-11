# ADR-001: Locale-Safe `DECIMAL(18,4)` Zero-Float Normalization

- **Status:** Accepted | **Date:** 2026-12-11
- **Context:** Legacy ERPs and spreadsheets mix Brazilian (`1.234,56`), US (`1,234.56`), accounting negative (`(500.00)`), currency prefixes (`R$`, `$`), and text sentinels (`N/A`, `-`). Binary `float` introduces rounding drift.
- **Decision:** All monetary/numeric parsing goes through `LocaleSafeDecimalParser` targeting `DECIMAL(18,4)` (`ROUND_HALF_EVEN`). Raw `float` and `bool` inputs are explicitly rejected (`DecimalParseError`); sentinels map deterministically to `None`.
- **Consequences:** Zero IEEE-754 precision loss across ingestion, survivorship, and evals.
