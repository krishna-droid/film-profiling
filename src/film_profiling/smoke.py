import argparse
import sys

import requests

from .config import Settings
from .exceptions import ProfilingError
from .services.transcription import WhisperAI


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Transcribe a public audio URL with WhisperAI.",
    )
    parser.add_argument("--audio-url", required=True)
    args = parser.parse_args(argv)
    try:
        settings = Settings.load()
        with requests.Session() as session:
            session.trust_env = False
            result = WhisperAI(settings, session).transcribe_url(args.audio_url)
        print(result.text)
        return 0
    except ProfilingError as error:
        print(f"Error: {error}", file=sys.stderr)
        return error.exit_code
    except KeyboardInterrupt:
        print("Interrupted.", file=sys.stderr)
        return 130
