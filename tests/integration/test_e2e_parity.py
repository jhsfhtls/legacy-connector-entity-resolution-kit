"""E2E 4-interface parity (SDK == CLI == REST == MCP) and security mapping tests."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from typer.testing import CliRunner

from lce_kit import LegacyEntityResolutionKit
from lce_kit.api import create_app
from lce_kit.cli import app as cli_app
from lce_kit.fixtures import generate_dirty_legacy_sources
from lce_kit.mcp import LceMcpServer
from lce_kit.shield import ClientPathShield


def _unwrap_mcp_text(text: str) -> dict[str, Any]:
    match = re.fullmatch(
        r'<untrusted_data source="lce_mcp:[^"]+">\n(.*)\n</untrusted_data>',
        text,
        flags=re.DOTALL,
    )
    assert match is not None
    payload: dict[str, Any] = json.loads(match.group(1))
    return payload


def test_e2e_four_interface_parity(tmp_path: Path) -> None:
    src_shield = ClientPathShield(home_dir=tmp_path / "src_home")
    stage = src_shield.staging_dir() / "run"
    generate_dirty_legacy_sources(stage, src_shield, seed=42, entity_count=12)
    erp_csv = stage / "erp_customers_cp1252.csv"
    crm_json = stage / "crm_accounts_pages.json"

    # 1. Python SDK
    sdk_kit = LegacyEntityResolutionKit(home_dir=tmp_path / "home_sdk")
    sdk_erp = sdk_kit.ingest(source_id="erp_customers_csv", input_path=erp_csv)
    sdk_crm = sdk_kit.ingest(
        source_id="crm_accounts_rest", input_path=crm_json, source_kind="rest_crm_fixture"
    )
    sdk_drift = sdk_kit.check_drift(source_id="erp_customers_csv", batch_id="p1")
    sdk_res = sdk_kit.resolve(source_ids=["erp_customers_csv", "crm_accounts_rest"])
    sdk_q = sdk_kit.review_queue(status="pending")
    cid = str(sdk_res["golden_records"][0]["cluster_id"])
    sdk_un = sdk_kit.unmerge(cid)
    sdk_eval = sdk_kit.run_eval(entity_count=40, seed=42, unmerge_sample_size=5)

    # 2. Typer CLI
    cli_home = str(tmp_path / "home_cli")
    runner = CliRunner()
    r1 = runner.invoke(cli_app, [
        "ingest", "--source-id", "erp_customers_csv", "--input-path", str(erp_csv),
        "--home-dir", cli_home,
    ])
    assert r1.exit_code == 0, r1.output
    cli_erp = json.loads(r1.stdout)
    r2 = runner.invoke(cli_app, [
        "ingest", "--source-id", "crm_accounts_rest", "--input-path", str(crm_json),
        "--source-kind", "rest_crm_fixture", "--home-dir", cli_home,
    ])
    assert r2.exit_code == 0, r2.output
    r3 = runner.invoke(cli_app, [
        "check-drift", "--source-id", "erp_customers_csv",
        "--batch-id", "p1", "--home-dir", cli_home,
    ])
    cli_drift = json.loads(r3.stdout)
    r4 = runner.invoke(cli_app, [
        "resolve", "--source-id", "erp_customers_csv", "--source-id", "crm_accounts_rest",
        "--home-dir", cli_home,
    ])
    cli_res = json.loads(r4.stdout)
    r5 = runner.invoke(cli_app, ["unmerge", cid, "--home-dir", cli_home])
    cli_un = json.loads(r5.stdout)
    r6 = runner.invoke(cli_app, [
        "eval", "--entity-count", "40", "--seed", "42",
        "--unmerge-sample-size", "5", "--home-dir", cli_home,
    ])
    cli_eval = json.loads(r6.stdout)

    # 3. FastAPI REST
    client = TestClient(create_app(LegacyEntityResolutionKit(home_dir=tmp_path / "home_api")))
    assert client.get("/health").json()["status"] == "ok"
    api_erp = client.post(
        "/api/v1/ingest", json={"source_id": "erp_customers_csv", "input_path": str(erp_csv)}
    ).json()
    client.post(
        "/api/v1/ingest",
        json={
            "source_id": "crm_accounts_rest",
            "input_path": str(crm_json),
            "source_kind": "rest_crm_fixture",
        },
    )
    api_drift = client.post(
        "/api/v1/check-drift", json={"source_id": "erp_customers_csv", "batch_id": "p1"}
    ).json()
    api_res = client.post(
        "/api/v1/resolve", json={"source_ids": ["erp_customers_csv", "crm_accounts_rest"]}
    ).json()
    api_un = client.post(f"/api/v1/unmerge/{cid}", json={}).json()
    api_eval = client.post(
        "/api/v1/eval", json={"entity_count": 40, "seed": 42, "unmerge_sample_size": 5}
    ).json()

    # 4. Governed MCP Server
    mcp = LceMcpServer(LegacyEntityResolutionKit(home_dir=tmp_path / "home_mcp"))
    init_res = mcp.handle_request({"id": 1, "method": "initialize"})
    assert init_res["result"]["serverInfo"]["name"] == "lce-mcp"
    assert len(mcp.handle_request({"id": 2, "method": "tools/list"})["result"]["tools"]) == 6

    def _mcp_call(name: str, args: dict[str, Any]) -> dict[str, Any]:
        resp = mcp.handle_request(
            {"id": 3, "method": "tools/call", "params": {"name": name, "arguments": args}}
        )
        assert resp["result"]["isError"] is False
        return _unwrap_mcp_text(resp["result"]["content"][0]["text"])

    mcp_erp = _mcp_call(
        "lce_ingest", {"source_id": "erp_customers_csv", "input_path": str(erp_csv)}
    )
    _mcp_call("lce_ingest", {
        "source_id": "crm_accounts_rest", "input_path": str(crm_json),
        "source_kind": "rest_crm_fixture",
    })
    mcp_drift = _mcp_call("lce_check_drift", {"source_id": "erp_customers_csv", "batch_id": "p1"})
    mcp_res = _mcp_call("lce_resolve", {"source_ids": ["erp_customers_csv", "crm_accounts_rest"]})
    mcp_un = _mcp_call("lce_unmerge", {"cluster_id": cid})
    mcp_eval = _mcp_call("lce_eval", {"entity_count": 40, "seed": 42, "unmerge_sample_size": 5})

    # Assert strict 4-way parity
    assert sdk_crm["records_inserted"] == 12
    assert (
        sdk_erp["records_inserted"]
        == cli_erp["records_inserted"]
        == api_erp["records_inserted"]
        == mcp_erp["records_inserted"]
        == 12
    )
    assert (
        sdk_drift["status"]
        == cli_drift["status"]
        == api_drift["status"]
        == mcp_drift["status"]
        == "EXACT_MATCH"
    )
    assert (
        sdk_res["golden_count"]
        == cli_res["golden_count"]
        == api_res["golden_count"]
        == mcp_res["golden_count"]
    )
    assert sdk_res["golden_count"] >= 1
    assert (
        sdk_un["restored_count"]
        == cli_un["restored_count"]
        == api_un["restored_count"]
        == mcp_un["restored_count"]
        == 2
    )
    assert (
        sdk_eval["adherence_rate"]
        == cli_eval["adherence_rate"]
        == api_eval["adherence_rate"]
        == mcp_eval["adherence_rate"]
        == 1.0
    )
    assert sdk_q["count"] >= 0


def test_security_error_mapping_cli_rest_and_mcp(tmp_path: Path) -> None:
    repo_root = Path(__file__).resolve().parents[2]
    runner = CliRunner()
    res_shield = runner.invoke(cli_app, [
        "eval", "--entity-count", "20", "--unmerge-sample-size", "2",
        "--output-path", str(repo_root / "leak.json"), "--home-dir", str(tmp_path / "h_cli"),
    ])
    assert res_shield.exit_code == 2

    res_missing = runner.invoke(
        cli_app, ["unmerge", "CLU-NOPE", "--home-dir", str(tmp_path / "h_cli")]
    )
    assert res_missing.exit_code == 1

    client = TestClient(create_app(LegacyEntityResolutionKit(home_dir=tmp_path / "h_api")))
    assert client.post(
        "/api/v1/eval",
        json={
            "entity_count": 20,
            "unmerge_sample_size": 2,
            "output_path": str(repo_root / "leak.json"),
        },
    ).status_code == 403
    assert client.post("/api/v1/unmerge/CLU-NOPE", json={}).status_code == 404
    assert client.post("/api/v1/check-drift", json={"source_id": "missing_src"}).status_code == 404
    assert client.post(
        "/api/v1/ingest",
        json={"source_id": "erp_customers_csv", "input_path": str(tmp_path / "no.csv")},
    ).status_code == 400
    assert client.get("/api/v1/review-queue").status_code == 200

    mcp = LceMcpServer(LegacyEntityResolutionKit(home_dir=tmp_path / "h_mcp"))
    bad_tool = mcp.handle_request(
        {"id": 9, "method": "tools/call", "params": {"name": "nope", "arguments": {}}}
    )
    assert bad_tool["result"]["isError"] is True
    bad_method = mcp.handle_request({"id": 10, "method": "unknown/method"})
    assert bad_method["error"]["code"] == -32601
