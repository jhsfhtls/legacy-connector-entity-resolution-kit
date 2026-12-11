"""ODCS v3.1 YAML contract loader and registry."""

from __future__ import annotations

from pathlib import Path
from typing import Any, cast

import yaml

from lce_kit.schema_drift.models import ColumnContract, ColumnType, DriftPolicy, SourceContract

_VALID_COLUMN_TYPES = frozenset({"string", "decimal_18_4", "email", "iso_date"})


class ContractError(Exception):
    """Raised when an ODCS v3.1 contract file is invalid or incompatible."""


class ContractNotFoundError(ContractError):
    """Raised when no contract exists for the requested source_id."""


def _parse_policy(raw: Any, default: DriftPolicy | None = None) -> DriftPolicy:
    base = default or DriftPolicy()
    if not isinstance(raw, dict):
        return base
    return DriftPolicy(
        allow_additive_nullable_columns=bool(
            raw.get("allow_additive_nullable_columns", base.allow_additive_nullable_columns)
        ),
        quarantine_on_breaking_drift=bool(
            raw.get("quarantine_on_breaking_drift", base.quarantine_on_breaking_drift)
        ),
        quarantine_on_malformed_row=bool(
            raw.get("quarantine_on_malformed_row", base.quarantine_on_malformed_row)
        ),
    )


class ContractRegistry:
    """In-memory registry of ODCS v3.1 contracts loaded from YAML."""

    def __init__(self, contracts: dict[str, SourceContract]) -> None:
        self._contracts = dict(contracts)

    @classmethod
    def from_yaml(cls, path: Path) -> ContractRegistry:
        """Load and validate an ODCS v3.1 source_contracts.yaml catalog."""
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise ContractError("ODCS YAML root must be a mapping.")
        if str(raw.get("apiVersion", "")) != "v3.1.0":
            raise ContractError(f"Unsupported ODCS apiVersion: {raw.get('apiVersion')!r}")
        if str(raw.get("kind", "")) != "DataContract":
            raise ContractError(f"Unsupported ODCS kind: {raw.get('kind')!r}")

        global_policy = _parse_policy(raw.get("drift_policy"))
        raw_sources = raw.get("sources")
        if not isinstance(raw_sources, dict) or not raw_sources:
            raise ContractError("ODCS contract must define a non-empty 'sources' mapping.")

        parsed: dict[str, SourceContract] = {}
        for source_id, spec in raw_sources.items():
            if not isinstance(spec, dict):
                raise ContractError(f"Source {source_id!r} must be a mapping.")
            pks = tuple(str(k) for k in spec.get("primary_key", []))
            if not pks:
                raise ContractError(f"Source {source_id!r} must declare primary_key.")
            raw_cols = spec.get("columns", [])
            if not isinstance(raw_cols, list) or not raw_cols:
                raise ContractError(f"Source {source_id!r} must declare non-empty columns.")

            cols: list[ColumnContract] = []
            for col in raw_cols:
                col_type = str(col.get("type", ""))
                if col_type not in _VALID_COLUMN_TYPES:
                    raise ContractError(
                        f"Unsupported column type {col_type!r} in source {source_id!r}."
                    )
                cols.append(
                    ColumnContract(
                        name=str(col["name"]),
                        type=cast(ColumnType, col_type),
                        nullable=bool(col.get("nullable", True)),
                    )
                )
            policy = _parse_policy(spec.get("drift_policy"), default=global_policy)
            parsed[str(source_id)] = SourceContract(
                source_id=str(source_id),
                dataset=str(spec.get("dataset", source_id)),
                format=str(spec.get("format", "csv")),
                primary_key=pks,
                columns=tuple(cols),
                drift_policy=policy,
            )
        return cls(parsed)

    def get(self, source_id: str) -> SourceContract:
        """Return SourceContract for source_id or raise ContractNotFoundError."""
        contract = self._contracts.get(source_id)
        if contract is None:
            raise ContractNotFoundError(f"No ODCS v3.1 contract found for {source_id!r}.")
        return contract

    def source_ids(self) -> tuple[str, ...]:
        """Return sorted tuple of registered source identifiers."""
        return tuple(sorted(self._contracts))
