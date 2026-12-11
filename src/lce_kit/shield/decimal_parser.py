"""Locale-safe DECIMAL(18,4) parser with zero-float enforcement."""

from __future__ import annotations

import re
from decimal import ROUND_HALF_EVEN, Decimal, InvalidOperation
from typing import Literal

from lce_kit.shield.exceptions import DecimalParseError

QUANTIZE_EXP = Decimal("0.0001")
MAX_ABS_DECIMAL_18_4 = Decimal("99999999999999.9999")
SENTINELS = frozenset({"", "n/a", "na", "-", "--", "null", "none"})

_CURRENCY_PREFIX_RE = re.compile(r"^(?:R\$|\$|BRL|USD)\s*", re.IGNORECASE)
_BR_THOUSANDS_DOT_RE = re.compile(r"^[+-]?\d{1,3}(?:\.\d{3})*(?:,\d+)?$")
_US_THOUSANDS_COMMA_RE = re.compile(r"^[+-]?\d{1,3}(?:,\d{3})*(?:\.\d+)?$")
_MULTI_DOT_THOUSANDS_RE = re.compile(r"^[+-]?\d{1,3}(?:\.\d{3}){2,}$")
_MULTI_COMMA_THOUSANDS_RE = re.compile(r"^[+-]?\d{1,3}(?:,\d{3}){2,}$")
_PLAIN_NUMBER_RE = re.compile(r"^[+-]?\d+(?:[.,]\d+)?$")


class LocaleSafeDecimalParser:
    """Parses BR/US/accounting currency strings strictly into DECIMAL(18,4)."""

    def __init__(
        self,
        *,
        locale_hint: Literal["auto", "pt-BR", "en-US"] = "auto",
    ) -> None:
        self._locale_hint = locale_hint

    def parse(self, raw: str | int | Decimal | None) -> Decimal | None:
        """Parse input into quantized DECIMAL(18,4) or None for sentinels."""
        if raw is None:
            return None
        if isinstance(raw, bool | float):
            raise DecimalParseError(
                f"Float/bool inputs are forbidden for monetary precision: {type(raw).__name__}"
            )
        if isinstance(raw, int):
            return self._finalize(Decimal(raw))
        if isinstance(raw, Decimal):
            if not raw.is_finite():
                raise DecimalParseError("Non-finite Decimal value is forbidden.")
            return self._finalize(raw)

        text = raw.replace("\u00a0", " ").strip()
        if text.lower() in SENTINELS:
            return None

        negative = False
        if text.startswith("(") and text.endswith(")"):
            inner = text[1:-1].strip()
            if inner.startswith(("+", "-")):
                raise DecimalParseError(f"Invalid accounting negative syntax: {raw!r}")
            negative = True
            text = inner

        text = _CURRENCY_PREFIX_RE.sub("", text).strip()
        if text.startswith(("+", "-")):
            if negative:
                raise DecimalParseError(f"Conflicting signs in numeric input: {raw!r}")
            if text[0] == "-":
                negative = True
            text = text[1:].strip()
            text = _CURRENCY_PREFIX_RE.sub("", text).strip()

        if not text or text.lower() in SENTINELS:
            return None

        canonical = self._to_canonical_numeric(text, raw)
        if negative and not canonical.startswith("-"):
            canonical = f"-{canonical}"

        try:
            value = Decimal(canonical)
        except InvalidOperation as exc:
            raise DecimalParseError(f"Malformed decimal value: {raw!r}") from exc
        return self._finalize(value)

    def _to_canonical_numeric(self, text: str, raw: str) -> str:
        if " " in text:
            raise DecimalParseError(f"Unexpected whitespace in numeric value: {raw!r}")

        has_dot = "." in text
        has_comma = "," in text

        if has_dot and has_comma:
            if text.rfind(",") > text.rfind("."):
                if not _BR_THOUSANDS_DOT_RE.fullmatch(text):
                    raise DecimalParseError(f"Malformed BR decimal value: {raw!r}")
                return text.replace(".", "").replace(",", ".")
            if not _US_THOUSANDS_COMMA_RE.fullmatch(text):
                raise DecimalParseError(f"Malformed US decimal value: {raw!r}")
            return text.replace(",", "")

        if has_comma:
            if text.count(",") > 1:
                if not _MULTI_COMMA_THOUSANDS_RE.fullmatch(text):
                    raise DecimalParseError(f"Malformed comma-grouped value: {raw!r}")
                return text.replace(",", "")
            if self._locale_hint == "en-US" and _US_THOUSANDS_COMMA_RE.fullmatch(text):
                return text.replace(",", "")
            if not _PLAIN_NUMBER_RE.fullmatch(text):
                raise DecimalParseError(f"Malformed decimal value: {raw!r}")
            return text.replace(",", ".")

        if has_dot:
            if text.count(".") > 1:
                if not _MULTI_DOT_THOUSANDS_RE.fullmatch(text):
                    raise DecimalParseError(f"Malformed dot-grouped value: {raw!r}")
                return text.replace(".", "")
            if self._locale_hint == "pt-BR" and _BR_THOUSANDS_DOT_RE.fullmatch(text):
                _, right = text.split(".")
                if len(right) == 3:
                    return text.replace(".", "")
            if not _PLAIN_NUMBER_RE.fullmatch(text):
                raise DecimalParseError(f"Malformed decimal value: {raw!r}")
            return text

        if not _PLAIN_NUMBER_RE.fullmatch(text):
            raise DecimalParseError(f"Malformed integer value: {raw!r}")
        return text

    def _finalize(self, value: Decimal) -> Decimal:
        quantized = value.quantize(QUANTIZE_EXP, rounding=ROUND_HALF_EVEN)
        if abs(quantized) > MAX_ABS_DECIMAL_18_4:
            raise DecimalParseError(f"Value exceeds DECIMAL(18,4) bounds: {quantized}")
        return quantized
