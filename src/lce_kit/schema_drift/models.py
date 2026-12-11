"""Models and enums for ODCS v3.1 schema drift detection and quarantine."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Literal

from lce_kit.connectors.models import CanonicalSourceRecord

ColumnType = Literal["string", "decimal_18_4", "email", "iso_date"]


class DriftStatus(StrEnum):
    """Batch-level schema contract outcome."""

    EXACT_MATCH = "EXACT_MATCH"
    SAFE_ADDITIVE_DRIFT = "SAFE_ADDITIVE_DRIFT"
    BREAKING_DRIFT = "BREAKING_DRIFT"


class DriftEventType(StrEnum):
    """Granular ODCS v3.1 drift and data-quality violation events."""

    SAFE_ADDITIVE_EVOLUTION = "SAFE_ADDITIVE_EVOLUTION"
    MISSING_PRIMARY_KEY = "MISSING_PRIMARY_KEY"
    MISSING_REQUIRED_COLUMN = "MISSING_REQUIRED_COLUMN"
    DISALLOWED_ADDITIVE_COLUMN = "DISALLOWED_ADDITIVE_COLUMN"
    INCOMPATIBLE_TYPE = "INCOMPATIBLE_TYPE"
    NULLABILITY_VIOLATION = "NULLABILITY_VIOLATION"


@dataclass(frozen=True)
class ColumnContract:
    """Single declared column inside an ODCS v3.1 source contract."""

    name: str
    type: ColumnType
    nullable: bool


@dataclass(frozen=True)
class DriftPolicy:
    """Contract evolution and quarantine enforcement policy."""

    allow_additive_nullable_columns: bool = True
    quarantine_on_breaking_drift: bool = True
    quarantine_on_malformed_row: bool = True


@dataclass(frozen=True)
class SourceContract:
    """ODCS v3.1 contract specification for one legacy source."""

    source_id: str
    dataset: str
    format: str
    primary_key: tuple[str, ...]
    columns: tuple[ColumnContract, ...]
    drift_policy: DriftPolicy


@dataclass(frozen=True)
class DriftIssue:
    """Explainable drift or quality finding with PT-BR diagnostic."""

    event_type: DriftEventType
    column: str | None
    severity: Literal["warning", "error"]
    message_pt_br: str
    row_index: int | None = None
    sample_value: str | None = None


@dataclass(frozen=True)
class QuarantinedRow:
    """Isolated record diverted to quarantine without halting healthy sources."""

    row_index: int
    record_id: str | None
    raw_payload: dict[str, str | None]
    issues: tuple[DriftIssue, ...]


@dataclass(frozen=True)
class GateEvaluationResult:
    """Outcome of SchemaDriftQuarantineGate for a single source batch."""

    source_id: str
    status: DriftStatus
    accepted_records: tuple[CanonicalSourceRecord, ...]
    quarantined_rows: tuple[QuarantinedRow, ...]
    additive_columns: tuple[str, ...]
    issues: tuple[DriftIssue, ...]
    quarantine_artifact_path: Path | None
    diagnostic_pt_br: str


@dataclass(frozen=True)
class MultiSourceGateReport:
    """Aggregated non-blocking report across multiple legacy sources."""

    results: dict[str, GateEvaluationResult]
    healthy_sources: tuple[str, ...]
    quarantined_sources: tuple[str, ...]
    total_accepted: int
    total_quarantined: int
