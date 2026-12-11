"""Unit tests for deterministic hostile synthetic source generation (seed=42)."""

from __future__ import annotations

import csv
import io
import json
from pathlib import Path

import pytest

from lce_kit.fixtures import generate_dirty_legacy_sources
from lce_kit.shield import ClientPathShield, EncodingGuard


def test_hostile_generator_is_byte_deterministic(tmp_path: Path) -> None:
    shield_a = ClientPathShield(home_dir=tmp_path / "home_a")
    shield_b = ClientPathShield(home_dir=tmp_path / "home_b")

    manifest_a = generate_dirty_legacy_sources(
        shield_a.staging_dir() / "run", shield_a, seed=42, entity_count=12
    )
    manifest_b = generate_dirty_legacy_sources(
        shield_b.staging_dir() / "run", shield_b, seed=42, entity_count=12
    )

    assert manifest_a.files == manifest_b.files
    assert manifest_a.formula_trap_count == 4


def test_generated_files_respect_encodings_zero_pii_and_pagination(tmp_path: Path) -> None:
    shield = ClientPathShield(home_dir=tmp_path / ".lce-kit")
    out_dir = shield.staging_dir() / "run"
    generate_dirty_legacy_sources(out_dir, shield, seed=42, entity_count=12)

    cp1252_bytes = (out_dir / "erp_customers_cp1252.csv").read_bytes()
    with pytest.raises(UnicodeDecodeError):
        cp1252_bytes.decode("utf-8")

    guard = EncodingGuard()
    decoded_cp = guard.decode_bytes(cp1252_bytes)
    assert decoded_cp.encoding == "cp1252"
    assert decoded_cp.delimiter == ";"

    rows = list(csv.DictReader(io.StringIO(decoded_cp.text), delimiter=";"))
    assert len(rows) == 12
    assert all(r["tax_id"].startswith("SYNTHETIC_INVALID-") for r in rows)
    assert all(r["contact_email"].endswith(".invalid") for r in rows)
    assert rows[0]["legal_name"].startswith("=CMD|")

    bom_bytes = (out_dir / "erp_customers_utf8bom_pipe.csv").read_bytes()
    assert bom_bytes.startswith(b"\xef\xbb\xbf")
    decoded_bom = guard.decode_bytes(bom_bytes)
    assert decoded_bom.encoding == "utf-8-sig"
    assert decoded_bom.delimiter == "|"

    crm_doc = json.loads((out_dir / "crm_accounts_pages.json").read_text(encoding="utf-8"))
    assert len(crm_doc["pages"]) == 3
    assert crm_doc["pages"][0]["next_cursor"] == "cur-2"
