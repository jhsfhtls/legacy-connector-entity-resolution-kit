"""Resilient legacy connectors and durable SQLite WAL checkpointing."""

from lce_kit.connectors.checkpoint_store import SyncCheckpointStore
from lce_kit.connectors.exceptions import (
    AuthRefreshExhaustedError,
    CheckpointConflictError,
    ConnectorError,
    CursorLoopDetectedError,
    RateLimitExhaustedError,
    SimulatedCrashError,
)
from lce_kit.connectors.flat_file import DirtyFlatFileConnector, export_safe_csv
from lce_kit.connectors.models import (
    BatchCommitResult,
    CanonicalSourceRecord,
    CheckpointState,
    ConnectorBatch,
    SyncRunReport,
    compute_batch_sha256,
)
from lce_kit.connectors.rest_crm import (
    CrmPageResponse,
    CrmPageTransport,
    DeterministicHostileCrmTransport,
    FaultInjectionPlan,
    StaticRefreshingTokenProvider,
    TokenProvider,
    UnstableRestCrmConnector,
)

__all__ = [
    "AuthRefreshExhaustedError",
    "BatchCommitResult",
    "CanonicalSourceRecord",
    "CheckpointConflictError",
    "CheckpointState",
    "ConnectorBatch",
    "ConnectorError",
    "CrmPageResponse",
    "CrmPageTransport",
    "CursorLoopDetectedError",
    "DeterministicHostileCrmTransport",
    "DirtyFlatFileConnector",
    "FaultInjectionPlan",
    "RateLimitExhaustedError",
    "SimulatedCrashError",
    "StaticRefreshingTokenProvider",
    "SyncCheckpointStore",
    "SyncRunReport",
    "TokenProvider",
    "UnstableRestCrmConnector",
    "compute_batch_sha256",
    "export_safe_csv",
]
