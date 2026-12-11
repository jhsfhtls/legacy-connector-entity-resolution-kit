"""EncodingGuard for disguised-binary rejection and cp1252/UTF-8 BOM decoding."""

from __future__ import annotations

import csv
import hashlib
from dataclasses import dataclass

from lce_kit.shield.exceptions import EncodingDecodeError, HostilePayloadError

_BINARY_MAGIC_PREFIXES: tuple[tuple[bytes, str], ...] = (
    (b"MZ", "PE/DOS executable"),
    (b"PK\x03\x04", "PKZIP/OOXML archive"),
    (b"%PDF-", "PDF binary document"),
    (b"\x7fELF", "ELF executable"),
)
_ALLOWED_CONTROL_BYTES = frozenset({0x09, 0x0A, 0x0D})


@dataclass(frozen=True)
class DecodedText:
    """Result of defensive byte decoding and delimiter detection."""

    text: str
    encoding: str
    delimiter: str
    sha256: str


class EncodingGuard:
    """Validates plain-text payloads and decodes UTF-8-SIG, UTF-8, or Windows-1252."""

    def assert_not_binary_payload(self, raw: bytes) -> None:
        """Reject disguised binary files and NUL/disallowed control bytes."""
        for magic, label in _BINARY_MAGIC_PREFIXES:
            if raw.startswith(magic):
                raise HostilePayloadError(
                    f"Disguised binary payload rejected ({label})."
                )
        sample = raw[:1024]
        for byte in sample:
            if byte == 0x00 or (byte < 0x20 and byte not in _ALLOWED_CONTROL_BYTES):
                raise HostilePayloadError(
                    f"Disallowed control byte 0x{byte:02x} detected in text stream."
                )

    def detect_delimiter(
        self,
        text: str,
        *,
        candidates: tuple[str, ...] = (";", ",", "|", "\t"),
    ) -> str:
        """Detect the most consistent CSV delimiter across leading non-empty lines."""
        lines = [line for line in text.splitlines() if line.strip()][:10]
        if not lines:
            return ","

        best_delim = ","
        best_score = (0, 0)
        for delim in candidates:
            counts: list[int] = []
            for line in lines:
                parsed = next(csv.reader([line], delimiter=delim), [])
                counts.append(len(parsed))
            min_cols = min(counts)
            if min_cols >= 2:
                consistent = 1 if len(set(counts)) == 1 else 0
                score = (consistent, min_cols)
                if score > best_score:
                    best_score = score
                    best_delim = delim
        return best_delim

    def decode_bytes(
        self,
        raw: bytes,
        *,
        candidate_delimiters: tuple[str, ...] = (";", ",", "|", "\t"),
    ) -> DecodedText:
        """Decode bytes deterministically and normalize line endings to LF."""
        self.assert_not_binary_payload(raw)
        digest = hashlib.sha256(raw).hexdigest()

        if not raw:
            return DecodedText(text="", encoding="utf-8", delimiter=",", sha256=digest)

        decoded: str | None = None
        used_encoding = ""
        if raw.startswith(b"\xef\xbb\xbf"):
            try:
                decoded = raw.decode("utf-8-sig")
                used_encoding = "utf-8-sig"
            except UnicodeDecodeError as exc:
                raise EncodingDecodeError("Invalid UTF-8 BOM payload.") from exc
        else:
            for enc in ("utf-8", "cp1252"):
                try:
                    decoded = raw.decode(enc)
                    used_encoding = enc
                    break
                except UnicodeDecodeError:
                    continue

        if decoded is None:
            raise EncodingDecodeError(
                "Failed to decode payload as UTF-8-SIG, UTF-8, or cp1252."
            )

        normalized = decoded.replace("\r\n", "\n").replace("\r", "\n")
        delimiter = self.detect_delimiter(normalized, candidates=candidate_delimiters)
        return DecodedText(
            text=normalized,
            encoding=used_encoding,
            delimiter=delimiter,
            sha256=digest,
        )
