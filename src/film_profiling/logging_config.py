import json
import logging
from datetime import UTC, datetime


class JobFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        film = getattr(record, "film", None)
        return json.dumps(
            {
                "time": datetime.now(UTC).isoformat(),
                "level": record.levelname,
                "message": record.getMessage(),
                "stage": getattr(record, "stage", None),
                "film": film.output_name if film else None,
            }
        )


def configure_logging() -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(JobFormatter())
    logging.basicConfig(level=logging.INFO, handlers=[handler])
