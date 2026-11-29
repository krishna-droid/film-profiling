from dataclasses import dataclass
from pathlib import Path
from typing import Literal


@dataclass(frozen=True)
class Film:
    platform: Literal["youtube", "vimeo"]
    video_id: str

    @property
    def canonical_url(self) -> str:
        if self.platform == "youtube":
            return f"https://www.youtube.com/watch?v={self.video_id}"
        return f"https://vimeo.com/{self.video_id}"

    @property
    def output_name(self) -> str:
        return f"{self.platform}_{self.video_id}"


@dataclass(frozen=True)
class SourceMetadata:
    platform: str
    video_id: str
    canonical_url: str
    title: str | None = None
    description: str | None = None
    upload_date: str | None = None
    uploader: str | None = None
    thumbnail_url: str | None = None


@dataclass(frozen=True)
class DownloadResult:
    path: Path
    source: SourceMetadata


@dataclass(frozen=True)
class TechnicalMetadata:
    duration_seconds: float | None
    width: int | None
    height: int | None
    resolution: str | None
    aspect_ratio: str | None
    frame_rate: float | None
    video_codec: str | None
    video_bitrate: int | None
    audio_codec: str | None
    audio_bitrate: int | None
    audio_channels: int | None
    audio_sample_rate: int | None
    container_format: str | None


@dataclass(frozen=True)
class DialogueSegment:
    text: str
    start_ms: int | None
    end_ms: int | None
    speaker: str | None


@dataclass(frozen=True)
class TranscriptionResult:
    text: str
    language: str | None = None
    segments: tuple[DialogueSegment, ...] | None = None


@dataclass(frozen=True)
class NarrativeMetadata:
    language: str | None
    transcription_word_count: int
    estimated_words_per_minute: float | None
    estimated_speakers: int | None
    dialogue_segments: tuple[DialogueSegment, ...] | None


@dataclass(frozen=True)
class ProcessingMetadata:
    timestamp_utc: str
    status: str
    transcription_provider: str


@dataclass(frozen=True)
class FilmMetadata:
    schema_version: str
    source: SourceMetadata
    technical: TechnicalMetadata
    narrative: NarrativeMetadata
    processing: ProcessingMetadata


@dataclass(frozen=True)
class ProcessingResult:
    film: Film
    transcript_path: Path
    transcription: TranscriptionResult
    metadata_path: Path | None = None
