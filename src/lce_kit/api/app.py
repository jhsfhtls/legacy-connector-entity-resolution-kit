"""FastAPI REST gateway `/api/v1/*` bound to 127.0.0.1:8080 by default."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from lce_kit.resolution import ClusterNotFoundError
from lce_kit.schema_drift import ContractNotFoundError
from lce_kit.sdk import LegacyEntityResolutionKit
from lce_kit.shield import HostilePayloadError, UnsafeClientPathError

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8080


class IngestRequest(BaseModel):
    source_id: str
    input_path: Path
    source_kind: Literal["flat_file", "rest_crm_fixture"] = "flat_file"
    primary_key: str | None = None
    chunk_size: int = 50


class DriftCheckRequest(BaseModel):
    source_id: str
    batch_id: str | None = None


class ResolveRequest(BaseModel):
    source_ids: list[str] | None = None


class ReviewResolveRequest(BaseModel):
    approve: bool
    note: str = ""


class UnmergeRequest(BaseModel):
    reason: str = "steward_unmerge"


class EvalRequest(BaseModel):
    entity_count: int = 2000
    seed: int = 42
    unmerge_sample_size: int = 25
    output_path: Path | None = None


def create_app(kit: LegacyEntityResolutionKit | None = None) -> FastAPI:
    """Create FastAPI application delegating to LegacyEntityResolutionKit."""
    service = kit or LegacyEntityResolutionKit()
    api = FastAPI(title="legacy-connector-entity-resolution-kit", version="0.1.0")

    @api.exception_handler(UnsafeClientPathError)
    async def _shield_handler(_req: Request, exc: UnsafeClientPathError) -> JSONResponse:
        return JSONResponse(status_code=403, content={"detail": str(exc)})

    @api.exception_handler(ClusterNotFoundError)
    async def _cluster_handler(_req: Request, exc: ClusterNotFoundError) -> JSONResponse:
        return JSONResponse(status_code=404, content={"detail": str(exc)})

    @api.exception_handler(ContractNotFoundError)
    async def _contract_handler(_req: Request, exc: ContractNotFoundError) -> JSONResponse:
        return JSONResponse(status_code=404, content={"detail": str(exc)})

    @api.exception_handler(HostilePayloadError)
    async def _hostile_handler(_req: Request, exc: HostilePayloadError) -> JSONResponse:
        return JSONResponse(status_code=400, content={"detail": str(exc)})

    @api.exception_handler(ValueError)
    async def _value_handler(_req: Request, exc: ValueError) -> JSONResponse:
        return JSONResponse(status_code=400, content={"detail": str(exc)})

    @api.exception_handler(FileNotFoundError)
    async def _fnf_handler(_req: Request, exc: FileNotFoundError) -> JSONResponse:
        return JSONResponse(status_code=400, content={"detail": str(exc)})

    @api.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "version": "0.1.0"}

    @api.post("/api/v1/ingest")
    def ingest(req: IngestRequest) -> dict[str, Any]:
        return service.ingest(
            source_id=req.source_id,
            input_path=req.input_path,
            source_kind=req.source_kind,
            primary_key=req.primary_key,
            chunk_size=req.chunk_size,
        )

    @api.post("/api/v1/check-drift")
    def check_drift(req: DriftCheckRequest) -> dict[str, Any]:
        return service.check_drift(source_id=req.source_id, batch_id=req.batch_id)

    @api.post("/api/v1/resolve")
    def resolve(req: ResolveRequest) -> dict[str, Any]:
        return service.resolve(source_ids=req.source_ids)

    @api.get("/api/v1/review-queue")
    def list_review_queue(
        status: Literal["pending", "approved", "rejected"] = "pending",
    ) -> dict[str, Any]:
        return service.review_queue(status=status)

    @api.post("/api/v1/review-queue/{pair_id}")
    def resolve_review_item(pair_id: str, req: ReviewResolveRequest) -> dict[str, Any]:
        return service.review_queue(pair_id=pair_id, approve=req.approve, note=req.note)

    @api.post("/api/v1/unmerge/{cluster_id}")
    def unmerge(cluster_id: str, req: UnmergeRequest) -> dict[str, Any]:
        return service.unmerge(cluster_id, reason=req.reason)

    @api.post("/api/v1/eval")
    def run_eval(req: EvalRequest) -> dict[str, Any]:
        return service.run_eval(
            entity_count=req.entity_count,
            seed=req.seed,
            unmerge_sample_size=req.unmerge_sample_size,
            output_path=req.output_path,
        )

    return api


def serve(host: str = DEFAULT_HOST, port: int = DEFAULT_PORT) -> None:  # pragma: no cover
    """Start Uvicorn server bound by default to 127.0.0.1:8080."""
    uvicorn.run(create_app(), host=host, port=port)
