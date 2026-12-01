"""End-to-end HLS download checks using self-made content.

Nothing here touches MyFans: the segments are generated locally with ffmpeg and
served from a throw-away HTTP server on 127.0.0.1, so the downloader can be
verified without any access-controlled material.
"""
from __future__ import annotations

import functools
import http.server
import shutil
import socketserver
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.filename_utils import generate_filename  # noqa: E402
from scripts.hls import download_stream, ffmpeg_download, python_hls_download  # noqa: E402
from scripts.utils import verify_video_file  # noqa: E402

SEGMENT_SECONDS = 2
SEGMENT_COUNT = 3


def _has_ffmpeg() -> bool:
    return bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))


def _run_ffmpeg(*args: str) -> None:
    result = subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", *args],
        capture_output=True,
        text=True,
        timeout=120,
    )
    if result.returncode != 0:
        raise RuntimeError(f"ffmpeg failed: {result.stderr[-800:]}")


def _media_duration(path: Path) -> float:
    result = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "csv=p=0",
            str(path),
        ],
        capture_output=True,
        text=True,
        timeout=60,
    )
    return float(result.stdout.strip() or 0)


def _damage_payload(path: Path, length: int = 8192) -> None:
    """Fill the start of the mdat payload with 0xFF so decoding must fail."""
    data = bytearray(path.read_bytes())
    index = data.find(b"mdat")
    if index == -1:
        raise AssertionError("no mdat box in the generated file")
    start = index + 8
    end = min(start + length, len(data))
    data[start:end] = b"\xff" * (end - start)
    path.write_bytes(bytes(data))


def _build_fixture(folder: Path) -> None:
    """Create three MPEG-TS segments plus media and master playlists."""
    for index in range(SEGMENT_COUNT):
        _run_ffmpeg(
            "-f",
            "lavfi",
            "-i",
            "testsrc=size=320x240:rate=15",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:sample_rate=44100",
            "-t",
            str(SEGMENT_SECONDS),
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "64k",
            "-f",
            "mpegts",
            str(folder / f"seg{index}.ts"),
        )

    lines = [
        "#EXTM3U",
        "#EXT-X-VERSION:3",
        "#EXT-X-TARGETDURATION:3",
        "#EXT-X-MEDIA-SEQUENCE:0",
        "#EXT-X-PLAYLIST-TYPE:VOD",
    ]
    for index in range(SEGMENT_COUNT):
        lines.append(f"#EXTINF:{SEGMENT_SECONDS}.000000,")
        lines.append(f"seg{index}.ts")
    lines.append("#EXT-X-ENDLIST")
    (folder / "media.m3u8").write_text("\n".join(lines) + "\n", encoding="utf-8")

    master = [
        "#EXTM3U",
        '#EXT-X-STREAM-INF:BANDWIDTH=800000,RESOLUTION=320x240,CODECS="avc1.42E01E,mp4a.40.2"',
        "media.m3u8",
    ]
    (folder / "master.m3u8").write_text("\n".join(master) + "\n", encoding="utf-8")


class _QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format, *args):  # noqa: A002 - match base signature
        pass


class _Server:
    def __init__(self, folder: Path) -> None:
        handler = functools.partial(_QuietHandler, directory=str(folder))
        self.httpd = socketserver.ThreadingTCPServer(("127.0.0.1", 0), handler)
        self.httpd.daemon_threads = True
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    def __enter__(self) -> "_Server":
        self.thread.start()
        return self

    def __exit__(self, *exc_info) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=5)

    def url(self, name: str) -> str:
        host, port = self.httpd.server_address[:2]
        return f"http://{host}:{port}/{name}"


@unittest.skipUnless(_has_ffmpeg(), "ffmpeg/ffprobe are required for the HLS fixture")
class LocalHlsDownloadTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = tempfile.TemporaryDirectory()
        cls.fixture = Path(cls.tmp.name) / "fixture"
        cls.fixture.mkdir()
        cls.output = Path(cls.tmp.name) / "out"
        cls.output.mkdir()
        _build_fixture(cls.fixture)
        cls.server = _Server(cls.fixture)
        cls.server.__enter__()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.__exit__(None, None, None)
        cls.tmp.cleanup()

    def setUp(self) -> None:
        self.headers = {"user-agent": "myfans-test/1.0", "referer": "http://127.0.0.1/"}

    def test_python_segment_download_produces_playable_file(self) -> None:
        target = self.output / "python.mp4"
        ok = python_hls_download(
            self.server.url("media.m3u8"),
            str(target),
            self.headers,
            "test-python",
        )
        self.assertTrue(ok, "python HLS downloader reported failure")
        self.assertTrue(target.is_file())
        self.assertTrue(verify_video_file(str(target)))
        duration = _media_duration(target)
        self.assertGreaterEqual(duration, SEGMENT_SECONDS * SEGMENT_COUNT - 1)
        self.assertLessEqual(duration, SEGMENT_SECONDS * SEGMENT_COUNT + 2)

    def test_ffmpeg_download_from_master_playlist(self) -> None:
        target = self.output / "ffmpeg.mp4"
        ok = ffmpeg_download(self.server.url("master.m3u8"), str(target), self.headers)
        self.assertTrue(ok, "ffmpeg download failed")
        self.assertTrue(verify_video_file(str(target)))

    def test_existing_valid_file_is_not_downloaded_twice(self) -> None:
        target = self.output / "dedupe.mp4"
        url = self.server.url("master.m3u8")
        self.assertTrue(download_stream(url, str(target), self.headers, "test-dedupe"))
        before = target.stat().st_mtime_ns
        time.sleep(0.05)
        messages: list[str] = []
        self.assertTrue(
            download_stream(url, str(target), self.headers, "test-dedupe", progress=messages.append)
        )
        self.assertEqual(target.stat().st_mtime_ns, before, "file was rewritten despite being valid")
        self.assertTrue(any("Verified existing file" in item for item in messages))

    def test_corrupt_existing_file_is_replaced(self) -> None:
        target = self.output / "corrupt.mp4"
        url = self.server.url("master.m3u8")
        self.assertTrue(download_stream(url, str(target), self.headers, "test-corrupt"))
        target.write_bytes(b"definitely not a video" * 200)
        self.assertFalse(verify_video_file(str(target)))
        self.assertTrue(download_stream(url, str(target), self.headers, "test-corrupt"))
        self.assertTrue(verify_video_file(str(target)))
        self.assertGreater(_media_duration(target), 0)

    def test_verify_rejects_container_without_streams(self) -> None:
        fake = self.output / "brand-only.mp4"
        payload = (
            b"\x00\x00\x00\x18ftypmp42"
            b"\x00\x00\x00\x00mp42isom"
            + b"\x00" * 2048
        )
        fake.write_bytes(payload)
        self.assertFalse(verify_video_file(str(fake)))
        self.assertFalse(verify_video_file(str(self.output / "missing.mp4")))

    def test_damaged_payload_is_not_accepted_as_downloaded(self) -> None:
        target = self.output / "damaged.mp4"
        url = self.server.url("master.m3u8")
        self.assertTrue(download_stream(url, str(target), self.headers, "test-damaged"))
        _damage_payload(target)
        self.assertFalse(
            verify_video_file(str(target)),
            "a file whose payload is damaged was accepted as playable",
        )
        self.assertTrue(download_stream(url, str(target), self.headers, "test-damaged"))
        self.assertTrue(verify_video_file(str(target)))


class FilenameSafetyTests(unittest.TestCase):
    """Output names must survive Windows and Japanese creator names."""

    def _post(self, **overrides):
        post = {
            "id": "abcdef1234567890",
            "title": "テスト動画",
            "type": "video",
            "created_at": "2026-11-30T12:34:56.000Z",
            "user": {"username": "山田 太郎"},
        }
        post.update(overrides)
        return post

    def _config(self, pattern: str = "{creator}_{date}_{id}"):
        return {
            "pattern": pattern,
            "separator": "_",
            "numbers": "1234",
            "letters": "aAbB",
        }

    def test_japanese_creator_and_title_stay_readable(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            name = generate_filename(
                self._post(title="日本語のタイトル 〜 テスト"),
                self._config(),
                tmp,
                ".mp4",
            )
            self.assertTrue(name.endswith(".mp4"))
            self.assertIn("山田 太郎", name)
            self.assertNotRegex(name, r'[<>:"/\\|?*]')
            self.assertLessEqual(len(name), 110)

    def test_japanese_title_pattern_keeps_readable_name(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            name = generate_filename(
                self._post(title="配信アーカイブ 2026年11月30日"),
                self._config("{creator}_{title}_{id}"),
                tmp,
                ".mp4",
            )
            self.assertIn("配信アーカイブ", name)
            self.assertIn("山田 太郎", name)

    def test_long_title_is_truncated_and_still_unique(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            config = self._config("{creator}_{title}_{id}")
            first = generate_filename(self._post(title="あ" * 300), config, tmp, ".mp4")
            self.assertLessEqual(len(first), 110)
            # ext4/APFS cap a name at 255 bytes; Japanese is 3 bytes per char.
            self.assertLessEqual(len(first.encode("utf-8")), 255)
            # Simulate a file that is already on disk, then ask for a unique name.
            Path(tmp, first).write_bytes(b"x")
            second = generate_filename(self._post(title="あ" * 300), config, tmp, ".mp4", unique=True)
            self.assertNotEqual(first, second)
            self.assertTrue(second.endswith("_1.mp4"))
            self.assertLessEqual(len(second.encode("utf-8")), 255)

    def test_reserved_windows_names_are_avoided(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            name = generate_filename(self._post(title="CON"), self._config("{title}"), tmp, ".mp4")
            stem = Path(name).stem.upper()
            self.assertNotIn(stem, {"CON", "PRN", "AUX", "NUL", "COM1", "LPT1"})


if __name__ == "__main__":
    unittest.main()
