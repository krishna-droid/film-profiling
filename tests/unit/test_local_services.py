import json
from unittest.mock import Mock

import pytest
from yt_dlp import YoutubeDL

from film_profiling import cli
from film_profiling.config import Settings
from film_profiling.exceptions import (
    ConfigurationError,
    DownloadError,
    DownloadTimeout,
    InvalidURL,
)
from film_profiling.models import Film
from film_profiling.services import downloader
from film_profiling.services.downloader import Downloader
from film_profiling.services.metadata_extractor import extract_technical
from film_profiling.validation import validate_film_url


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://youtu.be/Abc123__-XY", Film("youtube", "Abc123__-XY")),
        ("https://www.youtube.com/watch?v=Abc123__-XY", Film("youtube", "Abc123__-XY")),
        ("https://www.youtube.com/shorts/Abc123__-XY", Film("youtube", "Abc123__-XY")),
        ("https://vimeo.com/123", Film("vimeo", "123")),
        ("https://player.vimeo.com/video/123", Film("vimeo", "123")),
    ],
)
def test_supported_urls(url, expected):
    assert validate_film_url(url) == expected


@pytest.mark.parametrize(
    "url",
    [
        "https://youtube.com.evil.invalid/watch?v=Abc123__-XY",
        "https://youtu.be/Abc123__-XY?list=playlist",
        "https://www.youtube.com/playlist?list=playlist",
        "https://user@vimeo.com/123",
        "https://vimeo.com/123/private-hash",
        "https://player.vimeo.com/video/123?h=private-hash",
        "file:///123",
        "https://vimeo.com:bad/123",
    ],
)
def test_rejected_urls(url):
    with pytest.raises(InvalidURL):
        validate_film_url(url)


def test_configuration(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_text("WHISPER_API_KEY=from-file\nFILM_MAX_BYTES=42\n")
    monkeypatch.setenv("WHISPER_API_KEY", "from-environment")
    monkeypatch.delenv("FILM_MAX_BYTES", raising=False)
    result = Settings.load(env)
    assert result.api_key == "from-environment"
    assert result.max_bytes == 42
    assert "from-environment" not in repr(result)
    monkeypatch.setenv("FILM_MAX_BYTES", "unknown")
    with pytest.raises(ConfigurationError, match="FILM_MAX_BYTES"):
        Settings.load(env)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"api_key": ""},
        {
            "api_key": "test-key",
            "api_base_url": "https://unverified.invalid",
        },
    ],
)
def test_invalid_configuration(kwargs):
    with pytest.raises(ConfigurationError):
        Settings(**kwargs)


def test_downloader_identity_and_curated_source(tmp_path, monkeypatch):
    monkeypatch.setenv("WHISPER_API_KEY", "test-key")
    film = Film("vimeo", "123")

    def spawn(command, *, cwd, stdout, **kwargs):
        assert command[-1] == film.canonical_url
        assert "--ignore-config" in command
        assert "WHISPER_API_KEY" not in kwargs["env"]
        (cwd / "video.mp4").write_bytes(b"media")
        template = command[command.index("--print") + 1].removeprefix("after_move:")
        with YoutubeDL() as ydl:
            output = ydl.evaluate_outtmpl(
                template,
                {
                    "id": "123",
                    "title": "../title",
                    "description": "Film https://private.invalid/x",
                    "upload_date": "20260101",
                    "thumbnail": "https://i.vimeocdn.com/x?token=secret",
                },
            )
        assert json.loads(output)["id"] == film.video_id
        stdout.write(output.encode())
        process = Mock(returncode=0)
        process.poll.return_value = 0
        context = Mock()
        context.__enter__ = Mock(return_value=process)
        context.__exit__ = Mock()
        return context

    monkeypatch.setattr(downloader.subprocess, "Popen", spawn)
    result = Downloader(Settings("test-key")).download(film, tmp_path)
    assert result.path == tmp_path / "video.mp4"
    assert result.source.title == "../title"
    assert result.source.description == "Film [link omitted]"
    assert result.source.upload_date == "2026-01-01"
    assert result.source.thumbnail_url is None
    with pytest.raises(DownloadError, match="FILM_MAX_BYTES"):
        Downloader(Settings("test-key", max_bytes=2)).download(film, tmp_path)


def test_downloader_timeout_ends_process_group(tmp_path, monkeypatch):
    from unittest.mock import MagicMock

    child = MagicMock(returncode=None, pid=123)
    child.poll.return_value = None
    child.__enter__.return_value = child
    monkeypatch.setattr(downloader.subprocess, "Popen", Mock(return_value=child))
    monkeypatch.setattr(downloader, "monotonic", Mock(side_effect=[0, 10]))
    kill = Mock()
    monkeypatch.setattr(downloader.os, "killpg", kill)
    with pytest.raises(DownloadTimeout):
        Downloader(Settings("test-key", download_timeout=1)).download(
            Film("vimeo", "123"),
            tmp_path,
        )
    kill.assert_called_once()


def test_missing_metadata():
    result = extract_technical(
        {"streams": [{"codec_type": "video", "avg_frame_rate": "0/0"}]}
    )
    assert result.duration_seconds is None
    assert result.resolution is None
    assert result.frame_rate is None


def test_cli_arguments(capsys):
    with pytest.raises(SystemExit) as error:
        cli.main([])
    assert error.value.code == 2
    assert cli.main(["--url", "https://unsupported.invalid"]) == 2
    assert "public YouTube or Vimeo" in capsys.readouterr().err


def test_cli_passes_output_and_metadata(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(cli.Settings, "load", lambda: Settings("test-key"))
    process = Mock(
        return_value=Mock(
            transcript_path="transcript.txt", metadata_path="metadata.json"
        )
    )
    monkeypatch.setattr(cli, "Pipeline", Mock(return_value=Mock(process=process)))
    url = "https://vimeo.com/123"
    assert cli.main(["--url", url, "--metadata", "--output-dir", str(tmp_path)]) == 0
    process.assert_called_once_with(url, tmp_path, metadata=True)
    assert capsys.readouterr().out.splitlines() == ["transcript.txt", "metadata.json"]
