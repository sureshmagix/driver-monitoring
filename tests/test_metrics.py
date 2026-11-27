from collections import deque

import pytest

from driver_monitor.config import SessionConfig, Thresholds
from driver_monitor.metrics import Monitor, rolling_observation
from driver_monitor.models import CAPABILITIES, Observation


def monitor(*, logging=True, **settings):
    config = SessionConfig(
        type="start",
        v=1,
        source="file",
        thresholds=Thresholds(**settings),
        logging=logging,
    )
    return Monitor(config, CAPABILITIES["mediapipe"])


def observe(m, t, eye=0.3, mouth=0.15, yaw=0, pitch=0, faces=1):
    values = {
        "left_eye": eye,
        "right_eye": eye,
        "mouth": mouth,
        "yaw": yaw,
        "pitch": pitch,
        "roll": 0,
    }
    obs = Observation(boxes=[[0, 0, 1, 1]] * faces, values=values if faces == 1 else {})
    return m.observe(t, obs)


def test_single_sample_blink_and_long_closure():
    m = monitor(eye_closure=0.5)
    observe(m, 0)
    assert observe(m, 0.2, eye=0.1)["readings"]["eye_closure"]["value"] == 0
    result = observe(m, 0.4)
    assert result["readings"]["blinks"]["value"] == 1
    assert result["readings"]["blinks"]["status"] == "Detected"
    assert [(e["type"], e["value"], e["unit"]) for e in result["events"]] == [
        ("blink", pytest.approx(0.2), "s")
    ]
    observe(m, 0.6, eye=0.1)
    observe(m, 0.85, eye=0.1)
    result = observe(m, 1.15, eye=0.1)
    assert result["readings"]["eye_closure"]["value"] == 0.55
    assert result["alerts"] == ["eye_closure"]
    result = observe(m, 1.4)
    assert result["readings"]["blinks"]["value"] == 1
    assert result["events"] == []


def test_gap_and_missing_face_do_not_create_a_blink_or_closure():
    m = monitor()
    observe(m, 0)
    observe(m, 0.2, eye=0.1)
    observe(m, 0.3, faces=0)
    assert observe(m, 0.4)["readings"]["blinks"]["value"] == 0
    observe(m, 0.6, eye=0.1)
    assert observe(m, 2, eye=0.1)["readings"]["eye_closure"]["value"] == 0
    assert observe(m, 2.2)["readings"]["blinks"]["value"] == 0


def test_perclos_excludes_invalid_intervals_and_requires_current_visibility():
    m = monitor(window=5, coverage=0.28)
    for t in (0, 0.5, 1):
        observe(m, t, eye=0.1)
    observe(m, 1.5, faces=0)
    observe(m, 2)
    result = observe(m, 2.5)
    assert result["readings"]["coverage"]["value"] == 30
    assert result["readings"]["perclos"]["value"] == pytest.approx(66.6667)
    assert "perclos" in result["alerts"]
    missing = observe(m, 3, faces=0)
    assert missing["readings"]["perclos"]["value"] is None
    assert missing["readings"]["perclos"]["status"] == "Tracking lost"
    assert "perclos" not in missing["alerts"]
    result = observe(m, 8)
    assert result["readings"]["perclos"]["status"] == "Insufficient data"


def test_rolling_cutoff_clips_old_intervals():
    intervals = deque([(1, 2, 1), (2, 3, 0)])
    assert rolling_observation(intervals, 3, 1.5) == pytest.approx((1 / 3, 1))
    assert rolling_observation(intervals, 5, 1) == (None, 0)


def test_yawn_like_episode_counts_once_and_requires_continuity():
    m = monitor(yawn_duration=0.5, yawn_count=2)
    assert observe(m, 0, mouth=0.5)["events"] == []
    result = observe(m, 0.5, mouth=0.5)
    assert [(e["type"], e["value"], e["unit"]) for e in result["events"]] == [
        ("yawn", 0.5, "s")
    ]
    result = observe(m, 1, mouth=0.5)
    assert result["readings"]["yawns"]["value"] == 1
    assert result["events"] == []
    observe(m, 1.4, faces=0)
    assert observe(m, 1.8, mouth=0.5)["readings"]["yawns"]["value"] == 1
    result = observe(m, 2.4, mouth=0.5)
    assert result["readings"]["yawns"]["value"] == 2
    assert result["alerts"] == ["yawns"]
    assert [event["type"] for event in result["events"]] == ["yawn", "yawns"]


def test_detections_still_work_with_logging_disabled():
    m = monitor(logging=False, yawn_duration=0.2, yawn_count=1)
    observe(m, 0)
    observe(m, 0.2, eye=0.1, mouth=0.5)
    result = observe(m, 0.4, mouth=0.5)
    assert result["readings"]["blinks"]["value"] == 1
    assert result["readings"]["yawns"]["value"] == 1
    assert result["alerts"] == ["yawns"]
    assert result["events"] == []


def test_pose_alerts_use_signed_pitch_and_cooldown():
    m = monitor(away_duration=0.5, down_duration=0.5, cooldown=1)
    observe(m, 0, yaw=-35, pitch=-30)
    result = observe(m, 0.5, yaw=-35, pitch=-30)
    assert result["alerts"] == ["head_away"]
    result = observe(m, 1, yaw=-35, pitch=30)
    assert result["alerts"] == []
    assert result["readings"]["head_away"]["status"] == "Alert"
    result = observe(m, 1.5, yaw=-35, pitch=30)
    assert result["alerts"] == ["head_away", "head_down"]
    assert observe(m, 2, faces=2)["monitored"] is None


def test_tracking_status_and_limited_mode():
    m = Monitor(SessionConfig(type="start", v=1, source="webcam"), CAPABILITIES["haar"])
    assert observe(m, 0, faces=0)["readings"]["tracking"]["status"] == "Not visible"
    result = m.observe(0.2, Observation(boxes=[[0, 0, 1, 1]]))
    assert result["monitored"] == 0
    for key in ("left_eye", "mouth", "yaw", "perclos", "head_down"):
        assert result["readings"][key]["status"] == "Not available"
    assert observe(m, 0.4, faces=0)["readings"]["tracking"]["status"] == "Tracking lost"
    assert result["events"] == []
