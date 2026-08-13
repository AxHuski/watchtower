from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path

from wraith_bridge import WraithSnapshotReader

NOW = datetime(2026, 8, 12, 12, tzinfo=UTC)


def _hash(payload: dict[str, object]) -> str:
    encoded = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _snapshot() -> dict[str, object]:
    payload: dict[str, object] = {
        "schema": "wraith_watchtower_v1",
        "schema_version": 1,
        "producer": {
            "strategy_id": "WRAITH_V3",
            "strategy_version": "3.0.0-alpha.7",
            "phase": 7,
            "configuration_hash": "a" * 64,
            "phase6_configuration_hash": "b" * 64,
            "phase6_readiness_sha256": "c" * 64,
        },
        "consumer": {"consumer_id": "WATCHTOWER", "bridge_mode": "read_only_file"},
        "generated_at": NOW.isoformat(),
        "expires_at": (NOW + timedelta(minutes=20)).isoformat(),
        "heartbeat_interval_seconds": 900,
        "overall": {
            "status": "blocked_phase5",
            "severity": "STRONG",
            "reason": "No robust candidate passed.",
            "ready_for_paper": False,
        },
        "approval": {
            "status": "blocked_phase5",
            "ready": False,
            "final_status": "no_robust_candidate",
            "candidate_id": None,
            "candidate_hash": None,
        },
        "market": {"status": "not_observed"},
        "paper": {
            "status": "blocked",
            "progress": None,
            "latest_decision": None,
        },
        "safety": {
            "authenticated_exchange_access_enabled": False,
            "order_submission_enabled": False,
            "llm_advisory_only": True,
            "watchtower_can_mutate_wraith": False,
        },
        "alerts": [
            {
                "severity": "STRONG",
                "code": "WRAITH_PHASE5_BLOCKED",
                "title": "Paper activation blocked",
                "message": "No robust candidate passed.",
            }
        ],
        "event_sequence": 1,
    }
    payload["snapshot_hash"] = _hash(payload)
    return payload


class WraithSnapshotReaderTests(unittest.TestCase):
    def test_unconfigured_reader_is_quiet_and_informational(self) -> None:
        view = WraithSnapshotReader(None).read(NOW)

        self.assertEqual(view.status, "not_configured")
        self.assertEqual(view.severity, "INFO")

    def test_missing_snapshot_fails_closed_without_crashing(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "missing.json"
            view = WraithSnapshotReader(str(path)).read(NOW)

        self.assertEqual(view.status, "snapshot_missing")
        self.assertEqual(view.severity, "STRONG")

    def test_malformed_json_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "snapshot.json"
            path.write_text("{not-json", encoding="utf-8")
            view = WraithSnapshotReader(str(path)).read(NOW)

        self.assertEqual(view.status, "snapshot_invalid")
        self.assertIn("JSONDecodeError", view.reason)

    def test_unsupported_schema_is_rejected(self) -> None:
        payload = _snapshot()
        del payload["snapshot_hash"]
        payload["schema_version"] = 2
        payload["snapshot_hash"] = _hash(payload)
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "snapshot.json"
            path.write_text(json.dumps(payload), encoding="utf-8")
            view = WraithSnapshotReader(str(path)).read(NOW)

        self.assertEqual(view.status, "snapshot_invalid")
        self.assertIn("unsupported", view.reason)

    def test_valid_blocked_snapshot_is_renderable(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "snapshot.json"
            path.write_text(json.dumps(_snapshot()), encoding="utf-8")
            view = WraithSnapshotReader(str(path)).read(NOW + timedelta(minutes=1))

        self.assertEqual(view.status, "blocked_phase5")
        self.assertEqual(view.severity, "STRONG")
        self.assertFalse(view.ready_for_paper)
        self.assertEqual(view.market_status, "not_observed")
        self.assertEqual(view.alerts[0].code, "WRAITH_PHASE5_BLOCKED")

    def test_snapshot_becomes_strong_when_heartbeat_expires(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "snapshot.json"
            path.write_text(json.dumps(_snapshot()), encoding="utf-8")
            view = WraithSnapshotReader(str(path)).read(NOW + timedelta(minutes=21))

        self.assertEqual(view.status, "snapshot_stale")
        self.assertEqual(view.severity, "STRONG")

    def test_phase8_producer_uses_the_same_read_only_schema(self) -> None:
        payload = _snapshot()
        del payload["snapshot_hash"]
        payload["producer"]["phase"] = 8
        payload["producer"]["strategy_version"] = "3.0.0-alpha.8"
        payload["snapshot_hash"] = _hash(payload)
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "snapshot.json"
            path.write_text(json.dumps(payload), encoding="utf-8")
            view = WraithSnapshotReader(str(path)).read(NOW)

        self.assertEqual(view.status, "blocked_phase5")
        self.assertEqual(view.severity, "STRONG")

    def test_phase9_producer_uses_the_same_read_only_schema(self) -> None:
        payload = _snapshot()
        del payload["snapshot_hash"]
        payload["producer"]["phase"] = 9
        payload["producer"]["strategy_version"] = "3.0.0-alpha.9"
        payload["snapshot_hash"] = _hash(payload)
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "snapshot.json"
            path.write_text(json.dumps(payload), encoding="utf-8")
            view = WraithSnapshotReader(str(path)).read(NOW)

        self.assertEqual(view.status, "blocked_phase5")
        self.assertEqual(view.severity, "STRONG")

    def test_phase10_producer_uses_the_same_read_only_schema(self) -> None:
        payload = _snapshot()
        del payload["snapshot_hash"]
        payload["producer"]["phase"] = 10
        payload["producer"]["strategy_version"] = "3.0.0-alpha.10"
        payload["snapshot_hash"] = _hash(payload)
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "snapshot.json"
            path.write_text(json.dumps(payload), encoding="utf-8")
            view = WraithSnapshotReader(str(path)).read(NOW)

        self.assertEqual(view.status, "blocked_phase5")
        self.assertEqual(view.severity, "STRONG")

    def test_hash_tampering_is_rejected(self) -> None:
        payload = _snapshot()
        payload["overall"]["ready_for_paper"] = True
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "snapshot.json"
            path.write_text(json.dumps(payload), encoding="utf-8")
            view = WraithSnapshotReader(str(path)).read(NOW)

        self.assertEqual(view.status, "snapshot_invalid")
        self.assertIn("hash verification", view.reason)

    def test_reader_never_modifies_the_snapshot(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "snapshot.json"
            original = json.dumps(_snapshot(), indent=2).encode("utf-8")
            path.write_bytes(original)

            WraithSnapshotReader(str(path)).read(NOW)

            self.assertEqual(path.read_bytes(), original)

    def test_future_snapshot_is_rejected(self) -> None:
        payload = _snapshot()
        del payload["snapshot_hash"]
        payload["generated_at"] = (NOW + timedelta(minutes=1)).isoformat()
        payload["expires_at"] = (NOW + timedelta(minutes=21)).isoformat()
        payload["snapshot_hash"] = _hash(payload)
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "snapshot.json"
            path.write_text(json.dumps(payload), encoding="utf-8")
            view = WraithSnapshotReader(str(path)).read(NOW)

        self.assertEqual(view.status, "snapshot_invalid")
        self.assertIn("future", view.reason)

    def test_unsafe_capability_claim_is_rejected_even_with_valid_hash(self) -> None:
        payload = _snapshot()
        del payload["snapshot_hash"]
        payload["safety"]["order_submission_enabled"] = True
        payload["snapshot_hash"] = _hash(payload)
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "snapshot.json"
            path.write_text(json.dumps(payload), encoding="utf-8")
            view = WraithSnapshotReader(str(path)).read(NOW)

        self.assertEqual(view.status, "snapshot_invalid")
        self.assertIn("safety boundary", view.reason)


if __name__ == "__main__":
    unittest.main()
