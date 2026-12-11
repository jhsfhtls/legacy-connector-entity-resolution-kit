"""Open-Core legacy connector, drift quarantine, and reversible MDM resolution kit."""

from lce_kit.shield import (
    ClientPathShield,
    CsvFormulaNeutralizer,
    DecimalParseError,
    DecodedText,
    EncodingDecodeError,
    EncodingGuard,
    HostilePayloadError,
    LceSecurityError,
    LocaleSafeDecimalParser,
    UnsafeClientPathError,
    wrap_untrusted_data,
)

__version__ = "0.1.0"

__all__ = [
    "ClientPathShield",
    "CsvFormulaNeutralizer",
    "DecimalParseError",
    "DecodedText",
    "EncodingDecodeError",
    "EncodingGuard",
    "HostilePayloadError",
    "LceSecurityError",
    "LocaleSafeDecimalParser",
    "UnsafeClientPathError",
    "__version__",
    "wrap_untrusted_data",
]
