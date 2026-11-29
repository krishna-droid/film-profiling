import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import dotenv_values

from .exceptions import ConfigurationError

API_ORIGIN = "https://api.whisperai.com"


@dataclass(frozen=True)
class Settings:
    api_key: str = field(repr=False)
    api_base_url: str = API_ORIGIN
    http_timeout: int = 30
    poll_interval: int = 3
    max_wait: int = 900
    download_timeout: int = 600
    max_duration: int = 1800
    max_bytes: int = 512 * 1024 * 1024
    media_timeout: int = 180
    audio_format: str = "mp3"
    sample_rate: int = 16000
    channels: int = 1

    def __post_init__(self) -> None:
        if (
            not self.api_key
            or not self.api_key.isascii()
            or any(not 33 <= ord(char) <= 126 for char in self.api_key)
        ):
            raise ConfigurationError(
                "Set a valid WHISPER_API_KEY in .env or the environment."
            )
        if self.api_base_url.rstrip("/") != API_ORIGIN:
            raise ConfigurationError(
                "WHISPER_API_BASE_URL must be the official WhisperAI origin."
            )
        positive = (
            self.http_timeout,
            self.poll_interval,
            self.max_wait,
            self.download_timeout,
            self.max_duration,
            self.max_bytes,
            self.media_timeout,
        )
        if any(value <= 0 for value in positive):
            raise ConfigurationError(
                "Timeouts, polling intervals and limits must be positive."
            )
        if self.audio_format not in {"mp3", "wav"}:
            raise ConfigurationError("FILM_AUDIO_FORMAT must be mp3 or wav.")
        if self.channels not in {1, 2} or self.sample_rate not in {
            16000,
            22050,
            44100,
            48000,
        }:
            raise ConfigurationError("Use 1 or 2 channels and a supported sample rate.")

    @classmethod
    def load(cls, path: Path | None = None) -> "Settings":
        """Read the current directory's .env. Process variables take precedence."""
        try:
            values = {
                **dotenv_values(path or Path.cwd() / ".env", interpolate=False),
                **os.environ,
            }
        except OSError:
            raise ConfigurationError("Could not read the .env file.") from None

        def number(key: str, default: int) -> int:
            try:
                return int(values.get(key) or str(default))
            except ValueError:
                raise ConfigurationError(f"{key} must be an integer.") from None

        return cls(
            api_key=(values.get("WHISPER_API_KEY") or "").strip(),
            api_base_url=values.get("WHISPER_API_BASE_URL") or API_ORIGIN,
            http_timeout=number("WHISPER_HTTP_TIMEOUT", 30),
            poll_interval=number("WHISPER_POLL_INTERVAL", 3),
            max_wait=number("WHISPER_MAX_WAIT", 900),
            download_timeout=number("FILM_DOWNLOAD_TIMEOUT", 600),
            max_duration=number("FILM_MAX_DURATION", 1800),
            max_bytes=number("FILM_MAX_BYTES", 512 * 1024 * 1024),
            media_timeout=number("FILM_MEDIA_TIMEOUT", 180),
            audio_format=values.get("FILM_AUDIO_FORMAT") or "mp3",
            sample_rate=number("FILM_AUDIO_SAMPLE_RATE", 16000),
            channels=number("FILM_AUDIO_CHANNELS", 1),
        )
