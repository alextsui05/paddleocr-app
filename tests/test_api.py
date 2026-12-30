import io
import os
import time

from PIL import Image

from app import main


def png_bytes(width: int = 64, height: int = 32, color: str = "white") -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (width, height), color).save(buf, format="PNG")
    return buf.getvalue()


def upload(client, data: bytes, name: str = "test.png"):
    return client.post("/api/ocr", files={"file": (name, data, "image/png")})


def test_healthz_reports_model_loaded(client):
    r = client.get("/healthz")
    assert r.status_code == 200
    assert r.json() == {"status": "ok", "model_loaded": True}


def test_ocr_response_shape(client):
    r = upload(client, png_bytes(64, 32))
    assert r.status_code == 200
    body = r.json()
    assert set(body) == {"image_id", "width", "height", "lines"}
    assert body["image_id"].isalnum()
    assert (body["width"], body["height"]) == (64, 32)

    # The whitespace-only line is dropped and ids stay consecutive.
    lines = body["lines"]
    assert [line["id"] for line in lines] == [0, 1]
    assert [line["text"] for line in lines] == ["你好", "hello world"]
    assert lines[0]["score"] == 0.9123
    assert lines[0]["polygon"] == [[0, 0], [20, 0], [20, 10], [0, 10]]

    # Word boxes are kept only when they reassemble into the line text.
    assert [w["text"] for w in lines[0]["words"]] == ["你", "好"]
    assert lines[0]["words"][1]["polygon"] == [[10, 0], [20, 0], [20, 10], [10, 10]]
    assert "words" not in lines[1]


def test_uploaded_image_is_served(client):
    image_id = upload(client, png_bytes(40, 20)).json()["image_id"]
    r = client.get(f"/api/images/{image_id}")
    assert r.status_code == 200
    assert Image.open(io.BytesIO(r.content)).size == (40, 20)


def test_unknown_or_bad_image_id_is_404(client):
    assert client.get("/api/images/doesnotexist").status_code == 404
    assert client.get("/api/images/not-alnum").status_code == 404


def test_invalid_image_is_400(client):
    r = upload(client, b"this is not an image", name="notes.txt")
    assert r.status_code == 400
    assert r.json()["detail"] == "Not a valid image"


def test_too_many_bytes_is_413(client, monkeypatch):
    monkeypatch.setattr(main, "MAX_BYTES", 100)
    r = upload(client, png_bytes(64, 64, "red") + b"\0" * 200)
    assert r.status_code == 413
    assert "too large" in r.json()["detail"]


def test_too_many_pixels_is_413(client, monkeypatch):
    monkeypatch.setattr(main, "MAX_PIXELS", 100)
    r = upload(client, png_bytes(20, 20))
    assert r.status_code == 413
    assert r.json()["detail"] == "Image has too many pixels"


def test_large_image_is_downscaled(client, monkeypatch):
    monkeypatch.setattr(main, "MAX_SIDE", 50)
    body = upload(client, png_bytes(200, 100)).json()
    assert (body["width"], body["height"]) == (50, 25)


def test_sweep_uploads_removes_only_expired_files(tmp_path):
    old = tmp_path / "old.png"
    new = tmp_path / "new.png"
    other = tmp_path / "keep.txt"
    for path in (old, new, other):
        path.write_bytes(b"x")
    now = time.time()
    os.utime(old, (now - 7200, now - 7200))
    os.utime(other, (now - 7200, now - 7200))

    assert main.sweep_uploads(tmp_path, ttl=3600, now=now) == 1
    assert not old.exists()
    assert new.exists()
    assert other.exists()  # only .png files are managed


def test_ocr_device_env_is_passed_to_paddle(monkeypatch):
    from app import ocr

    loaded = ocr._ocr
    try:
        monkeypatch.setenv("OCR_DEVICE", "cpu")
        ocr.load()
        assert ocr._ocr.kwargs["device"] == "cpu"
        monkeypatch.delenv("OCR_DEVICE")
        ocr.load()
        assert "device" not in ocr._ocr.kwargs
    finally:
        ocr._ocr = loaded


def _last_predict_kwargs() -> dict:
    from app import ocr

    return ocr._ocr.predict_kwargs[-1]


def test_textline_orientation_model_is_loaded(client):
    # Loaded even though it's off by default, so a request can turn it on.
    from app import ocr

    assert ocr._ocr.kwargs["use_textline_orientation"] is True


def test_textline_orientation_defaults_off(client):
    assert upload(client, png_bytes()).status_code == 200
    assert _last_predict_kwargs() == {"use_textline_orientation": False}


def test_textline_orientation_can_be_turned_on_per_request(client):
    for value in ("true", "1", "on"):
        r = client.post(
            "/api/ocr",
            files={"file": ("test.png", png_bytes(), "image/png")},
            data={"textline_orientation": value},
        )
        assert r.status_code == 200
        assert _last_predict_kwargs() == {"use_textline_orientation": True}


def test_textline_orientation_env_default_and_request_override(client, monkeypatch):
    from app import ocr

    monkeypatch.setattr(ocr, "TEXTLINE_ORIENTATION", True)
    assert upload(client, png_bytes()).status_code == 200
    assert _last_predict_kwargs() == {"use_textline_orientation": True}

    r = client.post(
        "/api/ocr",
        files={"file": ("test.png", png_bytes(), "image/png")},
        data={"textline_orientation": "false"},
    )
    assert r.status_code == 200
    assert _last_predict_kwargs() == {"use_textline_orientation": False}


def test_textline_orientation_bad_value_is_422(client):
    r = client.post(
        "/api/ocr",
        files={"file": ("test.png", png_bytes(), "image/png")},
        data={"textline_orientation": "maybe"},
    )
    assert r.status_code == 422


def test_warm_up_runs_the_orientation_model(client):
    from app import ocr

    ocr.warm_up()
    assert _last_predict_kwargs() == {"use_textline_orientation": True}
