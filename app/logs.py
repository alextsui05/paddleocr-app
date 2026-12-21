"""JSON logging: one object per line on stdout, which Modal and most log viewers read as-is.

Our own log calls pass an event name as the message and the rest as `fields`:

    log.info("request", extra={"fields": {"status": 200, "duration_ms": 12}})
"""
import contextvars
import json
import logging
import os
import re
import sys
import time
import uuid
from datetime import datetime, timezone

# Fields that the request middleware writes into the request's log line. Code that runs
# during the request (the OCR route, the auth check) adds to the same dict.
request_fields: contextvars.ContextVar[dict | None] = contextvars.ContextVar("request_fields", default=None)
# time.perf_counter() when the current request's headers arrived, for timing its stages.
request_started: contextvars.ContextVar[float | None] = contextvars.ContextVar("request_started", default=None)

_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")


def request_id_from(header: str | None) -> str:
    """Reuse a caller's X-Request-ID if it is short and safe to log, else make one."""
    if header and _REQUEST_ID_RE.match(header):
        return header
    return uuid.uuid4().hex[:16]


def add_request_fields(**fields) -> None:
    """Attach fields to the current request's log line (no-op outside a request)."""
    current = request_fields.get()
    if current is not None:
        current.update(fields)


def ms_since(start: float | None) -> int | None:
    """Milliseconds from a time.perf_counter() value until now."""
    return None if start is None else round((time.perf_counter() - start) * 1000)


def process_age_ms() -> int | None:
    """Milliseconds since this process started, from /proc (Linux only; None elsewhere).

    On Modal this covers the container's Python runtime starting up and importing the app.
    """
    try:
        with open("/proc/uptime") as f:
            uptime = float(f.read().split()[0])
        with open("/proc/self/stat") as f:
            # Field 22 (starttime) is in clock ticks since boot; the command name in field 2
            # can contain spaces, so count from the closing parenthesis.
            starttime = int(f.read().rsplit(")", 1)[1].split()[19])
        return max(0, round((uptime - starttime / os.sysconf("SC_CLK_TCK")) * 1000))
    except (OSError, ValueError, IndexError):
        return None


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        ts = datetime.fromtimestamp(record.created, timezone.utc)
        out = {
            "ts": ts.strftime("%Y-%m-%dT%H:%M:%S.") + f"{ts.microsecond // 1000:03d}Z",
            "level": record.levelname,
            "event": record.getMessage(),
        }
        if not record.name.startswith("app."):
            out["logger"] = record.name  # Paddle, uvicorn and other libraries
        out.update(getattr(record, "fields", None) or {})
        if record.exc_info:
            out["exc"] = self.formatException(record.exc_info)
        return json.dumps(out, ensure_ascii=False, default=str)


def setup_logging() -> None:
    """Send all logs to stdout as JSON, at OCR_LOG_LEVEL (default INFO). Safe to call twice."""
    root = logging.getLogger()
    if not any(getattr(h, "_ocr_json", False) for h in root.handlers):
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(JsonFormatter())
        handler._ocr_json = True
        root.addHandler(handler)
    root.setLevel(os.environ.get("OCR_LOG_LEVEL", "INFO").upper())
    # Our middleware logs every request, so uvicorn's own access line would be a duplicate.
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)
