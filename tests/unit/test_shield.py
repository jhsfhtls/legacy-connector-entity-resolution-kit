"""Unit tests for Phase 00 shield sanitizers, encoding guard, and decimal parser."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest

from lce_kit.shield import (
    ClientPathShield,
    CsvFormulaNeutralizer,
    DecimalParseError,
    EncodingDecodeError,
    EncodingGuard,
    LocaleSafeDecimalParser,
    UnsafeClientPathError,
    wrap_untrusted_data,
)


def test_path_shield_allows_home_and_creates_dirs(tmp_path: Path) -> None:
    shield = ClientPathShield(home_dir=tmp_path / ".lce-kit")
    assert shield.staging_dir().is_dir()
    assert shield.quarantine_dir().is_dir()
    assert shield.state_dir().is_dir()
    safe_file = shield.resolve_safe_file(shield.staging_dir(), "sample.csv")
    assert safe_file.name == "sample.csv"


def test_encoding_guard_decodes_utf8_bom_utf8_and_cp1252() -> None:
    guard = EncodingGuard()

    bom_bytes = "\ufeffid|valor\n1|1,234.56\r\n".encode()
    res_bom = guard.decode_bytes(bom_bytes)
    assert res_bom.encoding == "utf-8-sig"
    assert res_bom.delimiter == "|"
    assert "\r" not in res_bom.text
    assert not res_bom.text.startswith("\ufeff")

    cp_bytes = "id;nome\n1;Indústria São José\r\n".encode("cp1252")
    res_cp = guard.decode_bytes(cp_bytes)
    assert res_cp.encoding == "cp1252"
    assert res_cp.delimiter == ";"
    assert "Indústria São José" in res_cp.text


def test_encoding_guard_rejects_unrecognized_byte_sequence() -> None:
    guard = EncodingGuard()
    # 0x81 is undefined in cp1252 and invalid as standalone UTF-8 byte.
    with pytest.raises(EncodingDecodeError):
        guard.decode_bytes(b"col\n\x81")


def test_decimal_parser_handles_br_us_currency_accounting_and_sentinels() -> None:
    parser = LocaleSafeDecimalParser()
    assert parser.parse("1.234,56") == Decimal("1234.5600")
    assert parser.parse("R$ 1.234,56") == Decimal("1234.5600")
    assert parser.parse("1,234.56") == Decimal("1234.5600")
    assert parser.parse("$1,234.56") == Decimal("1234.5600")
    assert parser.parse("(500.25)") == Decimal("-500.2500")
    assert parser.parse("-750,50") == Decimal("-750.5000")
    assert parser.parse(42) == Decimal("42.0000")
    assert parser.parse("N/A") is None
    assert parser.parse("-") is None
    assert parser.parse("") is None
    assert parser.parse(None) is None


def test_decimal_parser_rejects_float_bool_and_overflow() -> None:
    parser = LocaleSafeDecimalParser()
    with pytest.raises(DecimalParseError):
        parser.parse(12.34)  # type: ignore[arg-type]
    with pytest.raises(DecimalParseError):
        parser.parse(True)
    with pytest.raises(DecimalParseError):
        parser.parse("999999999999999.0000")
    with pytest.raises(DecimalParseError):
        parser.parse("abc")


def test_csv_neutralizer_and_xml_wrapper() -> None:
    neutralizer = CsvFormulaNeutralizer()
    row, flagged = neutralizer.neutralize_row(
        {
            "legal_name": "=CMD|'/C calc'!A0",
            "credit_limit": "-150.00",
            "note": "+2+3",
            "city": "Manaus",
        },
        numeric_fields=frozenset({"credit_limit"}),
    )
    assert row["legal_name"] == "'=CMD|'/C calc'!A0"
    assert row["credit_limit"] == "-150.00"
    assert row["note"] == "'+2+3"
    assert row["city"] == "Manaus"
    assert flagged == ("legal_name", "note")

    wrapped = wrap_untrusted_data("safe", source="crm")
    assert wrapped.startswith('<untrusted_data source="crm">')
    assert wrapped.endswith("</untrusted_data>")


def test_path_shield_rejects_unsafe_filenames(tmp_path: Path) -> None:
    shield = ClientPathShield(home_dir=tmp_path / ".lce-kit")
    with pytest.raises(UnsafeClientPathError):
        shield.resolve_safe_file(shield.staging_dir(), "../escape.csv")
