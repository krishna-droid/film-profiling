import json
from unittest.mock import Mock

import pytest
from requests import Response, Session

from film_profiling.config import Settings
from film_profiling.exceptions import (
    AuthenticationError,
    InvalidResponse,
    RateLimitError,
    TranscriptionError,
    TranscriptionTimeout,
)
from film_profiling.services import transcription
from film_profiling.services.transcription import WhisperAI

# Reserved test URL. The HTTP session is always mocked.
AUDIO_URL = "https://sample.invalid/fixture.mp3"
UPLOAD_URL = "https://api.whisperai.com/v1/uploads/up_test"


def response(payload=None, status=200, retry_after=None):
    result = Response()
    result.status_code = status
    result._content = json.dumps(payload).encode()
    result._content_consumed = True
    if retry_after is not None:
        result.headers["Retry-After"] = retry_after
    return result


@pytest.fixture
def api(monkeypatch):
    monkeypatch.setattr(transcription, "sleep", Mock())
    session = Mock(spec=Session)
    return WhisperAI(Settings("test-key"), session), session.request


def test_stream_upload_and_successful_poll(api, tmp_path):
    provider, request = api
    audio = tmp_path / "audio.mp3"
    audio.write_bytes(b"audio")
    replies = iter(
        [
            response({"upload_url": UPLOAD_URL}),
            response({"id": "tr_test", "status": "queued"}),
            response({"id": "tr_test", "status": "processing"}),
            response(
                {
                    "id": "tr_test",
                    "status": "completed",
                    "text": "Bonjour",
                    "language_code": "fr",
                    "utterances": [
                        {"text": "Bonjour", "speaker": "A", "start": 0, "end": 10}
                    ],
                }
            ),
        ]
    )

    def send(method, url, **kwargs):
        if url.endswith("/v1/upload"):
            assert method == "POST"
            assert kwargs["data"].read() == b"audio"
            assert kwargs["headers"]["Content-Type"] == "application/octet-stream"
        assert kwargs["headers"]["Authorization"] == "test-key"
        assert kwargs["allow_redirects"] is False
        return next(replies)

    request.side_effect = send
    result = provider.transcribe(audio)
    assert result.text == "Bonjour"
    assert result.language == "fr"
    assert result.segments[0].start_ms == 0
    assert request.call_args_list[1].kwargs["json"] == {
        "audio_url": UPLOAD_URL,
        "speaker_labels": True,
    }
    assert [call.args[0] for call in request.call_args_list] == [
        "POST",
        "POST",
        "GET",
        "GET",
    ]


@pytest.mark.parametrize(
    ("status", "error"),
    [
        (401, AuthenticationError),
        (403, AuthenticationError),
        (429, RateLimitError),
        (503, TranscriptionError),
        (302, TranscriptionError),
    ],
)
def test_submit_is_never_retried(api, status, error):
    provider, request = api
    request.return_value = response(status=status)
    with pytest.raises(error):
        provider.transcribe_url(AUDIO_URL)
    request.assert_called_once()


def test_poll_honors_retry_after_and_accepts_empty_text(api):
    provider, request = api
    request.side_effect = [
        response({"id": "tr_test", "status": "queued"}),
        response(status=429, retry_after="7"),
        response({"id": "tr_test", "status": "completed", "text": ""}),
    ]
    assert provider.transcribe_url(AUDIO_URL).text == ""
    assert [call.args[0] for call in transcription.sleep.call_args_list] == [3, 7]


def test_retry_after_beyond_deadline(api):
    provider, request = api
    request.side_effect = [
        response({"id": "tr_test", "status": "queued"}),
        response(status=429, retry_after="9999"),
    ]
    with pytest.raises(TranscriptionTimeout):
        provider.transcribe_url(AUDIO_URL)
    assert request.call_count == 2


@pytest.mark.parametrize(
    "payload",
    [
        [],
        {},
        {"id": "../bad", "status": "queued"},
        {"id": "tr_test", "status": "ambiguous"},
        {"id": "tr_test", "status": "completed", "text": None},
    ],
)
def test_invalid_response(api, payload):
    provider, request = api
    request.return_value = response(payload)
    with pytest.raises(InvalidResponse):
        provider.transcribe_url(AUDIO_URL)


def test_documented_no_speech(api):
    provider, request = api
    request.return_value = response(
        {
            "id": "tr_test",
            "status": "error",
            "error_code": "no_speech_detected",
        }
    )
    assert provider.transcribe_url(AUDIO_URL).text == ""


def test_unexpected_upload_url_is_never_submitted(api, tmp_path):
    provider, request = api
    audio = tmp_path / "audio.wav"
    audio.touch()
    request.return_value = response({"upload_url": AUDIO_URL})
    with pytest.raises(InvalidResponse):
        provider.transcribe(audio)
    request.assert_called_once()


def test_success_response_has_a_size_limit(api, monkeypatch):
    monkeypatch.setattr(transcription, "_MAX_RESPONSE_BYTES", 32)
    provider, request = api
    request.return_value = response(
        {
            "id": "tr_test",
            "status": "completed",
            "text": "Oversized for this test.",
        }
    )
    with pytest.raises(InvalidResponse, match="response exceeded"):
        provider.transcribe_url(AUDIO_URL)
    assert request.call_args.kwargs["stream"] is True
    request.assert_called_once()


def test_interrupted_poll_response_is_retried(api, monkeypatch):
    from requests.exceptions import ChunkedEncodingError

    provider, request = api
    interrupted = response()
    monkeypatch.setattr(
        interrupted, "iter_content", Mock(side_effect=ChunkedEncodingError)
    )
    request.side_effect = [
        response({"id": "tr_test", "status": "queued"}),
        interrupted,
        response({"id": "tr_test", "status": "completed", "text": "Hello"}),
    ]
    assert provider.transcribe_url(AUDIO_URL).text == "Hello"
    assert [call.args[0] for call in request.call_args_list] == ["POST", "GET", "GET"]
