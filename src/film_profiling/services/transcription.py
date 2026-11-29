import json
import re
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from pathlib import Path
from time import monotonic, sleep
from typing import Protocol
from urllib.parse import urlsplit

import requests

from ..config import Settings
from ..exceptions import (
    AuthenticationError,
    InvalidResponse,
    RateLimitError,
    TranscriptionError,
    TranscriptionTimeout,
)
from ..models import DialogueSegment, TranscriptionResult

_MAX_RESPONSE_BYTES = 32 * 1024 * 1024


class TranscriptionProvider(Protocol):
    name: str

    def transcribe(self, audio: Path) -> TranscriptionResult: ...


def _retry_after(value: str | None, fallback: int) -> float:
    if not value:
        return fallback
    try:
        return max(0, int(value))
    except ValueError:
        try:
            date = parsedate_to_datetime(value)
            if date.tzinfo is None:
                date = date.replace(tzinfo=UTC)
            return max(0, (date - datetime.now(UTC)).total_seconds())
        except (ValueError, OverflowError, TypeError):
            return fallback


def _result(payload: dict) -> TranscriptionResult:
    if "text" not in payload or not isinstance(payload["text"], str):
        raise InvalidResponse("Completed transcription has no valid text field.")
    language = payload.get("language_code")
    utterances = payload.get("utterances")
    segments = None
    if isinstance(utterances, list):
        values = []
        for item in utterances:
            if not isinstance(item, dict) or not isinstance(item.get("text"), str):
                continue
            start, end, speaker = (item.get(key) for key in ("start", "end", "speaker"))
            values.append(
                DialogueSegment(
                    item["text"],
                    start if type(start) is int and start >= 0 else None,
                    end if type(end) is int and end >= 0 else None,
                    speaker if isinstance(speaker, str) else None,
                )
            )
        segments = tuple(values) if values or not utterances else None
    return TranscriptionResult(
        payload["text"],
        language if isinstance(language, str) and language else None,
        segments,
    )


def _read_payload(response: requests.Response, deadline: float) -> dict:
    body = bytearray()
    for chunk in response.iter_content(chunk_size=64 * 1024):
        if monotonic() >= deadline:
            raise TranscriptionTimeout("WhisperAI exceeded WHISPER_MAX_WAIT.")
        if len(body) + len(chunk) > _MAX_RESPONSE_BYTES:
            raise InvalidResponse("WhisperAI response exceeded the 32 MiB limit.")
        body.extend(chunk)
    if monotonic() >= deadline:
        raise TranscriptionTimeout("WhisperAI exceeded WHISPER_MAX_WAIT.")
    try:
        payload = json.loads(body)
    except (ValueError, RecursionError):
        raise InvalidResponse("WhisperAI returned invalid JSON.") from None
    if not isinstance(payload, dict):
        raise InvalidResponse("WhisperAI returned an unexpected JSON shape.")
    return payload


class WhisperAI:
    name = "WhisperAI"

    def __init__(self, settings: Settings, session: requests.Session) -> None:
        self.settings = settings
        self.session = session

    def _request(self, method: str, endpoint: str, deadline: float, **kwargs) -> dict:
        headers = {"Authorization": self.settings.api_key, **kwargs.pop("headers", {})}
        for attempt in range(4):
            remaining = deadline - monotonic()
            if remaining <= 0:
                raise TranscriptionTimeout("WhisperAI exceeded WHISPER_MAX_WAIT.")
            timeout = min(remaining, self.settings.http_timeout)
            delay = self.settings.poll_interval * 2**attempt
            try:
                with self.session.request(
                    method,
                    self.settings.api_base_url.rstrip("/") + endpoint,
                    headers=headers,
                    timeout=timeout,
                    allow_redirects=False,
                    stream=True,
                    **kwargs,
                ) as response:
                    status = response.status_code
                    if status in {401, 403}:
                        raise AuthenticationError(
                            "WhisperAI rejected the API credentials."
                        )
                    if 200 <= status < 300:
                        return _read_payload(response, deadline)
                    if status == 429 and (method != "GET" or attempt == 3):
                        raise RateLimitError("WhisperAI rate limit exceeded.")
                    if (
                        method != "GET"
                        or attempt == 3
                        or status not in {408, 429, 500, 502, 503, 504}
                    ):
                        raise TranscriptionError(
                            f"WhisperAI request failed with HTTP {status}."
                        )
                    delay = _retry_after(response.headers.get("Retry-After"), delay)
            except requests.RequestException:
                if monotonic() >= deadline:
                    raise TranscriptionTimeout(
                        "WhisperAI exceeded WHISPER_MAX_WAIT."
                    ) from None
                if method != "GET" or attempt == 3:
                    raise TranscriptionError(
                        "WhisperAI network request failed. Check connectivity."
                    ) from None
            self._pause(delay, deadline)
        raise AssertionError("Retry loop exhausted")

    @staticmethod
    def _pause(delay: float, deadline: float) -> None:
        if delay >= deadline - monotonic():
            raise TranscriptionTimeout("WhisperAI exceeded WHISPER_MAX_WAIT.")
        sleep(delay)

    def _submit(self, audio_url: str, deadline: float) -> TranscriptionResult:
        payload = self._request(
            "POST",
            "/v1/transcript",
            deadline,
            json={"audio_url": audio_url, "speaker_labels": True},
        )
        job_id = payload.get("id")
        if not isinstance(job_id, str) or not re.fullmatch(
            r"[A-Za-z0-9_-]{1,128}", job_id
        ):
            raise InvalidResponse("WhisperAI did not return a valid job ID.")
        while True:
            if payload.get("id") != job_id:
                raise InvalidResponse(
                    "WhisperAI returned a different or missing job ID."
                )
            status = payload.get("status")
            if status == "completed":
                return _result(payload)
            if status == "error":
                code = payload.get("error_code")
                if code == "no_speech_detected":
                    return TranscriptionResult("")
                if code in (
                    "audio_download_failed",
                    "unsupported_file_type",
                    "no_audio_track",
                    "language_confidence_too_low",
                    "language_feature_unsupported",
                    "transcription_failed",
                ):
                    raise TranscriptionError(
                        f"WhisperAI reported a failed transcription ({code})."
                    )
                raise TranscriptionError("WhisperAI reported a failed transcription.")
            if status not in ("queued", "processing"):
                raise InvalidResponse(
                    "WhisperAI returned an unknown transcription status."
                )
            self._pause(self.settings.poll_interval, deadline)
            payload = self._request("GET", f"/v1/transcript/{job_id}", deadline)

    def transcribe_url(self, audio_url: str) -> TranscriptionResult:
        """Transcribe audio from a public URL."""
        try:
            parts = urlsplit(audio_url)
            valid = (
                parts.scheme in {"http", "https"}
                and parts.hostname
                and parts.username is None
                and not parts.fragment
                and not any(char.isspace() for char in audio_url)
            )
        except ValueError:
            valid = False
        if not valid:
            raise TranscriptionError("Supply a public HTTP(S) audio URL.")
        return self._submit(audio_url, monotonic() + self.settings.max_wait)

    def transcribe(self, audio: Path) -> TranscriptionResult:
        """Stream local audio directly to WhisperAI's private upload endpoint."""
        deadline = monotonic() + self.settings.max_wait
        if audio.suffix.lower() not in {".mp3", ".wav"}:
            raise TranscriptionError("WhisperAI input must be an MP3 or WAV file.")
        with audio.open("rb") as file:
            payload = self._request(
                "POST",
                "/v1/upload",
                deadline,
                data=file,
                headers={"Content-Type": "application/octet-stream"},
            )
        upload_url = payload.get("upload_url")
        if not isinstance(upload_url, str) or not re.fullmatch(
            r"https://api\.whisperai\.com/v1/uploads/[A-Za-z0-9_-]+",
            upload_url,
        ):
            raise InvalidResponse(
                "WhisperAI returned an unexpected private upload URL."
            )
        return self._submit(upload_url, deadline)
