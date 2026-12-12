"""Governed stdio MCP server `lce-mcp` with <untrusted_data> containment (OWASP LLM01)."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from lce_kit.sdk import LegacyEntityResolutionKit
from lce_kit.shield import wrap_untrusted_data

_TOOLS: tuple[dict[str, Any], ...] = (
    {
        "name": "lce_ingest",
        "description": "Ingest flat-file or REST CRM fixture into SQLite WAL checkpoint store.",
        "inputSchema": {"type": "object", "required": ["source_id", "input_path"]},
    },
    {
        "name": "lce_check_drift",
        "description": "Validate ingested batch against ODCS v3.1 contract and quarantine drift.",
        "inputSchema": {"type": "object", "required": ["source_id"]},
    },
    {
        "name": "lce_resolve",
        "description": "Run Multi-Pass Blocking, Fellegi-Sunter scoring, and GoldenRecord merge.",
        "inputSchema": {"type": "object"},
    },
    {
        "name": "lce_review_queue",
        "description": "List or resolve HITL steward review queue items.",
        "inputSchema": {"type": "object"},
    },
    {
        "name": "lce_unmerge",
        "description": "Reversibly unmerge an active cluster and restore exact source records.",
        "inputSchema": {"type": "object", "required": ["cluster_id"]},
    },
    {
        "name": "lce_eval",
        "description": "Execute deterministic offline ER benchmark and export C.O.R.E. eval JSON.",
        "inputSchema": {"type": "object"},
    },
)


class LceMcpServer:
    """JSON-RPC 2.0 MCP server delegating to LegacyEntityResolutionKit."""

    def __init__(self, kit: LegacyEntityResolutionKit | None = None) -> None:
        self._kit = kit or LegacyEntityResolutionKit()

    def handle_request(self, request: dict[str, Any]) -> dict[str, Any]:
        """Dispatch a JSON-RPC 2.0 MCP request."""
        req_id = request.get("id")
        method = str(request.get("method", ""))
        params = request.get("params") or {}

        if method == "initialize":
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "protocolVersion": "2024-11-05",
                    "serverInfo": {"name": "lce-mcp", "version": "0.1.0"},
                    "capabilities": {"tools": {}},
                },
            }
        if method == "tools/list":
            return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": list(_TOOLS)}}
        if method == "tools/call":
            name = str(params.get("name", ""))
            args = dict(params.get("arguments") or {})
            try:
                raw_res = self._dispatch_tool(name, args)
                wrapped = wrap_untrusted_data(
                    json.dumps(raw_res, ensure_ascii=False),
                    source=f"lce_mcp:{name}",
                )
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {"content": [{"type": "text", "text": wrapped}], "isError": False},
                }
            except Exception as exc:
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "content": [{"type": "text", "text": f"Error: {exc}"}],
                        "isError": True,
                    },
                }
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": -32601, "message": f"Method not found: {method}"},
        }

    def _dispatch_tool(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        if name == "lce_ingest":
            return self._kit.ingest(
                source_id=str(args["source_id"]),
                input_path=Path(str(args["input_path"])),
                source_kind=args.get("source_kind", "flat_file"),
                primary_key=args.get("primary_key"),
                chunk_size=int(args.get("chunk_size", 50)),
            )
        if name == "lce_check_drift":
            return self._kit.check_drift(
                source_id=str(args["source_id"]),
                batch_id=args.get("batch_id"),
            )
        if name == "lce_resolve":
            return self._kit.resolve(source_ids=args.get("source_ids"))
        if name == "lce_review_queue":
            return self._kit.review_queue(
                status=args.get("status", "pending"),
                pair_id=args.get("pair_id"),
                approve=args.get("approve"),
                note=str(args.get("note", "")),
            )
        if name == "lce_unmerge":
            return self._kit.unmerge(
                str(args["cluster_id"]),
                reason=str(args.get("reason", "steward_unmerge")),
            )
        if name == "lce_eval":
            out = args.get("output_path")
            return self._kit.run_eval(
                entity_count=int(args.get("entity_count", 2000)),
                seed=int(args.get("seed", 42)),
                unmerge_sample_size=int(args.get("unmerge_sample_size", 25)),
                output_path=Path(str(out)) if out is not None else None,
            )
        raise ValueError(f"Unknown MCP tool: {name!r}")


def main() -> None:  # pragma: no cover
    """Run governed stdio JSON-RPC loop for lce-mcp."""
    server = LceMcpServer()
    for line in sys.stdin:
        text = line.strip()
        if not text:
            continue
        response = server.handle_request(json.loads(text))
        sys.stdout.write(json.dumps(response, ensure_ascii=False) + "\n")
        sys.stdout.flush()
