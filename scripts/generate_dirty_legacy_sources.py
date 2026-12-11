"""CLI wrapper to generate deterministic hostile synthetic sources safely."""

from __future__ import annotations

import argparse
import json
from dataclasses import asdict
from pathlib import Path

from lce_kit.fixtures import generate_dirty_legacy_sources
from lce_kit.shield import ClientPathShield


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate synthetic hostile ERP/CRM/CSV dumps.")
    parser.add_argument("--output-dir", type=Path, default=None)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--entity-count", type=int, default=30)
    args = parser.parse_args()

    shield = ClientPathShield()
    out_dir = args.output_dir or (shield.staging_dir() / "synthetic")
    manifest = generate_dirty_legacy_sources(
        out_dir, shield, seed=args.seed, entity_count=args.entity_count
    )
    payload = asdict(manifest)
    payload["output_dir"] = str(manifest.output_dir)
    print(json.dumps(payload, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
