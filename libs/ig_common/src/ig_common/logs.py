"""JSON log lines with ECS field names, one event per line on standard output (11 §7).

Context travels in `extra=`: `logger.info("...", extra={"job_id": ..., "corpus_id": ...})`. Never log document text,
prompts, completions or credentials.
"""

import json
import logging
import sys
from datetime import UTC, datetime

CONTEXT = ("corpus_id", "job_id", "correlation_id", "trace_id", "operation")


class EcsFormatter(logging.Formatter):
    def __init__(self, service: str) -> None:
        super().__init__()
        self.service = service

    def format(self, record: logging.LogRecord) -> str:
        doc: dict[str, object] = {
            "@timestamp": datetime.fromtimestamp(record.created, UTC)
            .isoformat(timespec="milliseconds")
            .replace("+00:00", "Z"),
            "log.level": record.levelname.lower(),
            "log.logger": record.name,
            "service.name": self.service,
            "message": record.getMessage(),
        }
        doc.update({key: value for key in CONTEXT if (value := getattr(record, key, None)) is not None})
        if record.exc_info:
            doc["error.stack_trace"] = self.formatException(record.exc_info)
        return json.dumps(doc, ensure_ascii=False, default=str)


def configure(service: str, level: str = "info") -> None:
    """Route the root logger to standard output as JSON; replaces any handler set before."""
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(EcsFormatter(service))
    logging.basicConfig(level=level.upper(), handlers=[handler], force=True)
