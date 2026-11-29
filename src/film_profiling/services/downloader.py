import json
import os
import re
import signal
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from time import monotonic, sleep
from urllib.parse import urlsplit

from ..config import Settings
from ..exceptions import DownloadError, DownloadTimeout
from ..models import DownloadResult, Film, SourceMetadata


def source_metadata(film: Film, info: dict) -> SourceMetadata:
    def string(key: str) -> str | None:
        value = info.get(key)
        return value if isinstance(value, str) and value else None

    upload_date = string("upload_date")
    try:
        date = datetime.strptime(upload_date or "", "%Y%m%d").date().isoformat()
    except ValueError:
        date = None
    thumbnail = string("thumbnail")
    allowed = {
        "youtube": {"i.ytimg.com", "img.youtube.com"},
        "vimeo": {"i.vimeocdn.com"},
    }
    if thumbnail:
        try:
            parts = urlsplit(thumbnail)
            if (
                parts.scheme != "https"
                or parts.netloc not in allowed[film.platform]
                or parts.query
                or parts.fragment
            ):
                thumbnail = None
        except ValueError:
            thumbnail = None
    description = string("description")
    if description:
        description = re.sub(
            r"https?://[^\s<>]+", "[link omitted]", description, flags=re.I
        )
    return SourceMetadata(
        film.platform,
        film.video_id,
        film.canonical_url,
        string("title"),
        description,
        date,
        string("uploader") or string("channel"),
        thumbnail,
    )


class Downloader:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def download(self, film: Film, directory: Path) -> DownloadResult:
        """Download a single bounded file and retain only selected source fields."""
        settings = self.settings
        command = [
            sys.executable,
            "-m",
            "yt_dlp",
            "--ignore-config",
            "--no-cache-dir",
            "--no-playlist",
            "--no-progress",
            "--no-warnings",
            "--no-colors",
            "--abort-on-unavailable-fragments",
            "--socket-timeout",
            "15",
            "--retries",
            "2",
            "--fragment-retries",
            "2",
            "--match-filters",
            f"!is_live & duration <= {settings.max_duration} & availability =? public",
            "--max-filesize",
            str(settings.max_bytes),
            "--format",
            "bv*+ba/b",
            "--output",
            "video.%(ext)s",
            "--print",
            "after_move:%(.{id,title,description,upload_date,uploader,channel,thumbnail})j",
            "--",
            film.canonical_url,
        ]
        # Keep downloader diagnostics out of logs. They may include signed URLs.
        details_path = directory / "download.jsonl"
        environment = {
            key: value for key, value in os.environ.items() if key != "WHISPER_API_KEY"
        }
        with (
            details_path.open("wb") as details,
            subprocess.Popen(
                command,
                cwd=directory,
                stdout=details,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
                env=environment,
            ) as process,
        ):
            deadline = monotonic() + settings.download_timeout
            try:
                while process.poll() is None:
                    if monotonic() >= deadline:
                        raise DownloadTimeout(
                            "Video download exceeded FILM_DOWNLOAD_TIMEOUT."
                        )
                    # Each track and the growing merged file have the same per-file cap.
                    for path in directory.glob("video.*"):
                        try:
                            if path.stat().st_size > settings.max_bytes:
                                raise DownloadError("Download exceeds FILM_MAX_BYTES.")
                        except FileNotFoundError:
                            continue  # yt-dlp renamed a partial file.
                    sleep(0.1)
            finally:
                if process.returncode is None:
                    try:
                        os.killpg(process.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
            if process.returncode != 0:
                raise DownloadError(
                    "yt-dlp download failed. Check availability, network and Deno."
                )
        try:
            if details_path.stat().st_size > 16 * 1024 * 1024:
                raise DownloadError("yt-dlp returned too much metadata.")
            info = json.loads(details_path.read_text(encoding="utf-8"))
            if not isinstance(info, dict) or info.get("id") != film.video_id:
                raise DownloadError("yt-dlp did not return the requested single film.")
            files = [
                path
                for path in directory.iterdir()
                if re.fullmatch(r"video\.[a-zA-Z0-9]+", path.name) and path.is_file()
            ]
            if len(files) != 1:
                raise DownloadError("yt-dlp did not produce a single video file.")
            size = files[0].stat().st_size
            if not 0 < size <= settings.max_bytes:
                raise DownloadError(
                    "Downloaded media is empty or exceeds FILM_MAX_BYTES."
                )
        except (ValueError, UnicodeError):
            raise DownloadError(
                "yt-dlp produced no usable film. Check duration and size limits."
            ) from None
        return DownloadResult(files[0], source_metadata(film, info))
