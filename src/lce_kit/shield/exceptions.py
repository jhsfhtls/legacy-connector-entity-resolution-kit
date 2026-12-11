"""Domain exceptions for security boundaries and hostile input parsing."""


class LceSecurityError(Exception):
    """Base error for stateless isolation and hostile payload violations."""


class UnsafeClientPathError(LceSecurityError):
    """Raised when a path resolves inside a protected repo or uses traversal."""


class HostilePayloadError(LceSecurityError):
    """Raised when disguised binaries or disallowed control bytes are detected."""


class EncodingDecodeError(LceSecurityError):
    """Raised when bytes cannot be safely decoded by any supported encoding."""


class DecimalParseError(ValueError):
    """Raised when numeric input is malformed, out of range, or uses float."""
