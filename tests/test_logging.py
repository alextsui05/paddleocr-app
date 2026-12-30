import io
import json
import logging

import pytest
from PIL import Image

from app import main, ocr
from app.logs import JsonFormatter, process_age_ms, request_id_from
from app.security import RateLimiter


def png_bytes(width: int = 48, height: int = 24) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (width, height), "white").save(buf, format="PNG")
    return buf.getvalue()


def upload(c, headers=None):
    return c.post("/api/ocr", files={"file": ("a.png", png_bytes(), "image/png")}, headers=headers)


def request_records(caplog):
    return [r for r in caplog.records if r.name == "app.access"]


@pytest.fixture
def logs(caplog):
    caplog.set_level(logging.DEBUG, logger="app.access")
    return caplog


def test_ocr_request_is_logged_with_image_and_timing_fields(client, logs):
    r = upload(client)
    assert r.status_code == 200
    (record,) = request_records(logs)
    f = record.fields
    assert record.levelno == logging.INFO
    assert f["request_id"] == r.headers["X-Request-ID"]
    assert (f["method"], f["path"], f["status"]) == ("POST", "/api/ocr", 200)
    assert f["client"].startswith("key:")
    assert f["image_bytes"] == len(png_bytes())
    assert (f["width"], f["height"], f["lines"]) == (48, 24, 2)
    assert f["textline_orientation"] is False
    for key in ("duration_ms", "receive_ms", "read_ms", "decode_ms", "save_ms", "lock_wait_ms", "ocr_ms"):
        assert isinstance(f[key], int) and f[key] >= 0


def test_caller_request_id_is_reused_and_unsafe_ones_replaced(client, logs):
    r = client.get("/healthz", headers={"X-Request-ID": "fastapi-app.42"})
    assert r.headers["X-Request-ID"] == "fastapi-app.42"
    r = client.get("/healthz", headers={"X-Request-ID": "bad id\nwith newline"})
    assert r.headers["X-Request-ID"] != "bad id\nwith newline"
    assert len(r.headers["X-Request-ID"]) == 16


def test_request_id_from():
    assert request_id_from("abc-123") == "abc-123"
    assert request_id_from("x" * 65) != "x" * 65
    assert request_id_from(None) != request_id_from(None)


def test_health_checks_log_at_debug(client, logs):
    client.get("/healthz")
    (record,) = request_records(logs)
    assert record.levelno == logging.DEBUG


def test_refused_requests_are_logged(anon, client, logs, monkeypatch):
    assert upload(anon).status_code == 401
    monkeypatch.setattr(main, "limiter", RateLimiter(1))
    upload(client)
    assert upload(client).status_code == 429
    unauthorized, _, limited = request_records(logs)
    assert unauthorized.fields["status"] == 401
    assert unauthorized.fields["client"] is None
    assert limited.levelno == logging.WARNING
    assert limited.fields["retry_after_s"] >= 1


def test_server_error_is_logged_with_traceback(client, logs, monkeypatch):
    from fastapi.testclient import TestClient

    def boom(img, timings=None, textline_orientation=None):
        raise RuntimeError("paddle exploded")

    monkeypatch.setattr(ocr, "run", boom)
    c = TestClient(main.app, raise_server_exceptions=False, headers=dict(client.headers))
    assert upload(c).status_code == 500
    (record,) = request_records(logs)
    assert record.levelno == logging.ERROR
    assert record.fields["status"] == 500
    assert "paddle exploded" in JsonFormatter().format(record)


def test_formatter_writes_one_json_object():
    record = logging.LogRecord("app.access", logging.INFO, __file__, 1, "request", None, None)
    record.fields = {"status": 200, "text": "你好"}
    line = JsonFormatter().format(record)
    assert "\n" not in line
    out = json.loads(line)
    assert out["event"] == "request"
    assert out["level"] == "INFO"
    assert out["status"] == 200
    assert out["ts"].endswith("Z")
    assert "logger" not in out  # only shown for library loggers

    other = logging.LogRecord("paddlex", logging.WARNING, __file__, 1, "hello %s", ("world",), None)
    assert json.loads(JsonFormatter().format(other)) | {"ts": ""} == {
        "ts": "", "level": "WARNING", "event": "hello world", "logger": "paddlex"
    }


def test_process_age_is_measured_on_linux():
    age = process_age_ms()
    assert isinstance(age, int) and age >= 0


def test_import_time_is_recorded():
    assert isinstance(main.IMPORTS_MS, int) and main.IMPORTS_MS >= 0
