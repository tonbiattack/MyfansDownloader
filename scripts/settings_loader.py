"""Load and save config.ini without destroying unrelated sections."""
from __future__ import annotations

import configparser
import os
import re
from pathlib import Path
from typing import Dict

from scripts.paths import downloads_dir, find_config_file, normalize_output_dir


def load_config() -> configparser.ConfigParser:
    config = configparser.ConfigParser()
    path = find_config_file()
    if path.is_file():
        config.read(path, encoding="utf-8")
    if not config.has_section("Settings"):
        config.add_section("Settings")
    if not config.has_option("Settings", "output_dir"):
        config.set("Settings", "output_dir", str(downloads_dir()))
    if not config.has_section("Filename"):
        config.add_section("Filename")
        config.set("Filename", "pattern", os.getenv("FILENAME_PATTERN", "{creator}_{date}_{id}"))
        config.set("Filename", "separator", os.getenv("FILENAME_SEPARATOR", "_"))
        config.set("Filename", "numbers", "")
        config.set("Filename", "letters", "")
    if not config.has_section("Threads"):
        config.add_section("Threads")
        config.set("Threads", "threads", os.getenv("THREAD_COUNT", "3"))
    return config


def _merge_ini(existing_lines: list[str], config: configparser.ConfigParser) -> list[str]:
    """Rewrite only ``key = value`` lines, keeping comments and blank lines.

    ``configparser.write()`` drops every comment, which used to wipe the
    explanation block in the tracked ``config.ini`` whenever the Settings page
    was saved. Removed keys are dropped on purpose (for example a legacy
    ``auth_token``), and new keys are appended to their section.
    """
    key_re = re.compile(r"^([^=;#\s][^=]*?)\s*=\s*(.*)$")
    section_re = re.compile(r"^\[([^\]]+)\]\s*$")
    wanted = {name: dict(config.items(name, raw=True)) for name in config.sections()}
    emitted = {name: set() for name in wanted}
    seen_sections: set[str] = set()
    lines: list[str] = []
    current: str | None = None

    def flush_new_keys(section: str | None) -> None:
        if not section or section not in wanted:
            return
        for key, value in wanted[section].items():
            if key.lower() not in emitted[section]:
                lines.append(f"{key} = {value}")
                emitted[section].add(key.lower())

    for raw in existing_lines:
        section_match = section_re.match(raw.strip())
        if section_match:
            flush_new_keys(current)
            current = section_match.group(1)
            seen_sections.add(current)
            lines.append(raw)
            continue
        key_match = key_re.match(raw)
        if key_match and current is not None:
            key = key_match.group(1).strip()
            if key.lower() in wanted.get(current, {}) and key.lower() not in emitted[current]:
                lines.append(f"{key} = {wanted[current][key.lower()]}")
                emitted[current].add(key.lower())
            elif key.lower() in wanted.get(current, {}):
                continue  # duplicate key: keep only the first rewrite
            # else: key was removed from the config, drop the line
            continue
        lines.append(raw)
    flush_new_keys(current)

    for section, values in wanted.items():
        if section in seen_sections:
            continue
        if lines and lines[-1].strip():
            lines.append("")
        lines.append(f"[{section}]")
        for key, value in values.items():
            lines.append(f"{key} = {value}")
    return lines


def save_config(config: configparser.ConfigParser) -> Path:
    path = find_config_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    existing_lines: list[str] = []
    if path.is_file():
        existing_lines = path.read_text(encoding="utf-8").splitlines()
    merged = _merge_ini(existing_lines, config)
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write("\n".join(merged).rstrip("\n") + "\n")
    return path


def output_directory(config: configparser.ConfigParser) -> str:
    configured = config.get("Settings", "output_dir", fallback="downloads")
    env = os.getenv("DOWNLOADS_DIR")
    if env:
        return env
    return normalize_output_dir(configured)


def thread_count(config: configparser.ConfigParser) -> int:
    env = os.getenv("THREAD_COUNT")
    if env:
        try:
            return max(1, int(env))
        except ValueError:
            pass
    try:
        return max(1, config.getint("Threads", "threads", fallback=3))
    except ValueError:
        return 3


def segment_thread_count() -> int:
    try:
        return max(1, int(os.getenv("SEGMENT_DOWNLOAD_THREADS", "8")))
    except ValueError:
        return 8


def current_settings(config: configparser.ConfigParser) -> Dict[str, object]:
    return {
        "filename_pattern": os.getenv(
            "FILENAME_PATTERN", config.get("Filename", "pattern", fallback="{creator}_{date}_{id}")
        ),
        "filename_separator": os.getenv(
            "FILENAME_SEPARATOR", config.get("Filename", "separator", fallback="_")
        ),
        # The token must never be read from the tracked config.ini; only the
        # process environment (or header.txt, handled by scripts.api) may hold it.
        "auth_token": os.getenv("AUTH_TOKEN", ""),
        "thread_count": thread_count(config),
        "write_metadata": os.getenv(
            "WRITE_METADATA", config.get("Settings", "write_metadata", fallback="0")
        ),
        "output_dir": output_directory(config),
    }
