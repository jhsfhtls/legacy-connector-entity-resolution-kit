"""Deterministic synthetic hostile legacy source fixtures (seed=42, zero PII)."""

from lce_kit.fixtures.hostile_generator import (
    GeneratedSourcesManifest,
    generate_dirty_legacy_sources,
)

__all__ = ["GeneratedSourcesManifest", "generate_dirty_legacy_sources"]
