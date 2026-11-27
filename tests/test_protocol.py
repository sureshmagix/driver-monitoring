from hashlib import sha256

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from starlette.websockets import WebSocketDisconnect

from driver_monitor.config import RtspConfig, SessionConfig, Thresholds, redact_url
from driver_monitor.models import ModelError, select_backend, verify_model
from driver_monitor.protocol import (
    FRAME,
    HEADER,
    ProtocolError,
    RateLimit,
    decode_jpeg,
    unpack_frame,
)
from driver_monitor.server import app

START = {"type": "start", "v": 1, "source": "file", "backend": "haar"}
ORIGIN = {"origin": "http://localhost"}


def jpeg(width=64, height=64):
    return cv2.imencode(".jpg", np.zeros((height, width, 3), np.uint8))[1].tobytes()


def test_config_bounds_and_url_redaction():
    for extra in ({"fps": 16}, {"quality": 96}, {"source": "rtsp"}, {"width": "640"}):
        with pytest.raises(ValidationError):
            SessionConfig.model_validate(START | extra)
    with pytest.raises(ValidationError):
        Thresholds(blink_min=0.5, blink_max=0.25)
    with pytest.raises(ValidationError):
        RtspConfig(url="file:///secret")
    assert (
        redact_url("rtsp://operator:private@[::1]:554/token?secret=yes")
        == "rtsp://[::1]:554/…"
    )
    assert redact_url("https://secret@example.com") == "Invalid RTSP URL"


def test_model_file_digest_and_missing(tmp_path):
    path = tmp_path / "model.task"
    expected = sha256(b"model").hexdigest()
    with pytest.raises(ModelError, match="missing"):
        verify_model(path, expected)
    path.write_bytes(b"invalid")
    with pytest.raises(ModelError, match="integrity"):
        verify_model(path, expected)
    path.write_bytes(b"model")
    assert verify_model(path, expected) == path


def test_auto_fallback_and_explicit_failure():
    dummy = object()

    def fail():
        raise ModelError("test model missing")

    factory = {"mediapipe": fail, "lbf": fail, "haar": lambda: dummy}
    key, backend, warnings = select_backend("auto", factory)
    assert (key, backend) == ("haar", dummy)
    assert len(warnings) == 2
    with pytest.raises(ModelError, match="Face Landmarker"):
        select_backend("mediapipe", factory)


def test_packet_limits_sequence_and_rate():
    data = HEADER.pack(FRAME, 2, 0.5) + jpeg()
    assert unpack_frame(data, 1)[:2] == (2, 0.5)
    for raw, previous in (
        (data, 2),
        (data[:16], 0),
        (HEADER.pack(FRAME, 2, float("nan")) + jpeg(), 0),
    ):
        with pytest.raises(ProtocolError):
            unpack_frame(raw, previous)
    for invalid in (b"not JPEG", jpeg(width=1281), jpeg()[:-2]):
        with pytest.raises(ProtocolError):
            decode_jpeg(invalid)
    rate = RateLimit(5)
    assert rate.accept(1) and rate.accept(1) and not rate.accept(1)
    assert rate.accept(1.2)


def test_websocket_origin_errors_and_redacted_config():
    with TestClient(app, base_url="http://localhost") as client:
        with (
            pytest.raises(WebSocketDisconnect),
            client.websocket_connect(
                "ws://localhost/ws", headers={"origin": "http://external.test"}
            ),
        ):
            pass
        with client.websocket_connect("ws://localhost/ws", headers=ORIGIN) as socket:
            socket.send_json(START | {"v": True})
            assert socket.receive_json()["type"] == "error"
        with client.websocket_connect("ws://localhost/ws", headers=ORIGIN) as socket:
            socket.send_json(
                START
                | {"source": "rtsp", "rtsp": {"url": "https://private@example.com"}}
            )
            error = socket.receive_json()
            assert error["type"] == "error"
            assert "private" not in error["detail"]
        assert client.get("/").status_code == 200
        assert client.get("/api/options").json()["version"] == 1


def test_socket_result_does_not_leak_session_after_disconnect():
    with TestClient(app, base_url="http://localhost") as client:
        with client.websocket_connect("ws://localhost/ws", headers=ORIGIN) as socket:
            socket.send_json(START)
            ready = socket.receive_json()
            assert ready["type"] == "ready"
            assert ready["capabilities"] == ["face"]
            assert socket.receive_json()["state"] == "waiting"
            socket.send_bytes(HEADER.pack(FRAME, 1, 1.0) + jpeg())
            result = socket.receive_json()
            assert result["session"] == ready["session"]
            assert result["frame"] == 1
            assert result["readings"]["left_eye"]["status"] == "Not available"
            socket.send_json({"type": "reset", "v": 1})
            assert socket.receive_json()["state"] == "waiting"
            socket.send_bytes(HEADER.pack(FRAME, 2, 0.1) + jpeg())
            assert socket.receive_json()["frame"] == 2
        assert app.state.active is False
        with client.websocket_connect("ws://localhost/ws", headers=ORIGIN) as socket:
            socket.send_json(START)
            assert socket.receive_json()["session"] != ready["session"]
            assert socket.receive_json()["state"] == "waiting"
            socket.send_bytes(HEADER.pack(FRAME, 1, 0.25) + b"fake")
            assert socket.receive_json()["type"] == "error"


def test_only_one_active_session():
    with (
        TestClient(app, base_url="http://localhost") as client,
        client.websocket_connect("ws://localhost/ws", headers=ORIGIN) as first,
    ):
        first.send_json(START)
        assert first.receive_json()["type"] == "ready"
        with client.websocket_connect("ws://localhost/ws", headers=ORIGIN) as second:
            second.send_json(START)
            assert "Another" in second.receive_json()["detail"]


def test_model_runtime_error_closes_and_redacts(monkeypatch):
    from driver_monitor import server

    class FailedDetector:
        closed = False

        def detect(self, image):
            raise RuntimeError("private diagnostic from native runtime")

        def close(self):
            self.closed = True

    detector = FailedDetector()
    monkeypatch.setattr(
        server, "select_backend", lambda backend: ("haar", detector, [])
    )
    with (
        TestClient(app, base_url="http://localhost") as client,
        client.websocket_connect("ws://localhost/ws", headers=ORIGIN) as socket,
    ):
        socket.send_json(START)
        assert socket.receive_json()["type"] == "ready"
        assert socket.receive_json()["state"] == "waiting"
        socket.send_bytes(HEADER.pack(FRAME, 1, 1.0) + jpeg())
        failure = socket.receive_json()
        assert failure["type"] == "error" and failure["code"] == "model"
        assert "private" not in failure["detail"]
        with pytest.raises(WebSocketDisconnect):
            socket.receive_json()
    assert detector.closed
    assert app.state.active is False
