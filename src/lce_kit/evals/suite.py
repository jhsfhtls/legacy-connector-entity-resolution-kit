"""Deterministic ER benchmark runner and C.O.R.E. evals JSON exporter."""

from __future__ import annotations

import json
import time
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from itertools import combinations
from pathlib import Path

from lce_kit.connectors.models import CanonicalSourceRecord
from lce_kit.evals.dataset import build_er_benchmark_dataset
from lce_kit.resolution.engine import EntityResolutionEngine
from lce_kit.resolution.ledger import MergeAuditLedger
from lce_kit.resolution.models import GoldenRecord, record_key
from lce_kit.resolution.rules import SurvivorshipRules
from lce_kit.shield.path_shield import ClientPathShield


@dataclass(frozen=True)
class BenchmarkThresholds:
    """Blocking CI acceptance gates for deterministic Entity Resolution."""

    min_blocking_reduction: float = 0.95
    min_precision: float = 0.97
    min_recall: float = 0.94
    min_unmerge_restoration: float = 1.0


@dataclass(frozen=True)
class ErBenchmarkReport:
    """Quantitative metrics from an offline deterministic ER benchmark run."""

    seed: int
    entity_count: int
    record_count: int
    total_possible_pairs: int
    candidate_pairs_count: int
    blocking_reduction_rate: float
    true_positives: int
    false_positives: int
    false_negatives: int
    pairwise_precision: float
    pairwise_recall: float
    pairwise_f1: float
    unmerge_sampled_clusters: int
    unmerge_exact_restoration_rate: float
    hash_chain_verified: bool
    cost_usd: float
    duration_seconds: float
    passed: bool


def _pairs_from_clusters(groups: Sequence[Sequence[str]]) -> set[tuple[str, str]]:
    pairs: set[tuple[str, str]] = set()
    for members in groups:
        ordered = sorted(members)
        for left, right in combinations(ordered, 2):
            pairs.add((left, right))
    return pairs


class ErBenchmarkSuite:
    """Evaluates blocking, precision, recall, and 100% unmerge restoration offline."""

    def __init__(
        self,
        rules: SurvivorshipRules,
        shield: ClientPathShield,
        *,
        thresholds: BenchmarkThresholds | None = None,
    ) -> None:
        self._rules = rules
        self._shield = shield
        self._thresholds = thresholds or BenchmarkThresholds()

    def run(
        self,
        *,
        entity_count: int = 2000,
        seed: int = 42,
        unmerge_sample_size: int = 25,
    ) -> ErBenchmarkReport:
        """Execute deterministic ER benchmark and verify reversible unmerge."""
        t0 = time.perf_counter()
        dataset = build_er_benchmark_dataset(entity_count=entity_count, seed=seed)
        by_key: dict[str, CanonicalSourceRecord] = {
            record_key(rec): rec for rec in dataset.records
        }

        db_path = self._shield.resolve_safe_file(
            self._shield.state_dir(), f"er_bench_{seed}_{entity_count}.db"
        )
        for suffix in ("", "-wal", "-shm"):
            stale = Path(f"{db_path}{suffix}")
            if stale.exists():
                stale.unlink()

        with MergeAuditLedger(db_path, self._shield) as ledger:
            engine = EntityResolutionEngine(self._rules, ledger)
            res = engine.resolve(dataset.records)

            predicted_pairs = _pairs_from_clusters(
                [list(g.member_keys) for g in res.golden_records]
            )
            truth_groups: dict[int, list[str]] = defaultdict(list)
            for k, eid in dataset.ground_truth_entity_by_key.items():
                truth_groups[eid].append(k)
            truth_pairs = _pairs_from_clusters(list(truth_groups.values()))

            tp = len(predicted_pairs & truth_pairs)
            fp = len(predicted_pairs - truth_pairs)
            fn = len(truth_pairs - predicted_pairs)
            precision = tp / (tp + fp) if (tp + fp) else 1.0
            recall = tp / (tp + fn) if (tp + fn) else 1.0
            f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) else 0.0

            sampled: list[GoldenRecord] = list(res.golden_records[:unmerge_sample_size])
            exact_ok = 0
            for golden in sampled:
                unmerged = engine.unmerge(golden.cluster_id, reason="benchmark_eval")
                expected = tuple(sorted((by_key[k] for k in golden.member_keys), key=record_key))
                if unmerged.restored_records == expected:
                    exact_ok += 1
            unmerge_rate = (exact_ok / len(sampled)) if sampled else 1.0
            chain_ok, _ = ledger.verify_chain()

        elapsed = round(time.perf_counter() - t0, 4)
        th = self._thresholds
        passed = (
            res.blocking_stats.reduction_rate >= th.min_blocking_reduction
            and precision >= th.min_precision
            and recall >= th.min_recall
            and unmerge_rate >= th.min_unmerge_restoration
            and chain_ok
        )
        return ErBenchmarkReport(
            seed=seed,
            entity_count=entity_count,
            record_count=len(dataset.records),
            total_possible_pairs=res.blocking_stats.total_possible_pairs,
            candidate_pairs_count=res.blocking_stats.candidate_pairs_count,
            blocking_reduction_rate=round(res.blocking_stats.reduction_rate, 6),
            true_positives=tp,
            false_positives=fp,
            false_negatives=fn,
            pairwise_precision=round(precision, 6),
            pairwise_recall=round(recall, 6),
            pairwise_f1=round(f1, 6),
            unmerge_sampled_clusters=len(sampled),
            unmerge_exact_restoration_rate=round(unmerge_rate, 6),
            hash_chain_verified=chain_ok,
            cost_usd=0.0,
            duration_seconds=elapsed,
            passed=passed,
        )

    def to_core_eval_payload(self, report: ErBenchmarkReport) -> dict[str, object]:
        """Serialize benchmark metrics into a ../core/scripts/evals/engine.py compatible payload."""
        th = self._thresholds
        checks = [
            (
                "ER_BLOCKING_REDUCTION",
                "Multi-Pass Blocking Reduction >= 95%",
                report.blocking_reduction_rate >= th.min_blocking_reduction,
                f"blocking_reduction_rate={report.blocking_reduction_rate:.4f}",
            ),
            (
                "ER_PAIRWISE_PRECISION",
                "Pairwise Precision >= 0.97",
                report.pairwise_precision >= th.min_precision,
                f"pairwise_precision={report.pairwise_precision:.4f}",
            ),
            (
                "ER_PAIRWISE_RECALL",
                "Pairwise Recall >= 0.94",
                report.pairwise_recall >= th.min_recall,
                f"pairwise_recall={report.pairwise_recall:.4f}",
            ),
            (
                "ER_UNMERGE_RESTORATION",
                "Reversible Unmerge Exact Restoration == 100%",
                report.unmerge_exact_restoration_rate >= th.min_unmerge_restoration,
                f"unmerge_exact_restoration_rate={report.unmerge_exact_restoration_rate:.4f}",
            ),
            (
                "ER_HASH_CHAIN_INTEGRITY",
                "MergeAuditLedger SHA-256 Hash-Chain Integrity",
                report.hash_chain_verified,
                f"hash_chain_verified={report.hash_chain_verified}",
            ),
        ]
        passed_cases = sum(1 for _, _, ok, _ in checks if ok)
        return {
            "mode": "deterministic",
            "model": "deterministic_local",
            "cost_usd": report.cost_usd,
            "total_cases": len(checks),
            "passed_cases": passed_cases,
            "adherence_rate": round(passed_cases / len(checks), 4),
            "metrics": {
                "seed": report.seed,
                "entity_count": report.entity_count,
                "record_count": report.record_count,
                "blocking_reduction_rate": report.blocking_reduction_rate,
                "pairwise_precision": report.pairwise_precision,
                "pairwise_recall": report.pairwise_recall,
                "pairwise_f1": report.pairwise_f1,
                "unmerge_exact_restoration_rate": report.unmerge_exact_restoration_rate,
                "duration_seconds": report.duration_seconds,
            },
            "cases": [
                {
                    "id": cid,
                    "name": cname,
                    "rule_target": "legacy_entity_resolution_benchmark",
                    "score": 1.0 if ok else 0.0,
                    "status": "PASS" if ok else "FAIL",
                    "diagnostic": diag,
                }
                for cid, cname, ok, diag in checks
            ],
        }

    def export_core_eval_json(self, report: ErBenchmarkReport, output_path: Path) -> Path:
        """Write C.O.R.E. evals JSON report strictly outside protected repositories."""
        safe = self._shield.assert_safe_output_path(output_path)
        safe.parent.mkdir(parents=True, exist_ok=True)
        payload = self.to_core_eval_payload(report)
        safe.write_bytes((json.dumps(payload, indent=2) + "\n").encode("utf-8"))
        return safe
