"""ClientPathShield enforcing POP_T_154 stateless Open-Core boundaries."""

from __future__ import annotations

import os
from pathlib import Path

from lce_kit.shield.exceptions import UnsafeClientPathError


def _is_within(child: Path, parent: Path) -> bool:
    """Return True if child resolves inside parent or equals parent."""
    try:
        child.resolve().relative_to(parent.resolve())
    except ValueError:
        return False
    return True


class ClientPathShield:
    """Prevents client data and runtime state from entering public or core repos."""

    def __init__(
        self,
        home_dir: Path | None = None,
        repo_root: Path | None = None,
    ) -> None:
        default_repo = Path(__file__).resolve().parents[3]
        self._repo_root = (repo_root or default_repo).resolve()

        protected: list[Path] = [
            self._repo_root,
            (self._repo_root.parent / "core").resolve(),
        ]
        # When running inside *-worktrees/<branch>, also protect main repo and core.
        if self._repo_root.parent.name.endswith("-worktrees"):
            gitops_root = self._repo_root.parent.parent.resolve()
            protected.extend(
                [
                    self._repo_root.parent.resolve(),
                    (gitops_root / "core").resolve(),
                    (gitops_root / "legacy-connector-entity-resolution-kit").resolve(),
                ]
            )
        self._protected_roots: tuple[Path, ...] = tuple(dict.fromkeys(protected))

        env_home = os.environ.get("LCE_KIT_HOME")
        raw_home = home_dir or (Path(env_home) if env_home else Path.home() / ".lce-kit")
        self._home_dir = raw_home.resolve()
        self.assert_safe_output_path(self._home_dir)

    @property
    def home_dir(self) -> Path:
        """Return the validated runtime home directory."""
        return self._home_dir

    @property
    def protected_roots(self) -> tuple[Path, ...]:
        """Return repository roots where runtime artifacts must never be written."""
        return self._protected_roots

    def assert_safe_output_path(self, target: Path) -> Path:
        """Verify target does not resolve inside protected Open-Core or core repos."""
        resolved = target.resolve()
        for root in self._protected_roots:
            if _is_within(resolved, root):
                raise UnsafeClientPathError(
                    f"Refusing to write runtime/client data inside protected root: {root}"
                )
        return resolved

    def staging_dir(self) -> Path:
        """Return (and create if absent) the isolated staging directory."""
        path = self.assert_safe_output_path(self._home_dir / "staging")
        path.mkdir(parents=True, exist_ok=True)
        return path

    def quarantine_dir(self) -> Path:
        """Return (and create if absent) the isolated quarantine directory."""
        path = self.assert_safe_output_path(self._home_dir / "quarantine")
        path.mkdir(parents=True, exist_ok=True)
        return path

    def state_dir(self) -> Path:
        """Return (and create if absent) the isolated SQLite WAL state directory."""
        path = self.assert_safe_output_path(self._home_dir / "state")
        path.mkdir(parents=True, exist_ok=True)
        return path

    def resolve_safe_file(self, base_dir: Path, filename: str) -> Path:
        """Resolve a single-segment filename strictly within a safe base directory."""
        if (
            not filename
            or "\x00" in filename
            or "/" in filename
            or "\\" in filename
            or filename in {".", ".."}
        ):
            raise UnsafeClientPathError(f"Unsafe filename rejected: {filename!r}")
        safe_base = self.assert_safe_output_path(base_dir)
        target = self.assert_safe_output_path(safe_base / filename)
        if not _is_within(target, safe_base):
            raise UnsafeClientPathError(f"Path traversal rejected: {filename!r}")
        return target
