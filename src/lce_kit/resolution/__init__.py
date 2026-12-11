"""Hybrid Entity Resolution, Survivorship, HITL Queue, and Reversible MergeAuditLedger."""

from lce_kit.resolution.blocker import (
    MultiPassBlocker,
    extract_email_domain,
    normalize_legal_name,
    normalize_postal,
    normalize_tax_root,
)
from lce_kit.resolution.engine import EntityResolutionEngine
from lce_kit.resolution.ledger import GENESIS_HASH, MergeAuditLedger
from lce_kit.resolution.models import (
    BlockingStats,
    ClusterNotFoundError,
    DecisionTier,
    GoldenRecord,
    HitlReviewItem,
    LedgerIntegrityError,
    MatchDecision,
    ResolutionRunResult,
    UnmergeResult,
    record_key,
)
from lce_kit.resolution.rules import FeatureWeight, SurvivorshipRules
from lce_kit.resolution.scorer import FellegiSunterScorer, jaro_winkler, token_jaccard
from lce_kit.resolution.survivorship import SurvivorshipEngine

__all__ = [
    "GENESIS_HASH",
    "BlockingStats",
    "ClusterNotFoundError",
    "DecisionTier",
    "EntityResolutionEngine",
    "FeatureWeight",
    "FellegiSunterScorer",
    "GoldenRecord",
    "HitlReviewItem",
    "LedgerIntegrityError",
    "MatchDecision",
    "MergeAuditLedger",
    "MultiPassBlocker",
    "ResolutionRunResult",
    "SurvivorshipEngine",
    "SurvivorshipRules",
    "UnmergeResult",
    "extract_email_domain",
    "jaro_winkler",
    "normalize_legal_name",
    "normalize_postal",
    "normalize_tax_root",
    "record_key",
    "token_jaccard",
]
