from __future__ import annotations

import configparser
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.download_state import DownloadState
from scripts.settings_loader import save_config


class ConfigPreserveTests(unittest.TestCase):
    def test_save_does_not_drop_sections(self):
        config = configparser.ConfigParser()
        config["Settings"] = {"output_dir": "downloads", "auth_token": ""}
        config["Filename"] = {"pattern": "{creator}_{date}_{id}", "separator": "_"}
        config["Threads"] = {"threads": "3"}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.ini"
            with patch("scripts.settings_loader.find_config_file", return_value=path):
                save_config(config)
                loaded = configparser.ConfigParser()
                loaded.read(path, encoding="utf-8")
            self.assertEqual(loaded.get("Settings", "output_dir"), "downloads")
            self.assertEqual(loaded.get("Filename", "pattern"), "{creator}_{date}_{id}")
            self.assertEqual(loaded.get("Threads", "threads"), "3")

    def test_save_keeps_comments_and_removes_dropped_keys(self):
        original = (
            "[Settings]\n"
            "output_dir = downloads\n"
            "\n"
            "; keep this explanation\n"
            "auth_token = legacy-plain\n"
            "\n"
            "[Filename]\n"
            "; pattern tutorial\n"
            "pattern = {creator}_{date}_{id}\n"
            "separator = _\n"
            "\n"
            "[Threads]\n"
            "threads = 3\n"
        )
        config = configparser.ConfigParser()
        config.read_string(original)
        config.remove_option("Settings", "auth_token")
        config.set("Threads", "threads", "7")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.ini"
            path.write_text(original, encoding="utf-8")
            with patch("scripts.settings_loader.find_config_file", return_value=path):
                save_config(config)
            text = path.read_text(encoding="utf-8")
            loaded = configparser.ConfigParser()
            loaded.read(path, encoding="utf-8")
        self.assertIn("; keep this explanation", text)
        self.assertIn("; pattern tutorial", text)
        self.assertNotIn("legacy-plain", text)
        self.assertFalse(loaded.has_option("Settings", "auth_token"))
        self.assertEqual(loaded.get("Threads", "threads"), "7")
        self.assertEqual(loaded.get("Filename", "separator"), "_")

    def test_save_creates_missing_section_and_keeps_unknown_lines(self):
        original = "[Settings]\noutput_dir = downloads\n"
        config = configparser.ConfigParser()
        config.read_string(original)
        config["Threads"] = {"threads": "5"}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.ini"
            path.write_text(original, encoding="utf-8")
            with patch("scripts.settings_loader.find_config_file", return_value=path):
                save_config(config)
            loaded = configparser.ConfigParser()
            loaded.read(path, encoding="utf-8")
        self.assertEqual(loaded.get("Threads", "threads"), "5")
        self.assertEqual(loaded.get("Settings", "output_dir"), "downloads")


class DownloadStateTests(unittest.TestCase):
    def test_serializable_snapshot_is_independent(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = DownloadState(state_dir=tmp)
            state.mark_completed("abc")
            snapshot = state.get_serializable_state()
            self.assertIn("abc", snapshot["completed_files"])
            snapshot["completed_files"].append("mutated")
            self.assertNotIn("mutated", state.get_serializable_state()["completed_files"])


if __name__ == "__main__":
    unittest.main()
