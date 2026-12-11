"""Models and exceptions for Entity Resolution, Survivorship, HITL, and MergeAuditLedger."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Literal

from lce_kit.connectors.models import CanonicalSourceRecord


class DecisionTier(StrEnum):
    """Fellegi-Sunter pair classification tier."""

    AUTO_MERGE = "AUTO_MERGE"
    HITL_STEWARD_REVIEW = "HITL_STEWARD_REVIEW"
    NON_MATCH = "NON_MATCH"


class LedgerIntegrityError(Exception):
    """Raised when SHA-256 hash-chain verification detects tampering."""


class ClusterNotFoundError(Exception):
    """Raised when attempting to unmerge a missing or already unmerged cluster."""


def record_key(rec: CanonicalSourceRecord) -> str:
    """Return canonical composite identifier '<source_id>:<source_record_id>'."""
    return f"{rec.source_id}:{rec.source_record_id}"


@dataclass(frozen=True)
class BlockingStats:
    """Multi-pass blocking reduction metrics."""

    total_records: int
    total_possible_pairs: int
    candidate_pairs_count: int
    reduction_rate: float


@dataclass(frozen=True)
class MatchDecision:
    """Explainable Fellegi-Sunter match decision for a candidate pair."""

    left_key: str
    right_key: str
    score: float
    feature_contributions: dict[str, float]
    decision_tier: DecisionTier


@dataclass(frozen=True)
class GoldenRecord:
    """Consolidated MDM record with per-attribute source lineage."""

    cluster_id: str
    member_keys: tuple[str, ...]
    attributes: dict[str, str | None]
    field_lineage: dict[str, str]


@dataclass(frozen=True)
class HitlReviewItem:
    """Ambiguous candidate pair queued in SQLite WAL for steward review."""

    pair_id: str
    left_key: str
    right_key: str
    score: float
    feature_contributions: dict[str, float]
    status: Literal["pending", "approved", "rejected"]
    reviewer_note: str


@dataclass(frozen=True)
class UnmergeResult:
    """Exact pre-merge records restored by reversible unmerge."""

    cluster_id: str
    restored_records: tuple[CanonicalSourceRecord, ...]
    audit_entry_hash: str


@dataclass(frozen=True)
class ResolutionRunResult:
    """End-to-end summary of an EntityResolutionEngine run."""

    blocking_stats: BlockingStats
    decisions: tuple[MatchDecision, ...]
    golden_records: tuple[GoldenRecord, ...]
    hitl_enqueued: tuple[HitlReviewItem, ...]
