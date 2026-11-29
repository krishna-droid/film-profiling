import fcntl
import json
import logging
import tempfile
from dataclasses import asdict
from pathlib import Path

from .config import Settings
from .exceptions import DuplicateOutput, MediaError, OutputError
from .models import ProcessingResult
from .services.audio_extractor import AudioExtractor
from .services.downloader import Downloader
from .services.metadata_extractor import build_metadata, extract_technical
from .services.transcription import TranscriptionProvider
from .validation import validate_film_url

logger = logging.getLogger(__name__)


class Pipeline:
    """Process one film. Separate instances can run concurrently."""

    def __init__(
        self,
        settings: Settings,
        provider: TranscriptionProvider,
        *,
        downloader: Downloader | None = None,
        audio: AudioExtractor | None = None,
    ) -> None:
        self.settings = settings
        self.provider = provider
        self.downloader = downloader if downloader is not None else Downloader(settings)
        self.audio = audio if audio is not None else AudioExtractor(settings)

    def process(
        self,
        url: str,
        output_dir: Path = Path("output"),
        *,
        metadata: bool = False,
    ) -> ProcessingResult:
        film = validate_film_url(url)
        target = output_dir / film.output_name
        try:
            output_dir.mkdir(parents=True, exist_ok=True)
            # Keep lock files to avoid inode races. The OS releases their locks.
            lock_dir = output_dir / ".locks"
            lock_dir.mkdir(exist_ok=True)
            with (lock_dir / film.output_name).open("a") as lock:
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    raise DuplicateOutput(
                        f"Job already in progress for {film.output_name}."
                    )
                if target.exists() or target.is_symlink():
                    raise DuplicateOutput(
                        f"Output already exists for {film.output_name}."
                    )
                self.audio.check_tools()
                with tempfile.TemporaryDirectory(prefix="film-profiling-") as work:
                    job = Path(work)
                    logger.info(
                        "Downloading film", extra={"stage": "download", "film": film}
                    )
                    downloaded = self.downloader.download(film, job)
                    probe = self.audio.probe(downloaded.path)
                    technical = extract_technical(probe)
                    duration = technical.duration_seconds
                    if duration is not None and duration > self.settings.max_duration:
                        raise MediaError("Film exceeds FILM_MAX_DURATION.")
                    if duration is None:
                        raise MediaError(
                            "Film duration is unavailable. Cannot enforce the limit."
                        )
                    logger.info(
                        "Extracting audio", extra={"stage": "audio", "film": film}
                    )
                    path = self.audio.extract(downloaded.path, job, probe)
                    logger.info(
                        "Transcribing audio",
                        extra={"stage": "transcription", "film": film},
                    )
                    transcript = self.provider.transcribe(path)
                    with tempfile.TemporaryDirectory(
                        prefix=".staging-", dir=output_dir
                    ) as stage:
                        staging = Path(stage) / "result"
                        staging.mkdir(mode=0o700)
                        (staging / "transcript.txt").write_text(
                            transcript.text, encoding="utf-8"
                        )
                        if metadata:
                            profile = build_metadata(
                                downloaded.source,
                                technical,
                                transcript,
                                self.provider.name,
                            )
                            (staging / "metadata.json").write_text(
                                json.dumps(
                                    asdict(profile), ensure_ascii=False, indent=2
                                )
                                + "\n",
                                encoding="utf-8",
                            )
                        if target.exists() or target.is_symlink():
                            raise DuplicateOutput(
                                f"Output already exists for {film.output_name}."
                            )
                        staging.rename(target)
        except (OSError, UnicodeError):
            raise OutputError(
                "Could not read or write job files. Check permissions and free space."
            ) from None
        return ProcessingResult(
            film,
            target / "transcript.txt",
            transcript,
            target / "metadata.json" if metadata else None,
        )
