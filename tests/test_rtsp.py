import asyncio
import sys

import numpy as np

from driver_monitor import rtsp
from driver_monitor.config import RtspConfig


def test_latest_only_drops_old_frames_and_invalidates():
    latest = rtsp.Latest()
    image = np.zeros((2, 2, 3), np.uint8)
    first = latest.publish(100, image)
    latest.publish(100.1, image)
    last = latest.publish(100.2, image)
    assert latest.after(first.id) is last
    assert latest.after(last.id) is None
    assert latest.fps == 10
    assert rtsp.fresh(last, 100.5)
    assert not rtsp.fresh(last, 102)
    latest.invalidate()
    assert latest.frame is None and latest.fps is None
    next_frame = latest.publish(103, image)
    assert next_frame.id > last.id and next_frame.generation > last.generation


def test_capture_reconnects_serially_and_cleans_up(monkeypatch):
    monkeypatch.setattr(rtsp, "available", lambda: True)
    fixture = """
import struct, sys, time
sys.stdin.read()
sys.stdout.buffer.write(struct.pack('!dHH', time.monotonic(), 2, 2) + bytes(12))
sys.stdout.flush()
if sys.argv[1] == 'hold':
    time.sleep(30)
"""

    async def run():
        children = []

        async def spawn(*args, **kwargs):
            assert not children or children[-1].returncode is not None
            assert "private" not in " ".join(args)
            proc = await asyncio.create_subprocess_exec(
                sys.executable, "-c", fixture, "hold" if children else "exit", **kwargs
            )
            children.append(proc)
            return proc

        config = RtspConfig(url="rtsp://private@localhost/camera", retry_s=0.5)
        capture = rtsp.RtspCapture(config, 640, spawn=spawn)
        capture.start()
        first_task = capture.task
        capture.start()
        assert first_task is capture.task
        try:
            async with asyncio.timeout(4):
                while capture.state != "reconnecting":
                    await asyncio.sleep(0.01)
                assert capture.latest.frame is None
                while capture.state != "streaming":
                    await asyncio.sleep(0.01)
                assert capture.latest.frame.generation == 1
                assert capture.latest.frame.id == 2
        finally:
            await capture.close()
        assert capture.latest.frame is None
        assert len(children) == 2 and all(
            child.returncode is not None for child in children
        )

    asyncio.run(run())
