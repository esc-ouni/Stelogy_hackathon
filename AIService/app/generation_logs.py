import json
import logging
import os
from dataclasses import dataclass, field
from datetime import UTC, datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path
from time import monotonic


def generation_logger() -> logging.Logger:
    logger = logging.getLogger("ai_service.generation")
    if logger.handlers:
        return logger
    logger.setLevel(logging.INFO)
    logger.propagate = False
    logger.addHandler(logging.StreamHandler())
    path = os.getenv("AI_GENERATION_LOG_PATH")
    if path:
        try:
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            logger.addHandler(RotatingFileHandler(path, maxBytes=2_000_000, backupCount=4, encoding="utf-8"))
        except OSError:
            logger.warning(json.dumps({"event": "persistent_log_unavailable", "path": path}))
    return logger


logger = generation_logger()


@dataclass(frozen=True)
class GenerationTrace:
    job_id: str
    model: str
    streaming: bool
    started: float = field(default_factory=monotonic)

    def event(self, event: str, *, level: int = logging.INFO, **details: object) -> None:
        logger.log(level, json.dumps({
            "timestamp": datetime.now(UTC).isoformat(timespec="milliseconds"),
            "event": event,
            "job_id": self.job_id,
            "model": self.model,
            "streaming": self.streaming,
            "elapsed_ms": round(1000 * (monotonic() - self.started)),
            **details,
        }))
