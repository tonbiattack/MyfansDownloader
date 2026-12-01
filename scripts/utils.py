"""Shared helpers for dates, filenames, URLs, and subprocesses."""
from __future__ import annotations

import datetime as dt
import logging
import os
import re
import shutil
import subprocess
from typing import Any, Dict, Iterable, List, Optional
from urllib.parse import urljoin, urlparse, urlunparse

logger = logging.getLogger("myfans_downloader")

WINDOWS_RESERVED = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}

# Most filesystems (ext4, APFS) limit a single name to 255 *bytes*, while NTFS
# allows 255 UTF-16 characters. Japanese characters take three UTF-8 bytes, so
# the character-based max_length alone is not enough.
FILENAME_BYTE_LIMIT = 255

# How much of a downloaded file is decoded when checking that it is playable.
# Keeping the windows short makes the check cheap enough to run before skipping
# an already downloaded file, while still catching a damaged head or a
# truncated tail.
VERIFY_DECODE_HEAD_SECONDS = 12
VERIFY_DECODE_TAIL_SECONDS = 6
VERIFY_DECODE_TIMEOUT = 300

RESOLUTION_ORDER = ("uhd", "fhd", "hd", "sd", "ld")
RESOLUTION_HEIGHTS = {
    "uhd": 2160,
    "fhd": 1080,
    "hd": 720,
    "sd": 480,
    "ld": 360,
}
RESOLUTION_ALIASES = {
    "best": "best",
    "uhd": "uhd",
    "4k": "uhd",
    "2160": "uhd",
    "2160p": "uhd",
    "fhd": "fhd",
    "1080": "fhd",
    "1080p": "fhd",
    "fullhd": "fhd",
    "hd": "hd",
    "720": "hd",
    "720p": "hd",
    "sd": "sd",
    "480": "sd",
    "480p": "sd",
    "ld": "ld",
    "360": "ld",
    "360p": "ld",
}


def setup_logging() -> logging.Logger:
    log = logging.getLogger("myfans_downloader")
    if log.handlers:
        return log
    log.setLevel(logging.INFO)
    formatter = logging.Formatter("%(asctime)s - %(levelname)s - %(message)s")
    console = logging.StreamHandler()
    console.setFormatter(formatter)
    log.addHandler(console)
    try:
        from scripts.paths import ensure_dir, log_file_path

        path = log_file_path()
        ensure_dir(path.parent)
        from logging.handlers import RotatingFileHandler

        file_handler = RotatingFileHandler(path, maxBytes=10 * 1024 * 1024, backupCount=5, encoding="utf-8")
        file_handler.setFormatter(formatter)
        log.addHandler(file_handler)
    except Exception as exc:
        log.warning("File logging disabled: %s", exc)
    log.propagate = False
    return log


def emit(progress_queue, message: str, level: str = "info") -> None:
    log = logging.getLogger("myfans_downloader")
    getattr(log, level, log.info)(message)
    if progress_queue is not None:
        progress_queue.put(message)


def url_dirname(url: str) -> str:
    parsed = urlparse(url)
    path = parsed.path
    if "/" not in path:
        dir_path = "/"
    else:
        dir_path = path.rsplit("/", 1)[0] + "/"
    return urlunparse((parsed.scheme, parsed.netloc, dir_path, "", "", ""))


def is_absolute_url(url: str) -> bool:
    return url.lower().startswith(("http://", "https://"))


def join_url(base: str, url: str) -> str:
    if not url:
        raise ValueError("URL part is empty")
    if is_absolute_url(url):
        return url
    if not base:
        raise ValueError("Base URL is empty")
    if not base.endswith("/"):
        base = url_dirname(base)
    return urljoin(base, url)


def parse_iso_datetime(value: Any) -> Optional[dt.datetime]:
    if value is None or value == "":
        return None
    if isinstance(value, dt.datetime):
        return value
    if isinstance(value, (int, float)):
        try:
            return dt.datetime.fromtimestamp(value)
        except (OSError, OverflowError, ValueError):
            return None
    if not isinstance(value, str):
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    text = text.replace(" ", "T", 1) if " " in text and "T" not in text else text
    try:
        return dt.datetime.fromisoformat(text)
    except ValueError:
        for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%Y-%m-%dT%H:%M:%S"):
            try:
                return dt.datetime.strptime(text[:19], fmt)
            except ValueError:
                continue
    return None


def get_post_date(post: Dict[str, Any]) -> Optional[dt.datetime]:
    for key in ("published_at", "publish_start_at", "posted_at", "created_at", "timestamp"):
        parsed = parse_iso_datetime(post.get(key))
        if parsed is not None:
            return parsed
    return None


def _fit_byte_length(stem: str, ext: str, limit: int = FILENAME_BYTE_LIMIT) -> str:
    """Trim the stem so ``stem + ext`` fits the filesystem's byte limit.

    ``max_length`` counts characters, but ext4 and most Linux filesystems cap a
    name at 255 *bytes*. Japanese titles are three bytes per character, so a
    100-character name can still be rejected with ``OSError: File name too long``.
    """
    while stem and len((stem + ext).encode("utf-8")) > limit:
        stem = stem[:-1]
    return stem


def fit_byte_limit(name: str, keep_suffix: str = "") -> str:
    """Trim ``name`` so its UTF-8 length fits FILENAME_BYTE_LIMIT.

    ``keep_suffix`` (for example ``"_1.mp4"``) is preserved so a uniqueness
    counter is never trimmed away.
    """
    if len(name.encode("utf-8")) <= FILENAME_BYTE_LIMIT:
        return name
    stem = name
    tail = ""
    if keep_suffix and name.endswith(keep_suffix) and len(keep_suffix) < len(name):
        stem = name[: -len(keep_suffix)]
        tail = keep_suffix
    return _fit_byte_length(stem, tail) + tail


def clean_filename(filename: str, max_length: int = 100) -> str:
    if filename is None:
        return "unnamed"
    invalid = '<>:"/\\|?*'
    cleaned = "".join("_" if ch in invalid else ch for ch in filename)
    cleaned = re.sub(r"[\x00-\x1f]", "", cleaned)
    cleaned = cleaned.strip(" .")
    if not cleaned:
        return "unnamed"
    stem, ext = os.path.splitext(cleaned)
    if stem.upper() in WINDOWS_RESERVED:
        stem = f"_{stem}"
    cleaned = stem + ext
    if len(cleaned) > max_length:
        stem, ext = os.path.splitext(cleaned)
        keep = max(1, max_length - len(ext))
        cleaned = stem[:keep] + ext
    stem, ext = os.path.splitext(cleaned)
    cleaned = _fit_byte_length(stem, ext) + ext
    return cleaned or "unnamed"


def normalize_resolution(value: Optional[str]) -> str:
    if not value:
        return "best"
    key = str(value).strip().lower().replace(" ", "")
    return RESOLUTION_ALIASES.get(key, key)


def height_for_resolution(value: str) -> Optional[int]:
    key = normalize_resolution(value)
    if key == "best":
        return None
    if key in RESOLUTION_HEIGHTS:
        return RESOLUTION_HEIGHTS[key]
    match = re.search(r"(\d{3,4})", key)
    if match:
        return int(match.group(1))
    return None


def variant_sort_key(item: Dict[str, Any]) -> tuple:
    height = item.get("height") or 0
    width = item.get("width") or 0
    size = item.get("size") or 0
    res = str(item.get("resolution") or "").lower()
    rank = RESOLUTION_ORDER.index(res) if res in RESOLUTION_ORDER else 99
    return (height, width, size, -rank)


def pick_video_variant(videos: Iterable[Dict[str, Any]], requested: str = "best") -> Optional[Dict[str, Any]]:
    usable = [v for v in videos if v and v.get("url")]
    if not usable:
        return None
    requested = normalize_resolution(requested)
    target_height = height_for_resolution(requested)
    if requested != "best":
        for video in usable:
            res = str(video.get("resolution") or "").lower()
            if res == requested or res == f"{target_height}p":
                return video
        if target_height:
            below = [
                v
                for v in usable
                if (v.get("height") or height_from_resolution_label(v.get("resolution")))
                and (v.get("height") or height_from_resolution_label(v.get("resolution"))) <= target_height
            ]
            if below:
                return sorted(below, key=variant_sort_key, reverse=True)[0]
    return sorted(usable, key=variant_sort_key, reverse=True)[0]


def height_from_resolution_label(label: Optional[str]) -> int:
    if not label:
        return 0
    text = str(label).lower()
    if text in RESOLUTION_HEIGHTS:
        return RESOLUTION_HEIGHTS[text]
    match = re.search(r"(\d{3,4})", text)
    return int(match.group(1)) if match else 0


def disk_has_space(path: str, required_bytes: int) -> bool:
    try:
        target = path if os.path.exists(path) else os.path.dirname(path) or "."
        return shutil.disk_usage(target).free >= required_bytes
    except Exception as exc:
        logger.error("Failed to check disk space: %s", exc)
        return False


def _decode_slice_is_clean(file_path: str, extra_args: List[str]) -> bool:
    """Decode one slice of ``file_path`` and require ffmpeg to stay silent."""
    try:
        result = subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                *extra_args,
                "-i",
                file_path,
                "-f",
                "null",
                "-",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            timeout=VERIFY_DECODE_TIMEOUT,
        )
    except FileNotFoundError:
        # ffmpeg is not installed; the ffprobe check already ran.
        return True
    except Exception as exc:
        logger.error("Error decoding %s: %s", file_path, exc)
        return False
    if result.returncode != 0:
        return False
    return not (result.stderr or b"").strip()


def decode_probe_is_clean(file_path: str) -> bool:
    """Return True when the head and tail of the file decode without errors.

    The head probe is retried one second in, because a file that legitimately
    starts mid-GOP reports ``non-existing PPS`` for the first frames.
    """
    head = ["-t", str(VERIFY_DECODE_HEAD_SECONDS)]
    if not _decode_slice_is_clean(file_path, head) and not _decode_slice_is_clean(
        file_path, ["-ss", "1", *head]
    ):
        return False
    return _decode_slice_is_clean(file_path, ["-sseof", f"-{VERIFY_DECODE_TAIL_SECONDS}"])


def verify_video_file(file_path: str) -> bool:
    """Return True only when the file carries decodable audio/video.

    A container whose header is intact can still hold a damaged payload (for
    example a partially fetched HLS segment), so the ffprobe "at least one
    stream" check is followed by a short decode probe of the head and tail.
    The bounds stay small so re-checking an existing 2 GB file remains cheap;
    damage in the middle of a long video is not detected here.
    """
    if not os.path.isfile(file_path) or os.path.getsize(file_path) <= 0:
        return False
    try:
        result = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "stream=codec_type",
                "-of",
                "csv=p=0",
                file_path,
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=60,
        )
    except FileNotFoundError:
        return os.path.getsize(file_path) > 1024
    except Exception as exc:
        logger.error("Error verifying video file %s: %s", file_path, exc)
        return False
    if result.returncode != 0 or not result.stdout.strip():
        return False
    return decode_probe_is_clean(file_path)


def post_is_available(post: Dict[str, Any]) -> bool:
    if post.get("available") is False:
        return False
    if post.get("visible") is False and post.get("available") is not True:
        return False
    return True
