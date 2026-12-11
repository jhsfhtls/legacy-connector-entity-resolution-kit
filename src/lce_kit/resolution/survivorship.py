"""Declarative GoldenRecord survivorship engine."""

from __future__ import annotations

import hashlib
from collections import defaultdict
from collections.abc import Sequence

from lce_kit.connectors.models import CanonicalSourceRecord
from lce_kit.resolution.models import GoldenRecord, MatchDecision, record_key
from lce_kit.resolution.rules import SurvivorshipRules


class SurvivorshipEngine:
    """Clusters AUTO_MERGE pairs and resolves winning field values declaratively."""

    def __init__(self, rules: SurvivorshipRules) -> None:
        self._rules = rules

    def build_clusters(
        self,
        records: Sequence[CanonicalSourceRecord],
        auto_merges: Sequence[MatchDecision],
    ) -> list[GoldenRecord]:
        """Build GoldenRecord clusters (>= 2 members) with per-field lineage."""
        by_key = {record_key(r): r for r in records}
        parent: dict[str, str] = {k: k for k in by_key}

        def find(x: str) -> str:
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        for dec in auto_merges:
            if dec.left_key in parent and dec.right_key in parent:
                rl, rr = find(dec.left_key), find(dec.right_key)
                if rl != rr:
                    if rl < rr:
                        parent[rr] = rl
                    else:
                        parent[rl] = rr

        groups: dict[str, list[CanonicalSourceRecord]] = defaultdict(list)
        for key, rec in by_key.items():
            groups[find(key)].append(rec)

        golden_list: list[GoldenRecord] = []
        for members in groups.values():
            if len(members) < 2:
                continue
            sorted_members = sorted(members, key=record_key)
            member_keys = tuple(record_key(m) for m in sorted_members)
            digest = hashlib.sha256("|".join(member_keys).encode("utf-8")).hexdigest()[:12]
            cluster_id = f"CLU-{digest}"
            attrs, lineage = self._merge_attributes(sorted_members)
            golden_list.append(
                GoldenRecord(cluster_id, member_keys, attrs, lineage)
            )
        return sorted(golden_list, key=lambda g: g.cluster_id)

    def _merge_attributes(
        self, members: Sequence[CanonicalSourceRecord]
    ) -> tuple[dict[str, str | None], dict[str, str]]:
        all_attrs = sorted({k for m in members for k in m.payload})
        attributes: dict[str, str | None] = {}
        lineage: dict[str, str] = {}

        for attr in all_attrs:
            priority = self._rules.source_priority.get(attr, ())
            candidates = [
                m for m in members if m.payload.get(attr) not in (None, "")
            ]
            if not candidates:
                attributes[attr] = None
                continue

            def _rank(
                rec: CanonicalSourceRecord, prio: tuple[str, ...] = priority
            ) -> tuple[int, str, str]:
                src_rank = prio.index(rec.source_id) if rec.source_id in prio else len(prio)
                updated = rec.payload.get("updated_at") or ""
                # Lower src_rank wins; invert updated_at via descending order using char negation
                inv_date = "".join(chr(255 - ord(c)) for c in updated[:10])
                return (src_rank, inv_date, record_key(rec))

            winner = min(candidates, key=_rank)
            attributes[attr] = winner.payload.get(attr)
            lineage[attr] = record_key(winner)
        return attributes, lineage
