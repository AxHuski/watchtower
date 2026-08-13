#!/usr/bin/env python3
"""Dependency-free deployment diagnostics for WATCHTOWER."""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import socket
import sys
import urllib.request
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from watchtower_settings import RuntimeSettings
from wraith_bridge import WraithSnapshotReader


@dataclass(frozen=True)
class Check:
    name: str
    level: str
    detail: str


def collect_checks(*, check_network: bool, require_wraith: bool) -> list[Check]:
    checks: list[Check] = []
    version = sys.version_info
    checks.append(
        Check(
            "python",
            "ok" if version >= (3, 11) else "error",
            f"{version.major}.{version.minor}.{version.micro}",
        )
    )

    for module in ("aiohttp", "ccxt", "rich", "textual"):
        installed = importlib.util.find_spec(module) is not None
        checks.append(Check(f"dependency:{module}", "ok" if installed else "error", "installed" if installed else "missing"))

    try:
        settings = RuntimeSettings.from_env(os.environ)
        checks.append(Check("configuration", "ok", "environment parsed"))
    except ValueError as exc:
        checks.append(Check("configuration", "error", str(exc)))
        settings = RuntimeSettings()

    view = WraithSnapshotReader(settings.wraith_status_path).read(datetime.now(UTC))
    if view.status == "not_configured":
        level = "error" if require_wraith else "info"
    elif view.status in {"snapshot_missing", "snapshot_invalid", "snapshot_stale"}:
        level = "error" if require_wraith else "warning"
    else:
        level = "ok"
    checks.append(Check("wraith", level, f"{view.status}: {view.reason}"))

    checks.append(
        Check(
            "terminal",
            "ok" if sys.stdout.isatty() else "warning",
            "interactive TTY" if sys.stdout.isatty() else "stdout is not an interactive TTY",
        )
    )

    if check_network:
        try:
            with socket.create_connection(("ws.kraken.com", 443), timeout=5):
                pass
            checks.append(Check("network:kraken", "ok", "ws.kraken.com:443 reachable"))
        except OSError as exc:
            checks.append(Check("network:kraken", "error", f"{type(exc).__name__}: {exc}"))

        try:
            with urllib.request.urlopen(f"{settings.ollama_host}/api/tags", timeout=3) as response:
                detail = f"HTTP {response.status}"
            checks.append(Check("network:ollama", "ok", detail))
        except (OSError, ValueError) as exc:
            checks.append(Check("network:ollama", "warning", f"optional service unavailable: {type(exc).__name__}: {exc}"))

    return checks


def main() -> int:
    parser = argparse.ArgumentParser(description="Check whether this host can run WATCHTOWER")
    parser.add_argument("--network", action="store_true", help="also test Kraken and optional Ollama reachability")
    parser.add_argument("--require-wraith", action="store_true", help="treat an unavailable WRAITH snapshot as an error")
    parser.add_argument("--json", action="store_true", help="emit machine-readable output")
    args = parser.parse_args()

    checks = collect_checks(check_network=args.network, require_wraith=args.require_wraith)
    if args.json:
        print(json.dumps({"checks": [asdict(check) for check in checks]}, indent=2))
    else:
        for check in checks:
            print(f"{check.level.upper():7} {check.name}: {check.detail}")

    return 1 if any(check.level == "error" for check in checks) else 0


if __name__ == "__main__":
    raise SystemExit(main())
