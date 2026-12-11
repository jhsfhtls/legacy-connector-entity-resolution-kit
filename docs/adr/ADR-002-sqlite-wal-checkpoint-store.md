# ADR-002: SQLite WAL Atomic Checkpoint & Cursor Deduplication

- **Status:** Accepted | **Date:** 2026-12-11
- **Context:** Multi-hour REST CRM and chunked flat-file syncs face `HTTP 429`, `HTTP 401` mid-sync, duplicate cursor pages, and process crashes (`POP_T_190`).
- **Decision:** Persist checkpoints, batch SHA-256 digests, and committed `(source_id, source_record_id)` keys inside `SQLite WAL` (`~/.lce-kit/state/`) within a single ACID transaction per batch.
- **Consequences:** Crash recovery resumes from the last committed cursor with zero lost or duplicated records.
