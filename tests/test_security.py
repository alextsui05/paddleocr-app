import base64
import io

import pytest
from PIL import Image

from app import main
from app.security import RateLimiter, match_key, parse_keys


def png_bytes() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (32, 16), "white").save(buf, format="PNG")
    return buf.getvalue()


def basic(password: str, user: str = "me") -> dict:
    token = base64.b64encode(f"{user}:{password}".encode()).decode()
    return {"Authorization": f"Basic {token}"}


def ocr(c, headers=None):
    return c.post("/api/ocr", files={"file": ("a.png", png_bytes(), "image/png")}, headers=headers)


def test_healthz_and_static_are_public(anon):
    assert anon.get("/healthz").status_code == 200
    assert anon.get("/static/app.js").status_code == 200


@pytest.mark.parametrize("path", ["/", "/api/images/abc", "/docs", "/openapi.json"])
def test_other_routes_need_a_key(anon, path):
    r = anon.get(path)
    assert r.status_code == 401
    assert r.headers["WWW-Authenticate"].startswith("Basic ")


def test_ocr_without_key_is_401(anon):
    r = ocr(anon)
    assert r.status_code == 401
    assert r.json()["detail"] == "Missing or invalid API key"


@pytest.mark.parametrize(
    "headers",
    [
        {"Authorization": "Bearer wrong-key"},
        {"Authorization": "Bearer"},
        {"Authorization": "Token test-key"},
        {"Authorization": "Basic not-base64!"},
        basic("wrong-key"),
    ],
)
def test_bad_credentials_are_401(anon, headers):
    assert ocr(anon, headers).status_code == 401


def test_bearer_key_works(anon):
    assert ocr(anon, {"Authorization": "Bearer test-key"}).status_code == 200


def test_second_key_works_for_rotation(anon):
    assert ocr(anon, {"Authorization": "Bearer second-key"}).status_code == 200


def test_basic_auth_password_is_the_key(anon):
    # The browser UI signs in with Basic auth; any user name, the key as password.
    assert anon.get("/", headers=basic("test-key")).status_code == 200
    image_id = ocr(anon, basic("test-key", user="")).json()["image_id"]
    assert anon.get(f"/api/images/{image_id}", headers=basic("test-key")).status_code == 200


def test_ocr_is_rate_limited_per_key(client, anon, monkeypatch):
    monkeypatch.setattr(main, "limiter", RateLimiter(2))
    image_id = ocr(client).json()["image_id"]
    assert ocr(client).status_code == 200
    r = ocr(client)
    assert r.status_code == 429
    assert int(r.headers["Retry-After"]) >= 1
    # Another key has its own bucket.
    assert ocr(anon, {"Authorization": "Bearer second-key"}).status_code == 200
    # Reading images isn't rate limited.
    assert client.get(f"/api/images/{image_id}").status_code == 200


def test_unauthenticated_requests_dont_use_up_the_limit(client, anon, monkeypatch):
    monkeypatch.setattr(main, "limiter", RateLimiter(1))
    for _ in range(3):
        assert ocr(anon).status_code == 401
    assert ocr(client).status_code == 200


def test_token_bucket_refills():
    limiter = RateLimiter(60)  # one token a second
    for _ in range(60):
        assert limiter.hit("a", now=0.0) == 0
    assert limiter.hit("a", now=0.0) == pytest.approx(1.0)
    assert limiter.hit("a", now=0.5) == pytest.approx(0.5)
    assert limiter.hit("a", now=1.0) == 0
    assert limiter.hit("b", now=1.0) == 0


def test_zero_disables_the_limit():
    limiter = RateLimiter(0)
    assert all(limiter.hit("a", now=0.0) == 0 for _ in range(100))


def test_parse_and_match_keys():
    keys = parse_keys(" one, two ,,")
    assert keys == ["one", "two"]
    assert match_key("two", keys) == "two"
    assert match_key("three", keys) is None
    assert match_key(None, keys) is None
    assert parse_keys(None) == []


def test_startup_refuses_without_keys(monkeypatch):
    from fastapi.testclient import TestClient

    monkeypatch.setattr(main, "API_KEYS", [])
    monkeypatch.setattr(main, "AUTH_DISABLED", False)
    with pytest.raises(RuntimeError, match="OCR_API_KEYS"):
        with TestClient(main.app):
            pass


def test_auth_can_be_disabled_for_local_dev(anon, monkeypatch):
    monkeypatch.setattr(main, "API_KEYS", [])
    monkeypatch.setattr(main, "AUTH_DISABLED", True)
    assert anon.get("/").status_code == 200
    assert ocr(anon).status_code == 200
