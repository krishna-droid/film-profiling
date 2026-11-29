import json
import os
import shutil
import subprocess
from pathlib import Path

from ..config import Settings
from ..exceptions import MediaError, MissingAudio, MissingTool


class AudioExtractor:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    @staticmethod
    def _find_tool(tool: str) -> str:
        binary = shutil.which(tool)
        if binary is None:
            raise MissingTool(f"Install {tool} and make it available on PATH.")
        return binary

    def check_tools(self) -> None:
        """Fail before downloading if either required media tool is unavailable."""
        self._find_tool("ffmpeg")
        self._find_tool("ffprobe")

    def _run(self, tool: str, arguments: list[str], failure: str) -> str:
        binary = self._find_tool(tool)
        try:
            result = subprocess.run(
                [binary, *arguments],
                timeout=self.settings.media_timeout,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                check=True,
                encoding="utf-8",
                errors="replace",
                env={
                    key: value
                    for key, value in os.environ.items()
                    if key != "WHISPER_API_KEY"
                },
            )
        except subprocess.TimeoutExpired:
            raise MediaError(f"{tool} exceeded FILM_MEDIA_TIMEOUT.") from None
        except subprocess.CalledProcessError:
            raise MediaError(failure) from None
        return result.stdout

    def probe(self, media: Path) -> dict:
        """Read the container and stream information for a local file."""
        output = self._run(
            "ffprobe",
            [
                "-v",
                "error",
                "-protocol_whitelist",
                "file,pipe",
                "-show_entries",
                "format=duration,format_name:stream=codec_type,codec_name,width,height,"
                "display_aspect_ratio,avg_frame_rate,bit_rate,channels,sample_rate:"
                "stream_disposition=attached_pic",
                "-of",
                "json",
                "-i",
                str(media),
            ],
            "FFprobe could not read the media. It may be corrupted.",
        )
        try:
            result = json.loads(output)
            if (
                not isinstance(result, dict)
                or not isinstance(result.get("streams"), list)
                or any(not isinstance(stream, dict) for stream in result["streams"])
            ):
                raise ValueError
            return result
        except ValueError:
            raise MediaError(
                "FFprobe returned an invalid stream description."
            ) from None

    def extract(self, video: Path, directory: Path, probe: dict) -> Path:
        """Convert the first audio stream to a verified local MP3 or WAV."""
        if not any(stream.get("codec_type") == "audio" for stream in probe["streams"]):
            raise MissingAudio("The film has no audio track.")
        settings = self.settings
        target = directory / f"audio.{settings.audio_format}"
        codec = "libmp3lame" if settings.audio_format == "mp3" else "pcm_s16le"
        self._run(
            "ffmpeg",
            [
                "-nostdin",
                "-v",
                "error",
                "-xerror",
                "-n",
                "-protocol_whitelist",
                "file,pipe",
                "-i",
                str(video),
                "-map",
                "0:a:0",
                "-map_metadata",
                "-1",
                "-map_chapters",
                "-1",
                "-ac",
                str(settings.channels),
                "-ar",
                str(settings.sample_rate),
                "-c:a",
                codec,
                str(target),
            ],
            "FFmpeg could not extract audio from the film.",
        )
        if not target.is_file() or not 0 < target.stat().st_size <= settings.max_bytes:
            raise MediaError(
                "Extracted audio is missing, empty or exceeds FILM_MAX_BYTES."
            )
        result = self.probe(target)
        if not any(stream.get("codec_type") == "audio" for stream in result["streams"]):
            raise MediaError("The extracted file has no readable audio.")
        return target
