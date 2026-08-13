#!/usr/bin/env python3
"""Cross-platform WATCHTOWER launcher."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))


def resolve_snapshot(*, snapshot: str | None, wraith_root: str | None) -> Path | None:
    if snapshot and wraith_root:
        raise ValueError("use either --snapshot or --wraith-root, not both")
    if snapshot:
        return Path(snapshot).expanduser().resolve()
    if wraith_root:
        return (
            Path(wraith_root).expanduser().resolve()
            / "reports"
            / "phase10_watchtower"
            / "snapshot.json"
        )
    return None


def main() -> int:
    parser = argparse.ArgumentParser(description="Run WATCHTOWER standalone or with WRAITH")
    parser.add_argument("--snapshot", help="absolute or relative WRAITH snapshot path")
    parser.add_argument("--wraith-root", help="path to a sibling WRAITH repository")
    parser.add_argument("--ollama-host", help="override the optional Ollama endpoint")
    args = parser.parse_args()

    try:
        snapshot = resolve_snapshot(snapshot=args.snapshot, wraith_root=args.wraith_root)
    except ValueError as exc:
        parser.error(str(exc))

    if snapshot is not None:
        if not snapshot.is_file():
            parser.error(f"WRAITH snapshot not found: {snapshot}")
        os.environ["WATCHTOWER_WRAITH_STATUS"] = str(snapshot)
    else:
        os.environ.pop("WATCHTOWER_WRAITH_STATUS", None)

    if args.ollama_host:
        os.environ["WATCHTOWER_OLLAMA_HOST"] = args.ollama_host

    from watchtower import main as run_watchtower

    run_watchtower()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
