"""Exceptions for resilient connectors and SQLite WAL checkpointing."""


class ConnectorError(Exception):
    """Base exception for legacy connector and checkpoint failures."""


class SimulatedCrashError(ConnectorError):
    """Raised intentionally in tests to simulate a mid-sync worker crash."""


class CheckpointConflictError(ConnectorError):
    """Raised when a cursor replays with a conflicting batch SHA-256 digest."""


class RateLimitExhaustedError(ConnectorError):
    """Raised when HTTP 429 retries exceed the configured per-page limit."""


class AuthRefreshExhaustedError(ConnectorError):
    """Raised when HTTP 401 token refreshes exceed the configured limit."""


class CursorLoopDetectedError(ConnectorError):
    """Raised when pagination repeats a cursor within the same sync run."""
