import argparse
import sys
from pathlib import Path

import requests

from .config import Settings
from .exceptions import ProfilingError
from .logging_config import configure_logging
from .pipeline import Pipeline
from .services.transcription import WhisperAI
from .validation import validate_film_url


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Transcribe a public YouTube or Vimeo film."
    )
    parser.add_argument("--url", required=True, help="Single public film URL")
    parser.add_argument(
        "--metadata", action="store_true", help="Also generate metadata.json"
    )
    parser.add_argument("--output-dir", type=Path, default=Path("output"))
    args = parser.parse_args(argv)
    configure_logging()
    try:
        validate_film_url(args.url)
        settings = Settings.load()
        with requests.Session() as session:
            session.trust_env = False
            provider = WhisperAI(settings, session)
            result = Pipeline(settings, provider).process(
                args.url,
                args.output_dir,
                metadata=args.metadata,
            )
        print(result.transcript_path)
        if result.metadata_path:
            print(result.metadata_path)
        return 0
    except ProfilingError as error:
        print(f"Error: {error}", file=sys.stderr)
        return error.exit_code
    except KeyboardInterrupt:
        print("Interrupted.", file=sys.stderr)
        return 130
