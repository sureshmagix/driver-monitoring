import asyncio
import os
import time
from collections import deque
from contextlib import suppress
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

import cv2
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse
from pydantic import ValidationError
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.staticfiles import StaticFiles

from .config import SessionConfig, Thresholds, redact_url
from .metrics import Monitor
from .models import CAPABILITIES, NAMES, ModelError, availability, select_backend
from .protocol import (
    VERSION,
    ProtocolError,
    RateLimit,
    decode_jpeg,
    pack_preview,
    parse_control,
    parse_json,
    unpack_frame,
)
from .rtsp import RtspCapture, available, fresh

STATIC = Path(__file__).with_name("static")
STALE = 1.25
app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
app.state.active = False
hosts = os.environ.get("DRIVER_MONITOR_HOSTS", "localhost,127.0.0.1")
app.add_middleware(TrustedHostMiddleware, allowed_hosts=hosts.split(","))
app.mount("/assets", StaticFiles(directory=STATIC), name="assets")


@app.middleware("http")
async def privacy_headers(request, call_next):
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; img-src 'self' blob: data:; media-src 'self' blob:; "
        "connect-src 'self'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'"
    )
    return response


@app.get("/")
async def index():
    return FileResponse(STATIC / "index.html")


@app.get("/api/options")
async def options():
    return JSONResponse(
        {
            "version": VERSION,
            "thresholds": Thresholds().model_dump(),
            "backends": [
                {
                    "id": key,
                    "name": name,
                    "capabilities": CAPABILITIES[key],
                    "unavailable": availability(key),
                }
                for key, name in NAMES.items()
            ],
            "rtsp": {
                "available": available(),
                "transports": ["tcp", "udp"] if available() else [],
            },
        }
    )


def same_origin(socket):
    headers = socket.headers
    scheme = "https" if socket.url.scheme == "wss" else "http"
    try:
        origin = urlsplit(headers.get("origin", ""))
        return (
            origin.scheme == scheme
            and origin.netloc.lower() == headers.get("host", "").lower()
            and not (origin.path or origin.query or origin.fragment or origin.username)
        )
    except ValueError:
        return False


def embed_values(observation):
    return {
        name: round(value, 4)
        for name, value in observation.values.items()
        if name != "smile"
    }


class Session:
    def __init__(self, socket, config):
        self.socket = socket
        self.config = config
        self.id = uuid4().hex
        self.analysis_times = deque(maxlen=20)
        self.detector = None
        self.capture = None
        self.pending = None

    async def send(self, message_type, **data):
        await asyncio.wait_for(
            self.socket.send_json(
                dict(type=message_type, v=VERSION, session=self.id, **data)
            ),
            3,
        )

    async def status(self, state, detail, **data):
        await self.send("status", state=state, detail=detail, **data)

    async def run(self):
        key, self.detector, reasons = await asyncio.to_thread(
            select_backend, self.config.backend
        )
        calibration = self.config.calibration
        calibrated = calibration is not None and calibration.backend == key
        if calibrated:
            thresholds = Thresholds.model_validate(
                self.config.thresholds.model_dump() | calibration.threshold
            )
            self.config = self.config.model_copy(update={"thresholds": thresholds})
        self.monitor = Monitor(self.config, CAPABILITIES[key])
        await self.send(
            "ready",
            backend=key,
            name=NAMES[key],
            capabilities=CAPABILITIES[key],
            fallback=reasons,
            source=self.config.source,
            calibrated=calibrated,
            recalibrate=calibration is not None and not calibrated,
        )
        if self.config.rtsp:
            await self.run_rtsp()
        else:
            await self.run_browser()

    async def close(self):
        if self.capture:
            await self.capture.close()
        if self.pending:
            with suppress(Exception):
                await self.pending
        if self.detector:
            with suppress(Exception):
                await asyncio.to_thread(self.detector.close)

    def result(self, image, frame_id, stamp, observation, start, capture_fps=None):
        now = time.monotonic()
        self.analysis_times.append(now)
        times = self.analysis_times
        fps = (
            (len(times) - 1) / (times[-1] - times[0])
            if len(times) > 1 and times[-1] > times[0]
            else None
        )
        height, width = image.shape[:2]
        metrics = self.monitor.observe(stamp, observation)
        return self.send(
            "result",
            frame=frame_id,
            stamp=stamp,
            width=width,
            height=height,
            boxes=observation.boxes,
            points=observation.points,
            outlines=observation.outlines,
            values=embed_values(observation),
            analysis_fps=round(fps, 1) if fps is not None else None,
            capture_fps=capture_fps,
            latency_ms=round((now - start) * 1000),
            **metrics,
        )

    async def run_browser(self):
        clock = time.monotonic
        limiter = RateLimit(self.config.fps)
        previous_id = 0
        previous_stamp = None
        waiting = None
        await self.status("waiting", "Waiting for browser frames")
        while True:
            try:
                message = await asyncio.wait_for(
                    self.socket.receive(), STALE if waiting is None else 45
                )
            except TimeoutError:
                if waiting is not None:
                    return
                waiting = "waiting"
                self.monitor.reset()
                self.analysis_times.clear()
                await self.status("waiting", "No recent browser frames")
                continue
            if message["type"] == "websocket.disconnect":
                return
            if message.get("text") is not None:
                if parse_control(message["text"], "stop", "reset") == "stop":
                    return
                self.monitor.reset()
                self.analysis_times.clear()
                previous_stamp = None
                waiting = "waiting"
                await self.status("waiting", "Observation window cleared")
                continue
            frame_id, stamp, jpeg = unpack_frame(
                message.get("bytes") or b"", previous_id
            )
            now = clock()
            if not limiter.accept(now):
                raise ProtocolError("Frame rate exceeds session limit")
            if previous_stamp is not None and stamp <= previous_stamp:
                raise ProtocolError("Frame timestamps must increase between resets")
            previous_id, previous_stamp, waiting = frame_id, stamp, None
            image, observation = await asyncio.to_thread(self.decode_and_detect, jpeg)
            if clock() - now > STALE:
                self.monitor.reset()
                await self.status(
                    "waiting",
                    "Analysis exceeded the live result age limit",
                    frame=frame_id,
                )
                continue
            await self.result(image, frame_id, stamp, observation, now)

    def decode_and_detect(self, jpeg):
        image = decode_jpeg(jpeg)
        if image.shape[1] > self.config.width:
            raise ProtocolError("JPEG width exceeds the configured session limit")
        return image, self.infer(image)

    def infer(self, image):
        try:
            return self.detector.detect(image)
        except Exception:  # noqa: BLE001 - adapter libraries expose different runtime exceptions.
            raise ModelError(
                "Model inference failed. Restart the session with Automatic or another backend."
            ) from None

    async def run_rtsp(self):
        capture = self.capture = RtspCapture(self.config.rtsp, self.config.width)
        capture.start()
        control = asyncio.create_task(self.socket.receive())
        job_frame = None
        state_key = None
        last_preview = last_analysis = 0
        next_preview = next_analysis = 0.0
        try:
            while not control.done():
                now = time.monotonic()
                latest = capture.latest
                current = latest.frame
                state = (
                    capture.state
                    if fresh(current, now, STALE) or not current
                    else "waiting"
                )
                detail = (
                    capture.detail
                    if state != "waiting"
                    else "Waiting for a fresh decoded frame"
                )
                key = (latest.generation, state)
                if key != state_key:
                    generation_changed = (
                        state_key is not None and key[0] != state_key[0]
                    )
                    if state != "streaming" or generation_changed:
                        self.monitor.reset()
                        self.analysis_times.clear()
                    if state == "streaming" and generation_changed:
                        await self.status(
                            "reconnecting", "Stream reopened after capture loss"
                        )
                    state_key = key
                    await self.status(
                        state, detail, endpoint=redact_url(self.config.rtsp.url)
                    )
                if state == "disconnected":
                    return
                if self.pending and self.pending.done():
                    job = self.pending
                    self.pending = None
                    observation = job.result()
                    if (
                        state == "streaming"
                        and job_frame.generation == latest.generation
                        and fresh(job_frame, now, STALE)
                    ):
                        await self.result(
                            job_frame.image,
                            job_frame.id,
                            job_frame.stamp,
                            observation,
                            job_frame.stamp,
                            latest.fps,
                        )
                if state == "streaming":
                    if (
                        not self.pending
                        and now >= next_analysis
                        and (frame := latest.after(last_analysis))
                    ):
                        job_frame = frame
                        last_analysis = frame.id
                        next_analysis = now + 1 / self.config.fps
                        self.pending = asyncio.create_task(
                            asyncio.to_thread(self.infer, frame.image)
                        )
                    if now >= next_preview and (frame := latest.after(last_preview)):
                        last_preview = frame.id
                        next_preview = now + 1 / self.config.rtsp.preview_fps
                        jpeg = await asyncio.to_thread(
                            encode_preview, frame.image, self.config.quality
                        )
                        if frame.generation == latest.generation and fresh(
                            frame, max_age=STALE
                        ):
                            data = pack_preview(frame.id, frame.stamp, jpeg)
                            await asyncio.wait_for(self.socket.send_bytes(data), 3)
                await asyncio.sleep(0.01)
            message = control.result()
            if message["type"] != "websocket.disconnect":
                parse_control(message.get("text"), "stop")
        finally:
            control.cancel()
            with suppress(asyncio.CancelledError):
                await control


def encode_preview(image, quality):
    ok, data = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, quality])
    if not ok:
        raise ProtocolError("Could not encode RTSP preview")
    return data.tobytes()


@app.websocket("/ws")
async def websocket(socket: WebSocket):
    if not same_origin(socket):
        await socket.close(1008)
        return
    await socket.accept()
    owns_session = False
    session = None
    try:
        message = await asyncio.wait_for(socket.receive(), 8)
        if message["type"] == "websocket.disconnect":
            return
        start = parse_json(message.get("text"))
        if (
            not isinstance(start, dict)
            or type(start.get("v")) is not int
            or start.get("v") != VERSION
        ):
            raise ProtocolError("Expected protocol version 1")
        test = start.get("type") == "test"
        if test:
            start["type"] = "start"
            if start.get("source") != "rtsp":
                raise ProtocolError("Test Connection requires an RTSP source")
        config = SessionConfig.model_validate(start)
        if app.state.active:
            raise ProtocolError(
                "Another local session is active. Stop it before opening a new source."
            )
        app.state.active = owns_session = True
        session = Session(socket, config)
        if test:
            session.capture = capture = RtspCapture(
                config.rtsp, config.width, once=True
            )
            capture.start()
            await session.status("connecting", "Attempting to decode an RTSP frame")
            disconnect = asyncio.create_task(socket.receive())
            try:
                await asyncio.wait(
                    (capture.task, disconnect), return_when=asyncio.FIRST_COMPLETED
                )
                if disconnect.done():
                    return
                frame = capture.latest.frame
                size = (
                    f" · {frame.image.shape[1]} × {frame.image.shape[0]}"
                    if frame
                    else ""
                )
                await session.status(
                    "tested" if frame else "disconnected", capture.detail + size
                )
            finally:
                disconnect.cancel()
                with suppress(asyncio.CancelledError):
                    await disconnect
        else:
            await session.run()
    except (WebSocketDisconnect, TimeoutError, OSError):
        pass
    except (ProtocolError, ValidationError, ModelError) as error:
        if isinstance(error, ValidationError):
            detail = "Invalid setting: " + ", ".join(
                ".".join(str(part) for part in item["loc"][:2]) or "session"
                for item in error.errors(
                    include_input=False, include_url=False, include_context=False
                )
                if item["type"] != "extra_forbidden"
            )
            if detail == "Invalid setting: ":
                detail = "Unexpected session settings"
        else:
            detail = str(error)
        if isinstance(error, ModelError) and config.backend != "auto":
            detail += " Select Automatic to try available backends."
        with suppress(WebSocketDisconnect, OSError):
            await socket.send_json(
                {
                    "type": "error",
                    "v": VERSION,
                    "session": session.id if session else None,
                    "code": "model" if isinstance(error, ModelError) else "validation",
                    "detail": detail,
                }
            )
    finally:
        try:
            if session:
                await session.close()
        finally:
            if owns_session:
                app.state.active = False
            with suppress(RuntimeError, WebSocketDisconnect, OSError):
                await socket.close()
