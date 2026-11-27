from collections import deque
from dataclasses import dataclass
from datetime import UTC, datetime


def reading(value=None, unit="", state="Normal", threshold=None, below=False):
    level = None
    if value is not None and threshold:
        level = (
            threshold / max(value, 1e-9) if below else abs(value) / threshold
        ) * 100
    return {
        "value": round(value, 4) if value is not None else None,
        "unit": unit,
        "status": state,
        "threshold": threshold,
        "level": round(min(999, level), 1) if level is not None else None,
        "below": below,
    }


@dataclass
class Run:
    duration: float = 0
    active: bool = False
    onset: float | None = None
    counted: bool = False

    def advance(self, flag, previous, dt, now):
        finished = None
        if flag is True:
            if previous is True and dt:
                self.duration += dt
            else:
                self.duration = 0
                self.onset = now - dt / 2 if previous is False and dt else None
                self.counted = False
            self.active = True
        else:
            if flag is False and previous is True and dt and self.onset is not None:
                finished = now - dt / 2 - self.onset
            self.duration = 0
            self.onset = None
            self.active = self.counted = False
        return finished


def rolling_observation(intervals, now, window):
    cutoff = now - window
    while intervals and intervals[0][1] <= cutoff:
        intervals.popleft()
    valid = closed = 0.0
    for start, end, fraction_closed in intervals:
        dt = end - max(start, cutoff)
        valid += dt
        closed += dt * fraction_closed
    return (closed / valid if valid else None), min(1.0, valid / window)


def angle_delta(value, neutral):
    return (value - neutral + 180) % 360 - 180


class Monitor:
    def __init__(self, config, capabilities):
        self.config = config
        self.capabilities = capabilities
        self.reset()

    def reset(self):
        self.previous_time = None
        self.previous = {}
        self.runs = {
            name: Run() for name in ("closed", "mouth", "away", "down", "lost")
        }
        self.eye_intervals = deque()
        self.blinks = deque()
        self.yawns = deque()
        self.last_alert = {}
        self.seen_face = False

    def observe(self, now, observation):
        settings = self.config.thresholds
        features = self.config.features
        values = observation.values
        previous_time = self.previous_time
        dt = now - previous_time if previous_time is not None else 0
        if dt <= 0 or dt > settings.max_gap + 1e-9:
            dt = 0
        prev = self.previous if dt else {}
        self.previous_time = now
        count = len(observation.boxes)
        present = count > 0
        self.seen_face |= present
        tracking = "Not visible" if not self.seen_face else "Tracking lost"
        if present:
            tracking = (
                "Detected"
                if count == 1 and (values or "landmarks" not in self.capabilities)
                else "Insufficient data"
            )
        lost = self.seen_face and tracking != "Detected"
        readings = {
            "face": reading(
                count, "faces", "Detected" if present else "Not visible", 1
            ),
            "tracking": reading(state=tracking),
        }
        eyes = features.eyes and "eyes" in self.capabilities
        mouth_enabled = features.mouth and "mouth" in self.capabilities
        pose = features.pose and "pose" in self.capabilities
        missing = tracking if tracking != "Detected" else "Insufficient data"
        event_types = []
        flags = {"lost": lost}
        closed = {}
        for name in ("left_eye", "right_eye"):
            ratio = values.get(name) if eyes else None
            limit = getattr(settings, name)
            closed[name] = ratio < limit if ratio is not None else None
            state = (
                ("Detected" if closed[name] else "Normal")
                if ratio is not None
                else missing
            )
            readings[name] = reading(
                ratio, "EAR", state if eyes else "Not available", limit, below=True
            )
        both_valid = all(flag is not None for flag in closed.values())
        flags["closed"] = all(closed.values()) if both_valid else None
        prev_closed = prev.get("closed")
        if dt and both_valid and prev_closed is not None:
            self.eye_intervals.append(
                (previous_time, now, (int(flags["closed"]) + int(prev_closed)) / 2)
            )
        perclos, coverage = rolling_observation(
            self.eye_intervals, now, settings.window
        )
        blink_duration = self.runs["closed"].advance(
            flags["closed"], prev_closed, dt, now
        )
        blink = (
            blink_duration is not None
            and settings.blink_min <= blink_duration <= settings.blink_max
        )
        if blink:
            self.blinks.append(now)
            event_types.append(("blink", blink_duration, "s"))
        while self.blinks and self.blinks[0] <= now - settings.window:
            self.blinks.popleft()
        covered = coverage >= settings.coverage
        perclos_valid = both_valid and covered and perclos is not None
        eye_state = "Not available" if not eyes else missing
        readings["eye_closure"] = reading(
            self.runs["closed"].duration if both_valid else None,
            "s",
            "Warning" if flags["closed"] else "Normal" if both_valid else eye_state,
            settings.eye_closure,
        )
        readings["blinks"] = reading(
            len(self.blinks) if both_valid else None,
            "events",
            "Detected" if blink else "Normal" if both_valid else eye_state,
        )
        readings["blink_rate"] = reading(
            len(self.blinks) * 60 / (coverage * settings.window)
            if perclos_valid
            else None,
            "/min",
            "Normal"
            if perclos_valid
            else "Insufficient data"
            if both_valid
            else eye_state,
        )
        readings["perclos"] = reading(
            100 * perclos if perclos_valid else None,
            "%",
            ("Warning" if perclos >= settings.perclos else "Normal")
            if perclos_valid
            else "Insufficient data"
            if both_valid
            else eye_state,
            100 * settings.perclos,
        )
        readings["coverage"] = reading(
            100 * coverage if eyes else None,
            "%",
            "Normal" if covered else "Insufficient data" if eyes else "Not available",
            100 * settings.coverage,
        )
        wink = both_valid and closed["left_eye"] != closed["right_eye"]
        if features.winks:
            readings["wink"] = reading(
                int(wink) if both_valid else None,
                "state",
                ("Detected" if wink else "Normal") if both_valid else eye_state,
                1,
            )

        ratio = values.get("mouth") if mouth_enabled else None
        flags["mouth"] = ratio >= settings.mouth if ratio is not None else None
        mouth_state = (
            ("Detected" if flags["mouth"] else "Normal")
            if ratio is not None
            else missing
            if mouth_enabled
            else "Not available"
        )
        readings["mouth"] = reading(ratio, "MAR", mouth_state, settings.mouth)
        run = self.runs["mouth"]
        run.advance(flags["mouth"], prev.get("mouth"), dt, now)
        if run.duration >= settings.yawn_duration and not run.counted:
            self.yawns.append(now)
            run.counted = True
            event_types.append(("yawn", run.duration, "s"))
        while self.yawns and self.yawns[0] <= now - settings.window:
            self.yawns.popleft()
        readings["mouth_duration"] = reading(
            run.duration if ratio is not None else None,
            "s",
            mouth_state,
            settings.yawn_duration,
        )
        readings["yawns"] = reading(
            len(self.yawns) if ratio is not None else None,
            "events",
            "Warning"
            if ratio is not None and len(self.yawns) >= settings.yawn_count
            else mouth_state,
            settings.yawn_count,
        )

        angles = {}
        for name in ("yaw", "pitch", "roll"):
            value = values.get(name) if pose else None
            limit = getattr(settings, name)
            adjusted = (
                angle_delta(value, getattr(settings, f"neutral_{name}"))
                if value is not None
                else None
            )
            angles[name] = adjusted
            state = (
                ("Detected" if abs(adjusted) >= limit else "Normal")
                if adjusted is not None
                else missing
                if pose
                else "Not available"
            )
            readings[name] = reading(adjusted, "°", state, limit)
        yaw, pitch = angles["yaw"], angles["pitch"]
        flags["away"] = abs(yaw) >= settings.yaw if yaw is not None else None
        flags["down"] = pitch >= settings.pitch if pitch is not None else None
        for flag, name, limit in (
            ("away", "head_away", settings.away_duration),
            ("down", "head_down", settings.down_duration),
            ("lost", "tracking_lost", settings.tracking_lost),
        ):
            run = self.runs[flag]
            run.advance(flags[flag], prev.get(flag), dt, now)
            state = (
                "Warning"
                if flags[flag]
                else "Normal"
                if flags[flag] is not None
                else missing
                if pose
                else "Not available"
            )
            value = run.duration if flags[flag] is not None else None
            if flag == "lost" and not self.seen_face:
                value, state = None, "Not visible"
            readings[name] = reading(value, "s", state, limit)
        self.previous = flags
        direction = None
        if yaw is not None and pitch is not None:
            direction = []
            if flags["away"]:
                direction.append("Image left" if yaw > 0 else "Image right")
            if flags["down"]:
                direction.append("Down")
            elif pitch <= -settings.pitch:
                direction.append("Up")
            direction = " / ".join(direction) or "Forward"

        alerts = []
        for name in self.config.alerts:
            signal = readings[name]
            # Downward pitch is signed, but alert decisions always use durations.
            value, threshold = signal["value"], signal["threshold"]
            if value is None or value < threshold or name in alerts:
                continue
            signal["status"] = "Alert"
            if (
                now - self.last_alert.get(name, float("-inf")) + 1e-9
                >= settings.cooldown
            ):
                self.last_alert[name] = now
                alerts.append(name)
                event_types.append((name, value, signal["unit"]))
        gesture_hits = []
        if features.gestures:
            if "present" in prev and present != prev["present"]:
                event_types.append(
                    ("face_entered" if present else "face_left", count, "faces")
                )
            if blink:
                gesture_hits.append("blink")
            if flags["away"]:
                gesture_hits.append("turn")
            if features.mouth and count == 1 and values.get("smile", 0) >= 0.5:
                gesture_hits.append("smile")
        self.previous["present"] = present
        events = (
            [
                {
                    "at": datetime.now(UTC).isoformat(),
                    "type": name,
                    "value": value,
                    "unit": unit,
                }
                for name, value, unit in event_types
            ]
            if self.config.logging
            else []
        )
        return {
            "readings": readings,
            "alerts": alerts,
            "events": events,
            "direction": direction,
            "monitored": 0 if count == 1 and tracking == "Detected" else None,
            "count_capped": observation.count_capped,
            "gestures": gesture_hits,
        }
