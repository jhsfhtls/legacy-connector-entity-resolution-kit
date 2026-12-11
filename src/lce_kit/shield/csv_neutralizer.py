"""CSV Formula Injection (CWE-1236) neutralizer and OWASP LLM01 XML wrapper."""

from __future__ import annotations

import re
from collections.abc import Mapping

DANGEROUS_PREFIXES: tuple[str, ...] = ("=", "+", "-", "@", "\t", "\r")
_SIGNED_NUMBER_RE = re.compile(
    r"^[+-]?(?:\d{1,3}(?:[.,]\d{3})*|\d+)(?:[.,]\d+)?$"
)
_OPEN_TAG_RE = re.compile(r"<untrusted_data", re.IGNORECASE)
_CLOSE_TAG_RE = re.compile(r"</untrusted_data>", re.IGNORECASE)


class CsvFormulaNeutralizer:
    """Neutralizes spreadsheet formula triggers before persistence or CSV export."""

    def is_formula_payload(
        self,
        value: str,
        *,
        allow_signed_number: bool = False,
    ) -> bool:
        """Return True if value starts with a CWE-1236 formula trigger."""
        if not value:
            return False

        stripped = value.lstrip(" ")
        has_dangerous_start = value[0] in DANGEROUS_PREFIXES or (
            bool(stripped) and stripped[0] in DANGEROUS_PREFIXES
        )
        if not has_dangerous_start:
            return False

        return not (allow_signed_number and bool(_SIGNED_NUMBER_RE.fullmatch(value.strip())))

    def neutralize_cell(
        self,
        value: str,
        *,
        allow_signed_number: bool = False,
    ) -> tuple[str, bool]:
        """Prefix dangerous cells with an apostrophe and report neutralization."""
        if self.is_formula_payload(value, allow_signed_number=allow_signed_number):
            return f"'{value}", True
        return value, False

    def neutralize_row(
        self,
        row: Mapping[str, str],
        *,
        numeric_fields: frozenset[str] = frozenset(),
    ) -> tuple[dict[str, str], tuple[str, ...]]:
        """Sanitize all cells in a row and return neutralized field names."""
        sanitized: dict[str, str] = {}
        flagged: list[str] = []
        for key, raw_val in row.items():
            clean_val, was_flagged = self.neutralize_cell(
                raw_val,
                allow_signed_number=(key in numeric_fields),
            )
            sanitized[key] = clean_val
            if was_flagged:
                flagged.append(key)
        return sanitized, tuple(flagged)


def wrap_untrusted_data(raw_text: str, *, source: str) -> str:
    """Wrap external legacy text inside escaped <untrusted_data> XML boundaries."""
    safe_source = source.replace('"', "'").replace("<", "").replace(">", "")
    escaped = _CLOSE_TAG_RE.sub("[ESCAPED_CLOSE_TAG]", raw_text)
    escaped = _OPEN_TAG_RE.sub("[ESCAPED_OPEN_TAG", escaped)
    return f'<untrusted_data source="{safe_source}">\n{escaped}\n</untrusted_data>'
