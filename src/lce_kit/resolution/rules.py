"""YAML loader for survivorship rules, Fellegi-Sunter weights, and thresholds."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import yaml


@dataclass(frozen=True)
class FeatureWeight:
    """Log-odds match weight and mismatch penalty for a single comparison feature."""

    match_weight: float
    mismatch_penalty: float


@dataclass(frozen=True)
class SurvivorshipRules:
    """Declarative ER thresholds, weights, legal suffixes, and source priorities."""

    t_low: float
    t_high: float
    legal_suffixes: tuple[str, ...]
    weights: dict[str, FeatureWeight]
    source_priority: dict[str, tuple[str, ...]]

    @classmethod
    def from_yaml(cls, path: Path) -> SurvivorshipRules:
        """Load and validate catalog/survivorship_rules.yaml."""
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise ValueError("survivorship_rules.yaml root must be a mapping.")
        thresholds = raw.get("thresholds", {})
        t_low = float(thresholds["t_low"])
        t_high = float(thresholds["t_high"])
        if not (0.0 <= t_low < t_high <= 1.0):
            raise ValueError(f"Invalid thresholds: t_low={t_low}, t_high={t_high}")

        suffixes = tuple(str(s).strip().lower() for s in raw.get("legal_suffixes", []))
        weights = {
            str(name): FeatureWeight(
                match_weight=float(cfg["match_weight"]),
                mismatch_penalty=float(cfg["mismatch_penalty"]),
            )
            for name, cfg in raw.get("fellegi_sunter_weights", {}).items()
        }
        priority = {
            str(attr): tuple(str(src) for src in srcs)
            for attr, srcs in raw.get("source_priority", {}).items()
        }
        return cls(
            t_low=t_low, t_high=t_high, legal_suffixes=suffixes,
            weights=weights, source_priority=priority,
        )
