"""Dependency-free, read-only WRAITH snapshot adapter for WATCHTOWER."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Optional, Tuple, cast


@dataclass(frozen=True)
class WraithAlertView:
    severity: str
    code: str
    title: str
    message: str


@dataclass(frozen=True)
class WraithStatusView:
    status: str
    severity: str
    reason: str
    generated_at: Optional[str] = None
    expires_at: Optional[str] = None
    ready_for_paper: Optional[bool] = None
    candidate_id: Optional[str] = None
    market_status: str = "unknown"
    paper_status: str = "unknown"
    operational_gate: Optional[str] = None
    regime: Optional[str] = None
    risk_state: Optional[str] = None
    target_btc: Optional[str] = None
    target_eth: Optional[str] = None
    target_cash: Optional[str] = None
    alerts: Tuple[WraithAlertView, ...] = ()
    fingerprint: str = ""


def _failure(status: str, reason: str, fingerprint: str) -> WraithStatusView:
    return WraithStatusView(
        status=status,
        severity="STRONG" if status != "not_configured" else "INFO",
        reason=reason,
        fingerprint=fingerprint,
    )


def _object(value: object, label: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError(f"{label} must be an object")
    return cast(dict[str, Any], value)


def _timestamp(value: object, label: str) -> datetime:
    if not isinstance(value, str):
        raise ValueError(f"{label} must be an ISO timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{label} must be an ISO timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{label} must include a timezone")
    return parsed.astimezone(UTC)


def _canonical_hash(payload: dict[str, Any]) -> str:
    encoded = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


class WraithSnapshotReader:
    """Read and validate a WRAITH bridge file without ever writing to it."""

    def __init__(self, path: Optional[str]):
        cleaned = (path or "").strip()
        self.path = Path(cleaned).expanduser() if cleaned else None

    def read(self, observed_at: Optional[datetime] = None) -> WraithStatusView:
        if self.path is None:
            return _failure(
                "not_configured",
                "Set WATCHTOWER_WRAITH_STATUS to a Phase 7 through Phase 10 snapshot path.",
                "not_configured",
            )
        if not self.path.is_file():
            return _failure(
                "snapshot_missing",
                f"Configured WRAITH snapshot is missing: {self.path}",
                f"missing:{self.path}",
            )
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            payload = _object(raw, "WRAITH snapshot")
            return self._parse(payload, observed_at or datetime.now(UTC))
        except (OSError, json.JSONDecodeError, ValueError, KeyError, TypeError) as exc:
            return _failure(
                "snapshot_invalid",
                f"WRAITH snapshot rejected: {type(exc).__name__}: {exc}",
                f"invalid:{self.path}:{type(exc).__name__}:{exc}",
            )

    def _parse(self, payload: dict[str, Any], observed_at: datetime) -> WraithStatusView:
        if payload.get("schema") != "wraith_watchtower_v1" or payload.get("schema_version") != 1:
            raise ValueError("unsupported WRAITH bridge schema")
        snapshot_hash = payload.get("snapshot_hash")
        if not isinstance(snapshot_hash, str) or len(snapshot_hash) != 64:
            raise ValueError("snapshot hash is missing or malformed")
        unsigned = dict(payload)
        del unsigned["snapshot_hash"]
        if _canonical_hash(unsigned) != snapshot_hash:
            raise ValueError("snapshot hash verification failed")

        producer = _object(payload.get("producer"), "producer")
        consumer = _object(payload.get("consumer"), "consumer")
        safety = _object(payload.get("safety"), "safety")
        if producer.get("strategy_id") != "WRAITH_V3" or producer.get("phase") not in {
            7,
            8,
            9,
            10,
        }:
            raise ValueError("producer identity is not a supported WRAITH V3 monitoring phase")
        if consumer != {"consumer_id": "WATCHTOWER", "bridge_mode": "read_only_file"}:
            raise ValueError("consumer identity or bridge mode is invalid")
        required_safety = {
            "authenticated_exchange_access_enabled": False,
            "order_submission_enabled": False,
            "llm_advisory_only": True,
            "watchtower_can_mutate_wraith": False,
        }
        if safety != required_safety:
            raise ValueError("snapshot violates the WATCHTOWER safety boundary")

        normalized = observed_at.astimezone(UTC)
        generated_at = _timestamp(payload.get("generated_at"), "generated_at")
        expires_at = _timestamp(payload.get("expires_at"), "expires_at")
        if expires_at <= generated_at:
            raise ValueError("snapshot expiry must follow generation time")
        if generated_at > normalized:
            raise ValueError("snapshot generation time is in the future")

        overall = _object(payload.get("overall"), "overall")
        approval = _object(payload.get("approval"), "approval")
        market = _object(payload.get("market"), "market")
        paper = _object(payload.get("paper"), "paper")
        status = overall.get("status")
        severity = overall.get("severity")
        reason = overall.get("reason")
        ready = overall.get("ready_for_paper")
        if not isinstance(status, str) or not isinstance(reason, str):
            raise ValueError("overall status and reason must be strings")
        if severity not in {"INFO", "STRONG"} or not isinstance(ready, bool):
            raise ValueError("overall severity or readiness is invalid")

        alert_views = []
        raw_alerts = payload.get("alerts")
        if not isinstance(raw_alerts, list):
            raise ValueError("alerts must be a list")
        for raw_alert in raw_alerts:
            alert = _object(raw_alert, "alert")
            alert_severity = alert.get("severity")
            code = alert.get("code")
            title = alert.get("title")
            message = alert.get("message")
            if (
                alert_severity not in {"INFO", "STRONG"}
                or not isinstance(code, str)
                or not isinstance(title, str)
                or not isinstance(message, str)
            ):
                raise ValueError("alert fields are invalid")
            alert_views.append(WraithAlertView(alert_severity, code, title, message))

        progress_raw = paper.get("progress")
        progress = _object(progress_raw, "paper progress") if progress_raw is not None else None
        decision_raw = paper.get("latest_decision")
        decision = _object(decision_raw, "latest decision") if decision_raw is not None else None
        targets = None
        if decision is not None and decision.get("target_allocation") is not None:
            targets = _object(decision.get("target_allocation"), "target allocation")

        candidate = approval.get("candidate_id")
        if candidate is not None and not isinstance(candidate, str):
            raise ValueError("candidate ID must be a string or null")
        market_status = market.get("status")
        paper_status = paper.get("status")
        if not isinstance(market_status, str) or not isinstance(paper_status, str):
            raise ValueError("market and paper statuses must be strings")

        if normalized > expires_at:
            status = "snapshot_stale"
            severity = "STRONG"
            reason = "WRAITH has not refreshed its operational heartbeat before expiry."

        return WraithStatusView(
            status=status,
            severity=severity,
            reason=reason,
            generated_at=generated_at.isoformat(),
            expires_at=expires_at.isoformat(),
            ready_for_paper=ready,
            candidate_id=candidate,
            market_status=market_status,
            paper_status=paper_status,
            operational_gate=(
                cast(str, progress.get("operational_gate"))
                if progress is not None and isinstance(progress.get("operational_gate"), str)
                else None
            ),
            regime=(
                cast(str, decision.get("regime"))
                if decision is not None and isinstance(decision.get("regime"), str)
                else None
            ),
            risk_state=(
                cast(str, decision.get("risk_state"))
                if decision is not None and isinstance(decision.get("risk_state"), str)
                else None
            ),
            target_btc=(cast(str, targets.get("btc")) if targets and isinstance(targets.get("btc"), str) else None),
            target_eth=(cast(str, targets.get("eth")) if targets and isinstance(targets.get("eth"), str) else None),
            target_cash=(cast(str, targets.get("cash")) if targets and isinstance(targets.get("cash"), str) else None),
            alerts=tuple(alert_views),
            fingerprint=f"{snapshot_hash}:{status}",
        )
