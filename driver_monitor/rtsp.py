import asyncio
import json
import sys
import time
from collections import deque
from contextlib import suppress
from dataclasses import dataclass

import cv2
import numpy as np

from .rtsp_worker import MAX_SIDE, RECORD


def available():
    required = ("CAP_PROP_OPEN_TIMEOUT_MSEC", "CAP_PROP_READ_TIMEOUT_MSEC")
    return cv2.videoio_registry.hasBackend(cv2.CAP_FFMPEG) and all(
        hasattr(cv2, name) for name in required
    )


@dataclass
class Frame:
    id: int
    stamp: float
    image: np.ndarray
    generation: int


class Latest:
    def __init__(self):
        self.frame = None
        self.generation = 0
        self.sequence = 0
        self.times = deque(maxlen=241)

    def publish(self, stamp, image):
        self.sequence += 1
        self.frame = Frame(self.sequence, stamp, image, self.generation)
        self.times.append(stamp)
        return self.frame

    def invalidate(self):
        self.generation += 1
        self.frame = None
        self.times.clear()

    def after(self, frame_id):
        return self.frame if self.frame and self.frame.id > frame_id else None

    @property
    def fps(self):
        times = self.times
        span = times[-1] - times[0] if len(times) > 1 else 0
        return round((len(times) - 1) / span, 1) if span > 0 else None


class RtspCapture:
    def __init__(self, config, width, *, once=False, spawn=None):
        self.config = config
        self.width = width
        self.once = once
        self.spawn = spawn or asyncio.create_subprocess_exec
        self.latest = Latest()
        self.state = "connecting"
        self.detail = "Opening RTSP stream"
        self.task = None

    def start(self):
        if self.task is None:
            self.task = asyncio.create_task(self._run())

    async def close(self):
        if self.task is not None:
            self.task.cancel()
            with suppress(asyncio.CancelledError):
                await self.task
            self.task = None
        self.latest.invalidate()
        self.state = "disconnected"

    async def _run(self):
        if not available():
            self.state, self.detail = (
                "disconnected",
                "This OpenCV build lacks FFmpeg capture with timeout settings",
            )
            return
        while True:
            try:
                await self._attempt()
                return  # Test Connection decoded a frame.
            except (TimeoutError, OSError, ValueError, EOFError):
                had_frames = self.latest.frame is not None
                self.latest.invalidate()
                self.detail = (
                    "Stream stopped delivering decodable frames"
                    if had_frames
                    else "No frame decoded. Check the URL, credentials, codec, transport and camera availability."
                )
                if self.once or not self.config.reconnect:
                    self.state = "disconnected"
                    return
                self.state = "reconnecting"
                await asyncio.sleep(self.config.retry_s)

    async def _attempt(self):
        proc = await self.spawn(
            sys.executable,
            "-m",
            "driver_monitor.rtsp_worker",
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
        try:
            settings = self.config.model_dump() | {
                "width": self.width,
                "once": self.once,
            }
            proc.stdin.write(json.dumps(settings).encode())
            await proc.stdin.drain()
            proc.stdin.close()
            timeout = (
                self.config.open_timeout_ms + self.config.read_timeout_ms
            ) / 1000 + 1
            while True:
                async with asyncio.timeout(timeout):
                    stamp, width, height = RECORD.unpack(
                        await proc.stdout.readexactly(RECORD.size)
                    )
                    if not 1 <= width <= MAX_SIDE or not 1 <= height <= MAX_SIDE:
                        raise ValueError("Bad capture dimensions")
                    pixels = await proc.stdout.readexactly(width * height * 3)
                image = np.frombuffer(pixels, np.uint8).reshape((height, width, 3))
                self.latest.publish(stamp, image)
                self.state, self.detail = "streaming", "RTSP frames decoded"
                if self.once:
                    return
                timeout = self.config.read_timeout_ms / 1000 + 0.25
                await asyncio.sleep(0)
        finally:
            proc.stdin.close()
            if proc.returncode is None:
                with suppress(ProcessLookupError):
                    proc.kill()
            # Drain any pending stdout before wait to let asyncio close the pipe transport.
            await proc.communicate()


def fresh(frame, now=None, max_age=1.0):
    return (
        frame is not None
        and (time.monotonic() if now is None else now) - frame.stamp <= max_age
    )
