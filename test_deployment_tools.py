from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from scripts.run import resolve_snapshot


class LauncherTests(unittest.TestCase):
    def test_standalone_launch_has_no_snapshot(self) -> None:
        self.assertIsNone(resolve_snapshot(snapshot=None, wraith_root=None))

    def test_wraith_root_resolves_phase10_snapshot(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            expected = (
                Path(temp_dir).resolve()
                / "reports"
                / "phase10_watchtower"
                / "snapshot.json"
            )
            self.assertEqual(
                resolve_snapshot(snapshot=None, wraith_root=temp_dir),
                expected,
            )

    def test_conflicting_snapshot_options_are_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "either"):
            resolve_snapshot(snapshot="snapshot.json", wraith_root="wraith-v3")


if __name__ == "__main__":
    unittest.main()
