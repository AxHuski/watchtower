from __future__ import annotations

import unittest

from watchtower import WatchtowerApp
from watchtower_settings import DEFAULT_OLLAMA_HOST, RuntimeSettings


class RuntimeSettingsTests(unittest.TestCase):
    def test_empty_environment_keeps_watchtower_standalone(self) -> None:
        settings = RuntimeSettings.from_env({})

        self.assertEqual(settings.ollama_host, DEFAULT_OLLAMA_HOST)
        self.assertIsNone(settings.wraith_status_path)

    def test_environment_overrides_are_explicit(self) -> None:
        settings = RuntimeSettings.from_env(
            {
                "WATCHTOWER_OLLAMA_HOST": "http://ollama.internal:11434/",
                "WATCHTOWER_WRAITH_STATUS": "/srv/wraith/snapshot.json",
            }
        )

        self.assertEqual(settings.ollama_host, "http://ollama.internal:11434")
        self.assertEqual(settings.wraith_status_path, "/srv/wraith/snapshot.json")

    def test_invalid_ollama_scheme_fails_early(self) -> None:
        with self.assertRaisesRegex(ValueError, "http"):
            RuntimeSettings.from_env({"WATCHTOWER_OLLAMA_HOST": "ollama.internal:11434"})


class StandaloneApplicationTests(unittest.TestCase):
    def test_application_constructs_without_wraith_or_ollama(self) -> None:
        app = WatchtowerApp(RuntimeSettings())

        self.assertIsNone(app.wraith_reader.path)
        self.assertEqual(app.wraith_status.status, "not_configured")
        self.assertEqual(app.wraith_status.severity, "INFO")
        self.assertEqual(app.ollama.host, DEFAULT_OLLAMA_HOST)


if __name__ == "__main__":
    unittest.main()
