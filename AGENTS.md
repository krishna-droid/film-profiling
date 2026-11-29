# Film Profiling Service

- Install an editable build with `python -m pip install -e '.[dev]'` in a Python 3.11+ virtual environment.
- Validate with `python -m pytest -q`, `ruff check .`, and `ruff format --check .`. Add FFmpeg and FFprobe to PATH to exercise synthetic media cases.
- Keep the CLI thin and preserve `Pipeline.process()` as the worker entry point. Keep provider-specific HTTP code in `services/transcription.py`.
- Use typed result models, safe diagnostics, per-job files and deterministic output paths. Preserve output protection and cleanup.
- Mock network requests and generate synthetic media for automated tests. Run live API checks separately.
- Keep actual credentials, downloaded media and generated results out of Git. Never log API keys, signed media URLs or raw provider responses.
