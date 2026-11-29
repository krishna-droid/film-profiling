# WhisperAI API integration

The [official OpenAPI document](https://whisperai.com/whisperai-openapi.json),
[Postman collection](https://whisperai.com/whisperai-api.postman_collection.json)
and [API reference](https://whisperai.com/developers/docs) document this workflow.
The provider is WhisperAI.com and the authenticated API origin is
`https://api.whisperai.com`.

| Operation | API behavior |
| --- | --- |
| Authenticate | Raw key in the `Authorization` header |
| Upload | `POST /v1/upload` with the original MP3 or WAV file as an `application/octet-stream` body. The documented response field is `upload_url`. The raw endpoint accepts common audio or video formats and lists a 5 GB provider limit. |
| Start | `POST /v1/transcript` with JSON `audio_url` and `speaker_labels: true`. The URL can be a provider upload reference or a public audio URL. |
| Poll | `GET /v1/transcript/{id}`. Wait through `queued` and `processing`. Terminal states are `completed` and `error`. |
| Read | Use `text` and retain optional `language_code` and `utterances` from the result. The [provider speech-to-text example](https://whisperai.com/speech-to-text-api) shows utterance text, speaker and start/end offsets. |
| No speech | Empty completed text or the documented `no_speech_detected` error code yields an empty text file. Other failed jobs exit with an error. |

The file streams directly to WhisperAI under the account. The upload response is
validated against the documented private API URL shape and passed into the
transcription body. The service saves only the transcript and normalized optional
metadata. Translation is never requested. Authenticated requests disable
redirects, and the CLI uses a session that ignores environment proxy and netrc
settings. HTTP diagnostics report status codes and selected provider error codes
without printing response payloads.

The polling request alone retries transient network and HTTP failures, up to
three retries. A supported `Retry-After` value takes precedence over backoff
when it fits the remaining budget. Upload and submit each make a single attempt.
The client streams API response bodies, checks the deadline as data arrives and limits JSON responses to 32 MiB. HTTP socket timeouts are inactivity limits. If a connection is lost
after submission, a provider job could still exist.

WhisperAI stores uploaded audio privately under the API account. The CLI saves
local results and leaves provider artifacts available in the API account.

The public URL smoke test exercises transcript submission, polling and retrieval.
A film run also exercises private audio upload. The API example implies
millisecond offsets for utterances. The OpenAPI schema leaves those fields open.
