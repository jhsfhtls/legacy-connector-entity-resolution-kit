"""ODCS v3.1 SchemaDriftQuarantineGate with PT-BR diagnostics (POP_T_074 / POP_T_181)."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime
from pathlib import Path

from lce_kit.connectors.models import CanonicalSourceRecord
from lce_kit.schema_drift.contracts import ContractRegistry
from lce_kit.schema_drift.models import (
    ColumnContract,
    ColumnType,
    DriftEventType,
    DriftIssue,
    DriftStatus,
    GateEvaluationResult,
    MultiSourceGateReport,
    QuarantinedRow,
    SourceContract,
)
from lce_kit.shield.decimal_parser import LocaleSafeDecimalParser
from lce_kit.shield.exceptions import DecimalParseError
from lce_kit.shield.path_shield import ClientPathShield

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_SAFE_NAME_RE = re.compile(r"[^A-Za-z0-9_.-]+")


def _safe_token(raw: str) -> str:
    cleaned = _SAFE_NAME_RE.sub("_", raw).strip("._")
    return cleaned or "batch"


def _summarize_pt_br(
    source_id: str,
    status: DriftStatus,
    accepted: int,
    quarantined: int,
    additive_cols: Sequence[str],
    issues: Sequence[DriftIssue],
) -> str:
    add_txt = f" Colunas aditivas: {', '.join(additive_cols)}." if additive_cols else ""
    err_msgs = [i.message_pt_br for i in issues if i.severity == "error"][:3]
    err_txt = f" Ocorrências: {' | '.join(err_msgs)}" if err_msgs else ""
    return (
        f"Fonte '{source_id}' avaliada com status {status.value}: "
        f"{accepted} registro(s) aceito(s), {quarantined} em quarentena.{add_txt}{err_txt}"
    )


class SchemaDriftQuarantineGate:
    """Validates batches against ODCS v3.1 contracts and isolates breaking drift."""

    def __init__(
        self,
        registry: ContractRegistry,
        shield: ClientPathShield,
        *,
        decimal_parser: LocaleSafeDecimalParser | None = None,
    ) -> None:
        self._registry = registry
        self._shield = shield
        self._decimal = decimal_parser or LocaleSafeDecimalParser()

    def evaluate_batch(
        self,
        source_id: str,
        records: Sequence[CanonicalSourceRecord],
        *,
        batch_id: str | None = None,
    ) -> GateEvaluationResult:
        """Evaluate a batch against its ODCS v3.1 contract without halting other sources."""
        contract = self._registry.get(source_id)
        if not records:
            diag = (
                f"Fonte '{source_id}' sem registros no lote: "
                "nenhuma quebra de contrato detectada."
            )
            return GateEvaluationResult(
                source_id=source_id,
                status=DriftStatus.EXACT_MATCH,
                accepted_records=(),
                quarantined_rows=(),
                additive_columns=(),
                issues=(),
                quarantine_artifact_path=None,
                diagnostic_pt_br=diag,
            )

        observed_cols: set[str] = set()
        for rec in records:
            observed_cols.update(rec.payload.keys())

        declared_map = {col.name: col for col in contract.columns}
        schema_issues, additive_cols = self._check_schema(contract, observed_cols, declared_map)
        schema_errors = [i for i in schema_issues if i.severity == "error"]

        if schema_errors:
            quarantined = tuple(
                QuarantinedRow(
                    row_index=idx,
                    record_id=rec.source_record_id,
                    raw_payload=dict(rec.payload),
                    issues=tuple(schema_errors),
                )
                for idx, rec in enumerate(records)
            )
            artifact = self._persist_quarantine(
                source_id, batch_id, DriftStatus.BREAKING_DRIFT, quarantined, schema_issues
            )
            diag = _summarize_pt_br(
                source_id,
                DriftStatus.BREAKING_DRIFT,
                0,
                len(quarantined),
                additive_cols,
                schema_issues,
            )
            return GateEvaluationResult(
                source_id=source_id,
                status=DriftStatus.BREAKING_DRIFT,
                accepted_records=(),
                quarantined_rows=quarantined,
                additive_columns=additive_cols,
                issues=tuple(schema_issues),
                quarantine_artifact_path=artifact,
                diagnostic_pt_br=diag,
            )

        accepted: list[CanonicalSourceRecord] = []
        quarantined_rows: list[QuarantinedRow] = []
        all_issues: list[DriftIssue] = list(schema_issues)

        for idx, rec in enumerate(records):
            row_issues = self._check_row(idx, rec.payload, contract.columns)
            if row_issues:
                all_issues.extend(row_issues)
                quarantined_rows.append(
                    QuarantinedRow(
                        row_index=idx,
                        record_id=rec.source_record_id,
                        raw_payload=dict(rec.payload),
                        issues=tuple(row_issues),
                    )
                )
            else:
                accepted.append(rec)

        quarantine_path: Path | None = None
        if quarantined_rows:
            status = DriftStatus.BREAKING_DRIFT
            quarantine_path = self._persist_quarantine(
                source_id, batch_id, status, quarantined_rows, all_issues
            )
        elif additive_cols:
            status = DriftStatus.SAFE_ADDITIVE_DRIFT
        else:
            status = DriftStatus.EXACT_MATCH

        diag = _summarize_pt_br(
            source_id, status, len(accepted), len(quarantined_rows), additive_cols, all_issues
        )
        return GateEvaluationResult(
            source_id=source_id,
            status=status,
            accepted_records=tuple(accepted),
            quarantined_rows=tuple(quarantined_rows),
            additive_columns=additive_cols,
            issues=tuple(all_issues),
            quarantine_artifact_path=quarantine_path,
            diagnostic_pt_br=diag,
        )

    def evaluate_multi_source(
        self,
        batches: Mapping[str, Sequence[CanonicalSourceRecord]],
        *,
        batch_id: str | None = None,
    ) -> MultiSourceGateReport:
        """Evaluate multiple sources independently; broken batches never block healthy ones."""
        results: dict[str, GateEvaluationResult] = {}
        healthy: list[str] = []
        quarantined_srcs: list[str] = []
        total_accepted = 0
        total_quarantined = 0

        for source_id, recs in batches.items():
            res = self.evaluate_batch(source_id, recs, batch_id=batch_id)
            results[source_id] = res
            total_accepted += len(res.accepted_records)
            total_quarantined += len(res.quarantined_rows)
            if res.status == DriftStatus.BREAKING_DRIFT:
                quarantined_srcs.append(source_id)
            else:
                healthy.append(source_id)

        return MultiSourceGateReport(
            results=results,
            healthy_sources=tuple(healthy),
            quarantined_sources=tuple(quarantined_srcs),
            total_accepted=total_accepted,
            total_quarantined=total_quarantined,
        )

    def _check_schema(
        self,
        contract: SourceContract,
        observed_cols: set[str],
        declared_map: Mapping[str, ColumnContract],
    ) -> tuple[list[DriftIssue], tuple[str, ...]]:
        issues: list[DriftIssue] = []
        for pk in contract.primary_key:
            if pk not in observed_cols:
                issues.append(
                    DriftIssue(
                        event_type=DriftEventType.MISSING_PRIMARY_KEY,
                        column=pk,
                        severity="error",
                        message_pt_br=f"Chave primária obrigatória '{pk}' ausente no lote.",
                    )
                )

        for col in contract.columns:
            if (
                not col.nullable
                and col.name not in observed_cols
                and col.name not in contract.primary_key
            ):
                issues.append(
                    DriftIssue(
                        event_type=DriftEventType.MISSING_REQUIRED_COLUMN,
                        column=col.name,
                        severity="error",
                        message_pt_br=f"Coluna obrigatória '{col.name}' ausente no lote.",
                    )
                )

        extras = tuple(sorted(observed_cols - set(declared_map)))
        for extra in extras:
            if contract.drift_policy.allow_additive_nullable_columns:
                issues.append(
                    DriftIssue(
                        event_type=DriftEventType.SAFE_ADDITIVE_EVOLUTION,
                        column=extra,
                        severity="warning",
                        message_pt_br=(
                            f"Evolução aditiva segura: coluna '{extra}' promovida com alerta."
                        ),
                    )
                )
            else:
                issues.append(
                    DriftIssue(
                        event_type=DriftEventType.DISALLOWED_ADDITIVE_COLUMN,
                        column=extra,
                        severity="error",
                        message_pt_br=(
                            f"Coluna aditiva não autorizada '{extra}' bloqueada pelo contrato."
                        ),
                    )
                )
        return issues, extras

    def _check_row(
        self,
        row_index: int,
        payload: Mapping[str, str | None],
        columns: Sequence[ColumnContract],
    ) -> list[DriftIssue]:
        issues: list[DriftIssue] = []
        for col in columns:
            val = payload.get(col.name)
            is_missing = val is None or val.strip() == ""
            if is_missing:
                if not col.nullable:
                    issues.append(
                        DriftIssue(
                            event_type=DriftEventType.NULLABILITY_VIOLATION,
                            column=col.name,
                            severity="error",
                            message_pt_br=(
                                f"Linha {row_index}: coluna '{col.name}' não permite nulo."
                            ),
                            row_index=row_index,
                        )
                    )
                continue

            if not self._matches_type(val, col.type):
                issues.append(
                    DriftIssue(
                        event_type=DriftEventType.INCOMPATIBLE_TYPE,
                        column=col.name,
                        severity="error",
                        message_pt_br=(
                            f"Linha {row_index}: valor inválido para tipo '{col.type}' "
                            f"na coluna '{col.name}'."
                        ),
                        row_index=row_index,
                        sample_value=val[:64] if val is not None else None,
                    )
                )
        return issues

    def _matches_type(self, value: str | None, expected: ColumnType) -> bool:
        if value is None:
            return True
        if expected == "string":
            return True
        if expected == "decimal_18_4":
            try:
                self._decimal.parse(value)
                return True
            except DecimalParseError:
                return False
        if expected == "email":
            return bool(_EMAIL_RE.fullmatch(value.strip()))
        try:
            date.fromisoformat(value.strip())
            return True
        except ValueError:
            return False

    def _persist_quarantine(
        self,
        source_id: str,
        batch_id: str | None,
        status: DriftStatus,
        quarantined_rows: Sequence[QuarantinedRow],
        issues: Sequence[DriftIssue],
    ) -> Path:
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        suffix = _safe_token(batch_id) if batch_id else stamp
        filename = f"{_safe_token(source_id)}_{suffix}.json"
        target = self._shield.resolve_safe_file(self._shield.quarantine_dir(), filename)
        artifact = {
            "source_id": source_id,
            "status": status.value,
            "quarantined_count": len(quarantined_rows),
            "generated_at_utc": datetime.now(UTC).isoformat(timespec="seconds"),
            "issues": [
                {
                    "event_type": i.event_type.value,
                    "column": i.column,
                    "severity": i.severity,
                    "row_index": i.row_index,
                    "message_pt_br": i.message_pt_br,
                }
                for i in issues
            ],
            "rows": [
                {
                    "row_index": row.row_index,
                    "record_id": row.record_id,
                    "raw_payload": row.raw_payload,
                    "errors": [err.message_pt_br for err in row.issues],
                }
                for row in quarantined_rows
            ],
        }
        encoded = (json.dumps(artifact, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
        target.write_bytes(encoded)
        return target
