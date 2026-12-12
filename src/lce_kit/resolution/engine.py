"""Orchestrating EntityResolutionEngine combining blocking, scoring, survivorship, and ledger."""

from __future__ import annotations

from collections.abc import Sequence

from lce_kit.connectors.models import CanonicalSourceRecord
from lce_kit.resolution.blocker import MultiPassBlocker
from lce_kit.resolution.ledger import MergeAuditLedger
from lce_kit.resolution.models import (
    DecisionTier,
    HitlReviewItem,
    MatchDecision,
    ResolutionRunResult,
    UnmergeResult,
    record_key,
)
from lce_kit.resolution.rules import SurvivorshipRules
from lce_kit.resolution.scorer import FellegiSunterScorer
from lce_kit.resolution.survivorship import SurvivorshipEngine


class EntityResolutionEngine:
    """Hybrid MDM Entity Resolution engine with reversible SQLite WAL lineage."""

    def __init__(
        self,
        rules: SurvivorshipRules,
        ledger: MergeAuditLedger,
        *,
        max_block_size: int = 50,
    ) -> None:
        self._rules = rules
        self._ledger = ledger
        self._blocker = MultiPassBlocker(rules.legal_suffixes, max_block_size=max_block_size)
        self._scorer = FellegiSunterScorer(rules)
        self._survivorship = SurvivorshipEngine(rules)

    def resolve(self, records: Sequence[CanonicalSourceRecord]) -> ResolutionRunResult:
        """Block, score, enqueue HITL pairs, build GoldenRecords, and commit to ledger."""
        candidates, stats = self._blocker.generate_candidates(records)
        decisions: list[MatchDecision] = []
        auto_merges: list[MatchDecision] = []
        hitl_enqueued: list[HitlReviewItem] = []

        for left_i, right_j in candidates:
            dec = self._scorer.score_pair(records[left_i], records[right_j])
            decisions.append(dec)
            if dec.decision_tier == DecisionTier.AUTO_MERGE:
                auto_merges.append(dec)
            elif dec.decision_tier == DecisionTier.HITL_STEWARD_REVIEW:
                hitl_enqueued.append(self._ledger.enqueue_hitl(dec))

        by_key = {record_key(r): r for r in records}
        golden_records = self._survivorship.build_clusters(records, auto_merges)
        if golden_records:
            self._ledger.record_merges_batch(
                [(g, [by_key[k] for k in g.member_keys]) for g in golden_records]
            )

        return ResolutionRunResult(
            blocking_stats=stats, decisions=tuple(decisions),
            golden_records=tuple(golden_records), hitl_enqueued=tuple(hitl_enqueued),
        )

    def unmerge(self, cluster_id: str, *, reason: str = "steward_unmerge") -> UnmergeResult:
        """Restore original pre-merge records for cluster_id."""
        return self._ledger.unmerge(cluster_id, reason=reason)
