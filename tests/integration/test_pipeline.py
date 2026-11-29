import json
import shutil
import subprocess
from pathlib import Path
from unittest.mock import Mock

import pytest

from film_profiling.config import Settings
from film_profiling.exceptions import (
    DuplicateOutput,
    MediaError,
    MissingAudio,
    MissingTool,
)
from film_profiling.models import DownloadResult, SourceMetadata, TranscriptionResult
from film_profiling.pipeline import Pipeline
from film_profiling.services.audio_extractor import AudioExtractor

URL = "https://vimeo.com/123"


@pytest.fixture
def synthetic_video(tmp_path):
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        pytest.skip("Requires FFmpeg and FFprobe")
    target = tmp_path / "synthetic.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=c=black:s=64x48:r=25",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440",
            "-t",
            "1",
            "-c:v",
            "mpeg4",
            "-c:a",
            "aac",
            str(target),
        ],
        check=True,
    )
    return target


@pytest.mark.parametrize("extension", ["mp3", "wav"])
def test_pipeline_with_real_audio_tools_and_mocked_external_services(
    synthetic_video,
    tmp_path,
    extension,
):
    settings = Settings("test-key", audio_format=extension)
    working_dirs = []

    def download(film, directory):
        working_dirs.append(directory)
        video = directory / "video.mp4"
        shutil.copyfile(synthetic_video, video)
        return DownloadResult(
            video, SourceMetadata(film.platform, film.video_id, film.canonical_url)
        )

    def transcribe(audio):
        assert audio == working_dirs[0] / f"audio.{extension}"
        assert audio.stat().st_size > 0
        return TranscriptionResult("Ça marche", "fr")

    backend = Mock(download=Mock(side_effect=download))
    provider = Mock(transcribe=Mock(side_effect=transcribe))
    provider.name = "Fixture"
    pipeline = Pipeline(settings, provider, downloader=backend)
    result = pipeline.process(URL, tmp_path / "output", metadata=True)
    assert result.transcript_path.read_bytes() == "Ça marche".encode()
    data = json.loads(result.metadata_path.read_text())
    assert data["technical"]["resolution"] == "64x48"
    assert data["technical"]["audio_codec"] == "aac"
    assert data["narrative"]["transcription_word_count"] == 2
    assert data["narrative"]["estimated_speakers"] is None
    assert data["processing"]["transcription_provider"] == "Fixture"
    assert not working_dirs[0].exists()
    with pytest.raises(DuplicateOutput):
        pipeline.process(URL, tmp_path / "output")
    provider.transcribe.assert_called_once()


def test_cleanup_on_failure_and_retry(tmp_path):
    settings = Settings("test-key")
    directories = []

    def download(film, directory):
        directories.append(directory)
        return DownloadResult(
            directory / "video.mp4",
            SourceMetadata(film.platform, film.video_id, film.canonical_url),
        )

    backend = Mock(download=Mock(side_effect=download))
    audio = Mock()
    audio.probe.return_value = {"format": {"duration": "20"}}
    audio.extract.return_value = Path("unused")
    provider = Mock()
    provider.transcribe.side_effect = [KeyboardInterrupt, TranscriptionResult("")]
    pipeline = Pipeline(settings, provider, downloader=backend, audio=audio)
    with pytest.raises(KeyboardInterrupt):
        pipeline.process(URL, tmp_path)
    assert not (tmp_path / "vimeo_123").exists()
    result = pipeline.process(URL, tmp_path)
    assert result.transcript_path.read_bytes() == b""
    assert result.metadata_path is None
    assert not any(path.exists() for path in directories)


def test_missing_audio_and_missing_tool(tmp_path, monkeypatch):
    audio = AudioExtractor(Settings("test-key"))
    with pytest.raises(MissingAudio):
        audio.extract(
            tmp_path / "video.mp4", tmp_path, {"streams": [{"codec_type": "video"}]}
        )
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(MissingTool, match="ffprobe"):
        audio.probe(tmp_path / "video.mp4")


def test_corrupt_media(tmp_path):
    if not shutil.which("ffprobe"):
        pytest.skip("Requires FFprobe")
    target = tmp_path / "invalid.mp4"
    target.write_bytes(b"invalid")
    with pytest.raises(MediaError, match="corrupted"):
        AudioExtractor(Settings("test-key")).probe(target)


def test_real_yt_dlp_download_with_local_fixture(
    synthetic_video, tmp_path, monkeypatch
):
    """Replace remote extraction with offline info while running the downloader CLI."""
    from film_profiling.models import Film
    from film_profiling.services import downloader

    info = tmp_path / "fixture.json"
    info.write_text(
        json.dumps(
            {
                "id": "123",
                "title": "Synthetic film",
                "duration": 1,
                "url": synthetic_video.as_uri(),
                "ext": "mp4",
                "vcodec": "mpeg4",
                "acodec": "aac",
            }
        ),
        encoding="utf-8",
    )
    original_popen = subprocess.Popen

    def offline_popen(command, **kwargs):
        command = [*command[:-2], "--enable-file-urls", "--load-info-json", str(info)]
        return original_popen(command, **kwargs)

    monkeypatch.setattr(downloader.subprocess, "Popen", offline_popen)
    work = tmp_path / "job"
    work.mkdir()
    result = downloader.Downloader(Settings("test-key")).download(
        Film("vimeo", "123"), work
    )
    assert result.source.title == "Synthetic film"
    assert result.path.read_bytes() == synthetic_video.read_bytes()


def test_concurrent_duplicate_is_rejected_before_download(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    entered = Event()
    release = Event()

    def download(film, directory):
        entered.set()
        assert release.wait(3)
        return DownloadResult(
            directory / "video.mp4",
            SourceMetadata(film.platform, film.video_id, film.canonical_url),
        )

    settings = Settings("test-key")
    first = Mock(download=Mock(side_effect=download))
    second = Mock()
    audio = Mock()
    audio.probe.return_value = {"format": {"duration": "20"}}
    provider = Mock(transcribe=Mock(return_value=TranscriptionResult("Test")))
    with ThreadPoolExecutor() as pool:
        job = pool.submit(
            Pipeline(settings, provider, downloader=first, audio=audio).process,
            URL,
            tmp_path,
        )
        try:
            assert entered.wait(3)
            with pytest.raises(DuplicateOutput, match="in progress"):
                Pipeline(settings, provider, downloader=second, audio=audio).process(
                    URL, tmp_path
                )
            second.download.assert_not_called()
        finally:
            release.set()
        assert job.result().transcript_path.read_text() == "Test"


def test_pipeline_checks_tools_before_downloading(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path))
    downloader = Mock()
    provider = Mock()
    with pytest.raises(MissingTool, match="ffmpeg"):
        Pipeline(Settings("test-key"), provider, downloader=downloader).process(
            URL, tmp_path
        )
    downloader.download.assert_not_called()
    provider.transcribe.assert_not_called()
