"""Unit and benchmark gate tests for ErBenchmarkSuite (6,000 noisy records, seed=42)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from lce_kit.evals import ErBenchmarkSuite
from lce_kit.resolution import SurvivorshipRules
from lce_kit.shield import ClientPathShield, UnsafeClientPathError


def _rules_path() -> Path:
    return Path(__file__).resolve().parents[2] / "catalog" / "survivorship_rules.yaml"


def test_er_benchmark_suite_6000_records_meets_ci_gates(tmp_path: Path) -> None:
    shield = ClientPathShield(home_dir=tmp_path / ".lce-kit")
    rules = SurvivorshipRules.from_yaml(_rules_path())
    suite = ErBenchmarkSuite(rules, shield)

    report = suite.run(entity_count=2000, seed=42, unmerge_sample_size=25)
    assert report.record_count == 6000
    assert report.blocking_reduction_rate >= 0.95
    assert report.pairwise_precision >= 0.97
    assert report.pairwise_recall >= 0.94
    assert report.unmerge_sampled_clusters == 25
    assert report.unmerge_exact_restoration_rate == 1.0
    assert report.hash_chain_verified is True
    assert report.cost_usd == 0.0
    assert report.passed is True

    exported = suite.export_core_eval_json(
        report, shield.staging_dir() / "er_eval_report.json"
    )
    payload = json.loads(exported.read_text(encoding="utf-8"))
    assert payload["mode"] == "deterministic"
    assert payload["model"] == "deterministic_local"
    assert payload["cost_usd"] == 0.0
    assert payload["adherence_rate"] == 1.0
    assert len(payload["cases"]) == 5
    assert all(c["status"] == "PASS" for c in payload["cases"])


def test_er_benchmark_determinism_and_path_shield(tmp_path: Path) -> None:
    rules = SurvivorshipRules.from_yaml(_rules_path())
    s1 = ErBenchmarkSuite(rules, ClientPathShield(home_dir=tmp_path / "h1"))
    s2 = ErBenchmarkSuite(rules, ClientPathShield(home_dir=tmp_path / "h2"))

    r1 = s1.run(entity_count=100, seed=42, unmerge_sample_size=5)
    r2 = s2.run(entity_count=100, seed=42, unmerge_sample_size=5)

    assert r1.blocking_reduction_rate == r2.blocking_reduction_rate
    assert r1.pairwise_precision == r2.pairwise_precision
    assert r1.pairwise_recall == r2.pairwise_recall
    assert r1.true_positives == r2.true_positives
    assert r1.false_positives == r2.false_positives
    assert r1.false_negatives == r2.false_negatives

    repo_root = Path(__file__).resolve().parents[2]
    with pytest.raises(UnsafeClientPathError):
        s1.export_core_eval_json(r1, repo_root / "leak_eval.json")
