# Film Profiling Service

The service downloads public YouTube and Vimeo films, extracts audio with FFmpeg, and uses WhisperAI to transcribe dialogue in its original language. The CLI and Python pipeline write a UTF-8 transcript and optional JSON metadata.

## Install

Open a terminal in the project root, the directory containing `pyproject.toml`.

Use Python 3.11 or newer, Git, and a build of FFmpeg with FFprobe and the libmp3lame encoder. For YouTube, install a supported JavaScript runtime for yt-dlp. The `yt-dlp[default]` dependency supplies the EJS scripts. Deno is enabled by default. See the [yt-dlp EJS setup guide](https://github.com/yt-dlp/yt-dlp/wiki/EJS).

On macOS, install the dependencies with Homebrew.

```sh
brew install python@3.12 ffmpeg deno
python3.12 -m venv .venv
```

On Linux, for example on a Debian or Ubuntu release with Python 3.11 or newer:

```sh
sudo apt-get install python3 python3-venv ffmpeg git
python3 -m venv .venv
```

Install Deno on Linux for YouTube using the [official Deno installation guide](https://docs.deno.com/runtime/getting_started/installation/). From the project root, finish setup:

```sh
source .venv/bin/activate
python -m pip install -e '.[dev]'
python -m yt_dlp --version
ffmpeg -version
ffprobe -version
deno --version
cp -n .env.example .env
```

For a runtime-only install use `python -m pip install .`.

## Configure

Open the `.env` created during installation and set `WHISPER_API_KEY` to the key from your WhisperAI Developer account. The file is Git-ignored. In deployment, provide settings through environment variables. The environment takes precedence over the `.env` in the working directory. The accepted credential origin is `https://api.whisperai.com`.

| Variable | Default | Meaning |
| --- | --- | --- |
| `WHISPER_API_KEY` | Required | Raw API token |
| `WHISPER_API_BASE_URL` | `https://api.whisperai.com` | Official API origin |
| `WHISPER_HTTP_TIMEOUT` | 30 | Request socket timeout in seconds |
| `WHISPER_POLL_INTERVAL` | 3 | Seconds between job status checks |
| `WHISPER_MAX_WAIT` | 900 | Deadline budget for upload, submission and polling in seconds |
| `FILM_DOWNLOAD_TIMEOUT` | 600 | Download and merge wall-clock limit in seconds |
| `FILM_MAX_DURATION` | 1800 | Maximum film duration in seconds |
| `FILM_MAX_BYTES` | 536870912 | Local per-file media limit in bytes |
| `FILM_MEDIA_TIMEOUT` | 180 | Per-command FFmpeg and FFprobe timeout in seconds |
| `FILM_AUDIO_FORMAT` | `mp3` | `mp3` or `wav` |
| `FILM_AUDIO_SAMPLE_RATE` | 16000 | Output sample rate in Hz. Also accepts 22050, 44100 or 48000. |
| `FILM_AUDIO_CHANNELS` | 1 | One or two output channels |

## Run

From the project root, replace `PASTE_PUBLIC_FILM_URL_HERE` with a public YouTube or Vimeo film URL and run the block. Use media you have permission to download, process, and share with WhisperAI.

```sh
FILM_URL="PASTE_PUBLIC_FILM_URL_HERE"
RUN_DIR="output/run-$(date +%Y%m%d-%H%M%S)"

.venv/bin/python -m film_profiling \
  --url "$FILM_URL" \
  --metadata \
  --output-dir "$RUN_DIR"
```

The command loads credentials, downloads the film, and submits the extracted audio to WhisperAI. Each new transcription may incur a charge. If the shell already exports `WHISPER_API_KEY` and you want this run to use the key from `.env`, start the command with `env -u WHISPER_API_KEY .venv/bin/python`.

The terminal shows progress and prints the output paths on success. Open `transcript.txt` to read the dialogue. The `--metadata` flag also creates `metadata.json`.

```text
output/
  run-<timestamp>/
    <platform>_<video_id>/
      transcript.txt
      metadata.json
```

Run `.venv/bin/python -m film_profiling --help` to see the CLI options.

Existing results are protected by the normalized platform/video ID, including when equivalent URL forms are used. A second job using the same output root and ID gets exit code 6 before it submits a transcription. Use a different output root for an intentional rerun or to generate metadata for a previously processed film. A completed job with no detected speech can produce an empty transcript. A film with no audio track exits with a media error.

Metadata has `schema_version`, `source`, `technical`, `narrative` and `processing` sections. Missing values are JSON `null`. Technical values describe the downloaded film streams. Dialogue timestamps are in milliseconds. Words per minute estimate uses total film duration and a whitespace word count. Speaker labels are anonymous identifiers. Source description text is retained with HTTP(S) links omitted to avoid persisting private or signed URLs. Thumbnails are limited to recognized public platform CDN URLs without queries.

| Exit code | Meaning |
| --- | --- |
| 0 | Success |
| 2 | Invalid arguments, film URL or settings |
| 3 | Download failed or timed out |
| 4 | Invalid or unsupported media, missing FFmpeg/FFprobe, or no audio |
| 5 | WhisperAI request or transcription failed |
| 6 | Existing output, concurrent duplicate, or local file operation failed |
| 130 | Interrupted with Ctrl-C |

## Validate

```sh
python -m pytest -q
ruff check .
ruff format --check .
```

The synthetic media cases are skipped when their required FFmpeg tools are absent.

### Live API smoke test

Set `AUTHORIZED_AUDIO_URL` to a short, publicly reachable audio sample you have permission to share. The command submits one potentially billable transcription and prints the result.

```sh
python scripts/test_whisper_api.py --audio-url "$AUTHORIZED_AUDIO_URL"
```

The smoke test checks credentials, job submission, polling and transcript retrieval. The film CLI also exercises local audio upload.

## Troubleshooting and limits

- If YouTube downloads fail, check Deno and the installed yt-dlp version. Some public films are unavailable from particular networks or regions. This version supports individual public film URLs and uses ordinary platform access.
- If FFmpeg is missing, put both FFmpeg and FFprobe on the invoking process's PATH. If conversion fails for MP3, check for libmp3lame or select WAV.
- For authentication errors, confirm the credential in the WhisperAI Developer account and the environment/.env precedence. For rate limits or delayed jobs, review provider job history before another attempt.
- A failed upload, timeout, interrupt or lost response can leave media or a job at the provider. Review the provider dashboard before rerunning a potentially billed job.
- The per-file download cap checks growing files while yt-dlp runs and validates the completed file. Temporary total disk usage may exceed this ceiling during merging. Keep the output directory on a local filesystem with support for POSIX advisory locks.
- WhisperAI status checks and retries respect the deadline budget. Requests uses socket inactivity timeouts, so an in-flight transfer with continuous or intermittent progress may outlast the overall budget before control returns.
