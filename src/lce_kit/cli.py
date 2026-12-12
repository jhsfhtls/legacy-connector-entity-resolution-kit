"""Typer CLI `lce` delegating strictly to LegacyEntityResolutionKit."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated, Any, Literal

import typer

from lce_kit.resolution import ClusterNotFoundError
from lce_kit.schema_drift import ContractError
from lce_kit.sdk import LegacyEntityResolutionKit
from lce_kit.shield import HostilePayloadError, UnsafeClientPathError

app = typer.Typer(
    name="lce",
    no_args_is_help=True,
    help="Legacy Connector & Entity Resolution CLI.",
)


def _kit(home_dir: Path | None) -> LegacyEntityResolutionKit:
    return LegacyEntityResolutionKit(home_dir=home_dir)


def _emit(payload: dict[str, Any]) -> None:
    typer.echo(json.dumps(payload, indent=2, ensure_ascii=False))


def _handle_error(exc: Exception) -> typer.Exit:
    if isinstance(exc, UnsafeClientPathError):
        typer.echo(f"Security boundary violation: {exc}", err=True)
        return typer.Exit(code=2)
    typer.echo(f"Error: {exc}", err=True)
    return typer.Exit(code=1)


@app.command("ingest")
def cmd_ingest(
    source_id: Annotated[str, typer.Option("--source-id")],
    input_path: Annotated[Path, typer.Option("--input-path")],
    source_kind: Annotated[
        Literal["flat_file", "rest_crm_fixture"], typer.Option("--source-kind")
    ] = "flat_file",
    primary_key: Annotated[str | None, typer.Option("--primary-key")] = None,
    chunk_size: Annotated[int, typer.Option("--chunk-size")] = 50,
    home_dir: Annotated[Path | None, typer.Option("--home-dir")] = None,
) -> None:
    """Ingest a dirty flat file or CRM fixture with WAL checkpointing."""
    try:
        res = _kit(home_dir).ingest(
            source_id=source_id,
            input_path=input_path,
            source_kind=source_kind,
            primary_key=primary_key,
            chunk_size=chunk_size,
        )
        _emit(res)
    except (
        UnsafeClientPathError,
        HostilePayloadError,
        ContractError,
        ValueError,
        OSError,
    ) as exc:
        raise _handle_error(exc) from exc


@app.command("check-drift")
def cmd_check_drift(
    source_id: Annotated[str, typer.Option("--source-id")],
    batch_id: Annotated[str | None, typer.Option("--batch-id")] = None,
    home_dir: Annotated[Path | None, typer.Option("--home-dir")] = None,
) -> None:
    """Check ingested records against ODCS v3.1 contracts and quarantine drift."""
    try:
        _emit(_kit(home_dir).check_drift(source_id=source_id, batch_id=batch_id))
    except (UnsafeClientPathError, ContractError, ValueError) as exc:
        raise _handle_error(exc) from exc


@app.command("resolve")
def cmd_resolve(
    source_ids: Annotated[list[str] | None, typer.Option("--source-id")] = None,
    home_dir: Annotated[Path | None, typer.Option("--home-dir")] = None,
) -> None:
    """Resolve entities across ingested sources into GoldenRecords and audit ledger."""
    try:
        _emit(_kit(home_dir).resolve(source_ids=source_ids or None))
    except (UnsafeClientPathError, ContractError, ValueError) as exc:
        raise _handle_error(exc) from exc


@app.command("review-queue")
def cmd_review_queue(
    status: Annotated[
        Literal["pending", "approved", "rejected"], typer.Option("--status")
    ] = "pending",
    pair_id: Annotated[str | None, typer.Option("--pair-id")] = None,
    approve: Annotated[bool | None, typer.Option("--approve/--reject")] = None,
    note: Annotated[str, typer.Option("--note")] = "",
    home_dir: Annotated[Path | None, typer.Option("--home-dir")] = None,
) -> None:
    """List HITL steward review queue or approve/reject a candidate pair."""
    try:
        _emit(
            _kit(home_dir).review_queue(
                status=status, pair_id=pair_id, approve=approve, note=note
            )
        )
    except (UnsafeClientPathError, ClusterNotFoundError, ValueError) as exc:
        raise _handle_error(exc) from exc


@app.command("unmerge")
def cmd_unmerge(
    cluster_id: Annotated[str, typer.Argument()],
    reason: Annotated[str, typer.Option("--reason")] = "steward_unmerge",
    home_dir: Annotated[Path | None, typer.Option("--home-dir")] = None,
) -> None:
    """Reversibly unmerge an active cluster and restore exact source records."""
    try:
        _emit(_kit(home_dir).unmerge(cluster_id, reason=reason))
    except (UnsafeClientPathError, ClusterNotFoundError, ValueError) as exc:
        raise _handle_error(exc) from exc


@app.command("eval")
def cmd_eval(
    entity_count: Annotated[int, typer.Option("--entity-count")] = 2000,
    seed: Annotated[int, typer.Option("--seed")] = 42,
    unmerge_sample_size: Annotated[int, typer.Option("--unmerge-sample-size")] = 25,
    output_path: Annotated[Path | None, typer.Option("--output-path")] = None,
    home_dir: Annotated[Path | None, typer.Option("--home-dir")] = None,
) -> None:
    """Run deterministic ER benchmark and export C.O.R.E. evals JSON."""
    try:
        _emit(
            _kit(home_dir).run_eval(
                entity_count=entity_count,
                seed=seed,
                unmerge_sample_size=unmerge_sample_size,
                output_path=output_path,
            )
        )
    except (UnsafeClientPathError, ValueError) as exc:
        raise _handle_error(exc) from exc


def main() -> None:
    """Console entrypoint for `lce`."""
    app()
