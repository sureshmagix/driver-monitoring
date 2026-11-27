from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class Thresholds(Settings):
    left_eye: float = Field(0.22, ge=0.02, le=0.8)
    right_eye: float = Field(0.22, ge=0.02, le=0.8)
    blink_min: float = Field(0.08, ge=0.04, le=1)
    blink_max: float = Field(0.65, ge=0.1, le=2)
    eye_closure: float = Field(1.5, ge=0.2, le=10)
    perclos: float = Field(0.28, ge=0.01, le=1)
    window: float = Field(60, ge=5, le=300)
    coverage: float = Field(0.65, ge=0.1, le=1)
    max_gap: float = Field(0.75, ge=0.15, le=2)
    mouth: float = Field(0.3, ge=0.03, le=1)
    yawn_duration: float = Field(1.1, ge=0.2, le=10)
    yawn_count: int = Field(3, ge=1, le=20)
    yaw: float = Field(26, ge=3, le=85)
    pitch: float = Field(20, ge=3, le=85)
    roll: float = Field(25, ge=3, le=85)
    neutral_yaw: float = Field(0, ge=-60, le=60)
    neutral_pitch: float = Field(0, ge=-60, le=60)
    neutral_roll: float = Field(0, ge=-60, le=60)
    away_duration: float = Field(2, ge=0.2, le=20)
    down_duration: float = Field(2, ge=0.2, le=20)
    tracking_lost: float = Field(2.5, ge=0.2, le=20)
    cooldown: float = Field(10, ge=0, le=120)

    @model_validator(mode="after")
    def blink_range(self):
        if self.blink_max <= self.blink_min:
            raise ValueError("Maximum blink time must exceed minimum blink time")
        return self


class Features(Settings):
    eyes: bool = True
    mouth: bool = True
    pose: bool = True
    winks: bool = False
    gestures: bool = False


AlertName = Literal[
    "eye_closure", "perclos", "yawns", "head_away", "head_down", "tracking_lost"
]


def parsed_rtsp(url: str):
    try:
        parts = urlsplit(url)
        if (
            parts.scheme in ("rtsp", "rtsps")
            and parts.hostname
            and (parts.port is None or 1 <= parts.port <= 65535)
            and not parts.fragment
            and not any(c.isspace() or ord(c) < 32 or c == "\\" for c in url)
        ):
            return parts
    except ValueError:
        pass
    raise ValueError("Enter a valid rtsp:// or rtsps:// camera URL")


def redact_url(url: str) -> str:
    try:
        parts = parsed_rtsp(url)
    except ValueError:
        return "Invalid RTSP URL"
    host = parts.netloc.rsplit("@", 1)[-1]
    # Stream paths and queries can also contain authentication tokens.
    return f"{parts.scheme}://{host}/…"


class RtspConfig(Settings):
    url: str = Field(min_length=1, max_length=2048, repr=False)
    name: str = Field(default="IP camera", min_length=1, max_length=64)
    reconnect: bool = True
    retry_s: float = Field(2, ge=0.5, le=30)
    open_timeout_ms: int = Field(4500, ge=500, le=15000)
    read_timeout_ms: int = Field(3000, ge=500, le=10000)
    transport: Literal["tcp", "udp"] = "tcp"
    preview_fps: int = Field(10, ge=1, le=20)

    @field_validator("url")
    @classmethod
    def validate_url(cls, value):
        parsed_rtsp(value)
        return value


class Calibration(Settings):
    backend: Literal["mediapipe", "lbf"]
    threshold: dict[str, float] = Field(max_length=8)

    @field_validator("threshold")
    @classmethod
    def validate_thresholds(cls, value):
        allowed = {
            "left_eye",
            "right_eye",
            "mouth",
            "neutral_yaw",
            "neutral_pitch",
            "neutral_roll",
            "yaw",
            "pitch",
        }
        if not value.keys() <= allowed:
            raise ValueError("Unsupported calibration measurement")
        Thresholds.model_validate(value)
        return value


class SessionConfig(Settings):
    type: Literal["start"]
    v: Literal[1]
    source: Literal["webcam", "file", "rtsp"]
    backend: Literal["auto", "mediapipe", "lbf", "haar"] = "auto"
    fps: int = Field(5, ge=1, le=15)
    width: int = Field(640, ge=160, le=1280)
    quality: int = Field(78, ge=30, le=95)
    thresholds: Thresholds = Field(default_factory=Thresholds)
    calibration: Calibration | None = None
    features: Features = Field(default_factory=Features)
    alerts: list[AlertName] = Field(
        default_factory=lambda: [
            "eye_closure",
            "perclos",
            "yawns",
            "head_away",
            "head_down",
            "tracking_lost",
        ],
        max_length=6,
    )
    logging: bool = False
    rtsp: RtspConfig | None = None

    @model_validator(mode="after")
    def source_config(self):
        if (self.source == "rtsp") != (self.rtsp is not None):
            raise ValueError("RTSP settings are required only for RTSP sessions")
        return self
