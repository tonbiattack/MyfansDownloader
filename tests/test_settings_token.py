"""The access token must never be written to the tracked config.ini."""
from __future__ import annotations

import configparser
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import app as webapp  # noqa: E402


def _config() -> configparser.ConfigParser:
    config = configparser.ConfigParser()
    config["Settings"] = {"output_dir": "downloads"}
    config["Filename"] = {"pattern": "{creator}_{date}_{id}", "separator": "_"}
    config["Threads"] = {"threads": "3"}
    return config


class SettingsTokenTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.saved_path = Path(self.tmp.name) / "config.ini"
        self.config = _config()
        self.written_tokens: list[str] = []
        self.client = webapp.app.test_client()
        self._saved_env = dict(os.environ)

    def tearDown(self) -> None:
        os.environ.clear()
        os.environ.update(self._saved_env)

    def _patch(self):
        return patch.multiple(
            webapp,
            load_config=lambda: self.config,
            save_config=self._save_config,
            write_auth_token=self._write_token,
            read_headers_from_file=self._no_header_file,
        )

    def _save_config(self, config, *args, **kwargs) -> None:
        with open(self.saved_path, "w", encoding="utf-8") as handle:
            config.write(handle)

    def _write_token(self, token, *args, **kwargs) -> None:
        self.written_tokens.append(token)

    def _no_header_file(self, *args, **kwargs):
        return {"authorization": "", "user-agent": "test"}

    def _saved(self) -> configparser.ConfigParser:
        loaded = configparser.ConfigParser()
        loaded.read(self.saved_path, encoding="utf-8")
        return loaded

    def test_post_token_is_not_persisted_to_config_ini(self) -> None:
        with self._patch():
            response = self.client.post(
                "/api/settings",
                json={"auth_token": "secret-token-value", "thread_count": 4},
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.written_tokens, ["secret-token-value"])
        saved = self._saved()
        self.assertFalse(saved.has_option("Settings", "auth_token"))
        self.assertNotIn("secret-token-value", self.saved_path.read_text(encoding="utf-8"))
        self.assertEqual(os.environ["AUTH_TOKEN"], "secret-token-value")
        self.assertEqual(saved.get("Threads", "threads"), "4")

    def test_legacy_config_token_is_removed_on_save(self) -> None:
        self.config.set("Settings", "auth_token", "legacy-plain-text")
        with self._patch():
            response = self.client.post("/api/settings", json={"thread_count": 2})
        self.assertEqual(response.status_code, 200)
        saved = self._saved()
        self.assertFalse(saved.has_option("Settings", "auth_token"))
        self.assertNotIn("legacy-plain-text", self.saved_path.read_text(encoding="utf-8"))

    def test_get_settings_never_returns_the_token(self) -> None:
        os.environ["AUTH_TOKEN"] = "another-secret"
        with self._patch():
            response = self.client.get("/api/settings")
        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertNotIn("auth_token", payload)
        self.assertNotIn("another-secret", response.get_data(as_text=True))
        self.assertTrue(payload["auth_token_set"])


if __name__ == "__main__":
    unittest.main()
