import json
import logging
import re
import uuid
from contextvars import ContextVar
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any, Dict, Optional
from app.settings import settings

request_id_ctx: ContextVar[str] = ContextVar("request_id", default="sys-0000")

# Суворий перелік дозволених полів у журналі (allowlist — захист від витоку тексту та ПДн)
ALLOWED_LOG_FIELDS = frozenset({
    "timestamp",
    "level",
    "request_id",
    "stage",
    "event",
    "provider",
    "provider_kind",
    "model",
    "prompt_version",
    "schema_version",
    "attempt",
    "duration_ms",
    "ttft_ms",
    "queue_ms",
    "status",
    "kind",
    "retryable",
    "cached",
    "fallback",
    "tokens_in",
    "tokens_out",
    "cost_usd",
    "cost_estimated",
    "context_chars",
    "breaker_state",
})

SECRET_PATTERNS = [
    re.compile(r"AIza[0-9A-Za-z\-_]{20,}"),
    re.compile(r"sk-[0-9A-Za-z\-_]{16,}"),
    re.compile(r"ghp_[0-9A-Za-z]{20,}"),
    re.compile(r"\+?380\d{9}"),
    re.compile(r"\b0\d{9}\b"),
]


def mask_sensitive(value: Any) -> Any:
    if not isinstance(value, str):
        return value
    masked = value
    for pattern in SECRET_PATTERNS:
        masked = pattern.sub("[REDACTED]", masked)
    if settings.llm_api_key and len(settings.llm_api_key) > 4 and settings.llm_api_key in masked:
        masked = masked.replace(settings.llm_api_key, "[REDACTED]")
    return masked


class AllowlistAndMaskFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = request_id_ctx.get()
        raw_extra = getattr(record, "structured_data", None)
        clean_data: Dict[str, Any] = {}
        if isinstance(raw_extra, dict):
            for k, v in raw_extra.items():
                if k in ALLOWED_LOG_FIELDS and v is not None:
                    clean_data[k] = mask_sensitive(v)
        record.clean_structured = clean_data
        record.msg = mask_sensitive(str(record.getMessage()))
        record.args = ()
        return True


class JsonLinesFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: Dict[str, Any] = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "request_id": getattr(record, "request_id", "sys-0000"),
            "stage": "general",
            "event": record.getMessage(),
        }
        clean = getattr(record, "clean_structured", {})
        for k, v in clean.items():
            if k in ALLOWED_LOG_FIELDS:
                payload[k] = v
        return json.dumps(payload, ensure_ascii=False)


def setup_logger() -> logging.Logger:
    log_dir = Path(settings.log_dir)
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / settings.log_file

    log = logging.getLogger("delivery_ai")
    log.setLevel(logging.INFO)
    log.handlers.clear()
    log.propagate = False

    allow_filter = AllowlistAndMaskFilter()
    json_formatter = JsonLinesFormatter()

    try:
        file_handler = RotatingFileHandler(
            filename=str(log_path),
            maxBytes=settings.log_max_bytes,
            backupCount=settings.log_backup_count,
            encoding="utf-8",
        )
        file_handler.setFormatter(json_formatter)
        file_handler.addFilter(allow_filter)
        log.addHandler(file_handler)
    except OSError:
        pass

    stream_handler = logging.StreamHandler()
    stream_handler.setFormatter(json_formatter)
    stream_handler.addFilter(allow_filter)
    log.addHandler(stream_handler)

    return log


logger = setup_logger()


def set_request_id(req_id: Optional[str] = None) -> str:
    rid = req_id or f"req-{uuid.uuid4().hex[:8]}"
    request_id_ctx.set(rid)
    return rid


def get_request_id() -> str:
    return request_id_ctx.get()


def log_stage_event(
    stage: str,
    event: str,
    level: str = "INFO",
    **fields: Any,
) -> None:
    data = {"stage": stage, "event": event, **fields}
    lvl = getattr(logging, level.upper(), logging.INFO)
    logger.log(lvl, event, extra={"structured_data": data})
