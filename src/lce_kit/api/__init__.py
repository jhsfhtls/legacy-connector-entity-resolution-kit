"""FastAPI REST interface for legacy-connector-entity-resolution-kit."""

from lce_kit.api.app import DEFAULT_HOST, DEFAULT_PORT, create_app, serve

__all__ = ["DEFAULT_HOST", "DEFAULT_PORT", "create_app", "serve"]
