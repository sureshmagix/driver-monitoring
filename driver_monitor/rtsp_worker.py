"""Private child process for OpenCV FFmpeg capture. The URL arrives on stdin."""

import json
import os
import struct
import sys
import time

import cv2

RECORD = struct.Struct("!dHH")
MAX_SIDE = 1280


def main():
    config = json.load(sys.stdin)
    os.environ["OPENCV_FFMPEG_CAPTURE_OPTIONS"] = (
        f"rtsp_transport;{config['transport']}"
    )
    capture = cv2.VideoCapture()
    try:
        parameters = [
            cv2.CAP_PROP_OPEN_TIMEOUT_MSEC,
            config["open_timeout_ms"],
            cv2.CAP_PROP_READ_TIMEOUT_MSEC,
            config["read_timeout_ms"],
        ]
        if hasattr(cv2, "CAP_PROP_N_THREADS"):
            parameters.extend([cv2.CAP_PROP_N_THREADS, 2])
        opened = capture.open(config["url"], cv2.CAP_FFMPEG, parameters)
        if not opened:
            return 2
        output = sys.stdout.buffer
        while True:
            valid, frame = capture.read()
            stamp = time.monotonic()
            if not valid or frame is None:
                return 3
            height, width = frame.shape[:2]
            scale = min(1, config["width"] / width, MAX_SIDE / height)
            if scale < 1:
                frame = cv2.resize(
                    frame,
                    (max(1, round(width * scale)), max(1, round(height * scale))),
                    interpolation=cv2.INTER_AREA,
                )
            height, width = frame.shape[:2]
            output.write(RECORD.pack(stamp, width, height))
            output.write(frame.tobytes())
            output.flush()
            if config["once"]:
                return 0
    finally:
        capture.release()


if __name__ == "__main__":
    sys.exit(main())
