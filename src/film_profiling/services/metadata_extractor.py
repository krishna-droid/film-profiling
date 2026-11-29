import math
from datetime import UTC, datetime
from fractions import Fraction

from ..models import (
    FilmMetadata,
    NarrativeMetadata,
    ProcessingMetadata,
    SourceMetadata,
    TechnicalMetadata,
    TranscriptionResult,
)


def positive_float(value: object) -> float | None:
    try:
        number = float(str(value))
    except ValueError:
        return None
    return number if math.isfinite(number) and number > 0 else None


def _integer(value: object) -> int | None:
    try:
        number = int(str(value))
    except ValueError:
        return None
    return number if number > 0 else None


def _string(value: object) -> str | None:
    return value if isinstance(value, str) and value not in {"", "N/A", "0:1"} else None


def extract_technical(probe: dict) -> TechnicalMetadata:
    streams = probe.get("streams", [])
    video = next(
        (
            item
            for item in streams
            if item.get("codec_type") == "video"
            and not item.get("disposition", {}).get("attached_pic")
        ),
        {},
    )
    audio = next((item for item in streams if item.get("codec_type") == "audio"), {})
    container = probe.get("format") or {}
    width = _integer(video.get("width"))
    height = _integer(video.get("height"))
    try:
        frame_rate = positive_float(float(Fraction(str(video.get("avg_frame_rate")))))
    except (OverflowError, ValueError, ZeroDivisionError):
        frame_rate = None
    return TechnicalMetadata(
        duration_seconds=positive_float(container.get("duration")),
        width=width,
        height=height,
        resolution=f"{width}x{height}" if width and height else None,
        aspect_ratio=_string(video.get("display_aspect_ratio")),
        frame_rate=frame_rate,
        video_codec=_string(video.get("codec_name")),
        video_bitrate=_integer(video.get("bit_rate")),
        audio_codec=_string(audio.get("codec_name")),
        audio_bitrate=_integer(audio.get("bit_rate")),
        audio_channels=_integer(audio.get("channels")),
        audio_sample_rate=_integer(audio.get("sample_rate")),
        container_format=_string(container.get("format_name")),
    )


def build_metadata(
    source: SourceMetadata,
    technical: TechnicalMetadata,
    transcript: TranscriptionResult,
    provider: str,
) -> FilmMetadata:
    word_count = len(transcript.text.split())
    duration = technical.duration_seconds
    speakers = {
        segment.speaker for segment in transcript.segments or () if segment.speaker
    }
    narrative = NarrativeMetadata(
        transcript.language,
        word_count,
        round(60 * word_count / duration, 2) if duration else None,
        len(speakers) if speakers else None,
        transcript.segments,
    )
    return FilmMetadata(
        "1.0",
        source,
        technical,
        narrative,
        ProcessingMetadata(datetime.now(UTC).isoformat(), "completed", provider),
    )
