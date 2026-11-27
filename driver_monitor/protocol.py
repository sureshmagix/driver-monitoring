import io
import json
import math
import struct

import cv2
import numpy as np
from PIL import Image

VERSION = 1
MAX_JPEG = 1_500_000
MAX_JSON = 8192
MAX_SIDE = 1280
HEADER = struct.Struct("!4sId")
FRAME = b"DMI1"
PREVIEW = b"DMP1"


class ProtocolError(ValueError):
    pass


def parse_json(data):
    if not isinstance(data, str) or len(data.encode()) > MAX_JSON:
        raise ProtocolError("Expected a small JSON message")

    def unique(pairs):
        obj = dict(pairs)
        if len(obj) != len(pairs):
            raise ProtocolError("Duplicate JSON keys")
        return obj

    try:
        return json.loads(data, object_pairs_hook=unique)
    except (ValueError, RecursionError):
        raise ProtocolError("Invalid JSON") from None


def parse_control(data, *allowed):
    value = parse_json(data)
    if (
        not isinstance(value, dict)
        or set(value) != {"type", "v"}
        or type(value["v"]) is not int
        or value["v"] != VERSION
        or value["type"] not in allowed
    ):
        raise ProtocolError("Invalid session control message")
    return value["type"]


def unpack_frame(data: bytes, previous_id: int):
    if not HEADER.size < len(data) <= HEADER.size + MAX_JPEG:
        raise ProtocolError("Invalid frame length")
    magic, frame_id, stamp = HEADER.unpack_from(data)
    if (
        magic != FRAME
        or frame_id <= previous_id
        or not math.isfinite(stamp)
        or not 0 <= stamp <= 1e9
    ):
        raise ProtocolError("Invalid frame header or sequence")
    return frame_id, stamp, data[HEADER.size :]


def decode_jpeg(data):
    try:
        with Image.open(io.BytesIO(data), formats=["JPEG"]) as header:
            width, height = header.size
        if not 1 <= width <= MAX_SIDE or not 1 <= height <= MAX_SIDE:
            raise ProtocolError("JPEG dimensions exceed the frame limit")
        if not data.endswith(b"\xff\xd9"):
            raise ProtocolError("Truncated JPEG")
        image = cv2.imdecode(
            np.frombuffer(data, np.uint8),
            cv2.IMREAD_COLOR | cv2.IMREAD_IGNORE_ORIENTATION,
        )
        if image is None or image.shape[:2] != (height, width):
            raise ProtocolError("JPEG could not be decoded")
        return image
    except (OSError, Image.DecompressionBombError, cv2.error):
        raise ProtocolError("JPEG could not be decoded") from None


def pack_preview(frame_id, stamp, data):
    return HEADER.pack(PREVIEW, frame_id, stamp) + data


class RateLimit:
    """Small burst allowance for browser scheduling jitter."""

    def __init__(self, fps):
        self.fps = fps
        self.tokens = 2.0
        self.last = None

    def accept(self, now):
        if self.last is not None:
            self.tokens = min(2.0, self.tokens + (now - self.last) * self.fps * 1.1)
        self.last = now
        if self.tokens < 1:
            return False
        self.tokens -= 1
        return True
