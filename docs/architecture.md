# Architecture

The CLI loads immutable settings and delegates to `Pipeline.process()`.
Python callers can instantiate the same pipeline with a provider implementing
`TranscriptionProvider`. Each concurrent job uses its own pipeline and HTTP session.

1. Normalize the URL into a platform/video ID. With the per-ID lock held, check whether the deterministic result directory already exists and verify FFmpeg and FFprobe are installed.
2. Create an isolated temporary job directory. Run yt-dlp with a fixed file stem and small, selected JSON projection. Enforce time, duration and per-file limits. Normalize source fields.
3. Probe the media with FFprobe. Use the measured duration to recheck the duration limit. Extract the first audio stream with FFmpeg and probe the resulting MP3 or WAV.
4. Pass the local audio path to the configured provider. WhisperAI streams it to its private upload endpoint, creates a job, then polls for a terminal state.
5. Write the UTF-8 text and optional metadata to a private staging directory on the output filesystem. Rename the result directory into place and return its paths with the typed result.

```python
from pathlib import Path

import requests

from film_profiling.config import Settings
from film_profiling.pipeline import Pipeline
from film_profiling.services.transcription import WhisperAI


def profile_film(url: str, output_dir: Path):
    settings = Settings.load()
    with requests.Session() as session:
        session.trust_env = False
        return Pipeline(settings, WhisperAI(settings, session)).process(
            url,
            output_dir,
            metadata=True,
        )
```

The download subprocess runs in its own process group so a timeout or Ctrl-C
can stop its helper processes. The per-job directory and staged output are
managed by context managers. Empty lock files persist under `.locks/` and
POSIX releases their advisory locks on process exit. Cooperating processes that
share the same output root share those locks. Atomic rename prevents readers
from seeing a half-written result set. Forced termination or power loss can
leave staging directories or temporary files and does not cancel provider
jobs. Remove abandoned staging directories after verifying no workers are active.

Unit tests mock the downloader process and the HTTP API. Integration tests use
real FFmpeg/FFprobe on synthetic media with mock platform and provider services.
