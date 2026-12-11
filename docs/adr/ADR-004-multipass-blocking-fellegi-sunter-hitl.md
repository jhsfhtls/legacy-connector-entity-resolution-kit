# ADR-004: Multi-Pass Blocking, Fellegi-Sunter Scoring & HITL Queue

- **Status:** Accepted | **Date:** 2026-12-11
- **Context:** Pairwise comparison across ERP, CRM, and spreadsheets scales quadratically ($O(N^2)$) and black-box merges lack steward explainability.
- **Decision:** Generate candidate pairs via 3 complementary blocking passes (synthetic tax root, normalized legal name phonetic/trigrams, email domain + postal prefix) targeting `>= 95%` pair reduction, score with explainable Fellegi-Sunter log-odds, and route `[T_low, T_high)` pairs to a `SQLite WAL` HITL steward queue.
- **Consequences:** Sub-quadratic runtime and per-attribute match explanations.
