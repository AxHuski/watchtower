"""Environment-backed runtime settings for WATCHTOWER."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping


DEFAULT_OLLAMA_HOST = "http://127.0.0.1:11434"


@dataclass(frozen=True)
class RuntimeSettings:
    """Small, explicit set of settings that may vary by host."""

    ollama_host: str = DEFAULT_OLLAMA_HOST
    wraith_status_path: str | None = None

    @classmethod
    def from_env(cls, environ: Mapping[str, str]) -> "RuntimeSettings":
        ollama_host = environ.get("WATCHTOWER_OLLAMA_HOST", "").strip() or DEFAULT_OLLAMA_HOST
        if not ollama_host.startswith(("http://", "https://")):
            raise ValueError("WATCHTOWER_OLLAMA_HOST must use http:// or https://")

        snapshot = environ.get("WATCHTOWER_WRAITH_STATUS", "").strip()
        return cls(
            ollama_host=ollama_host.rstrip("/"),
            wraith_status_path=snapshot or None,
        )
