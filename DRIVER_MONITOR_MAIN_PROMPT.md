# Main Codex prompt: Browser-based driver monitoring with RTSP

Build a complete, runnable, local browser-based driver-monitoring research prototype. Work autonomously: inspect the workspace, preserve existing work, implement, test, document, and fix issues. Use Python, FastAPI, OpenCV, WebSockets, and a plain HTML/CSS/JavaScript frontend. Do not build Electron now; keep the architecture suitable for packaging with Electron later.

## Project memory and continuity — mandatory

Use `PROJECT_STATUS.md` in the project root as the single source of truth for development status. At the beginning of every session, read it if present, inspect the current code and tests, and reconcile any differences with evidence. If missing, create it; never overwrite useful existing history. After each meaningful milestone, test run, change of plan, or blocker, update it, and update it again before ending a session. Record: date/time and timezone; current state and active branch/commit if applicable; completed and remaining work; implemented/partial/unavailable features; active and fallback model capabilities; actual commands and test results; platforms, cameras and streams actually tested; failures, assumptions and limitations; relevant file paths; and a concrete next step. Never claim success without evidence or store credentials or personal data. Keep a concise current snapshot plus a dated change log. If interrupted, save what was completed, what is unverified, and exact next steps. Status updates apply to the project copy of the file, not automatically to any separate downloaded copy.

## Goals and platform

The main screen shows the live stream on the left and detected facial features with values and detection levels on the right. The primary system is macOS 13 Ventura, Intel MacBook Pro, Chrome, and either webcam or RTSP IP camera. Aim for Windows 11, Ubuntu 24.04, Raspberry Pi 4 and Jetson where dependencies allow; report tested and untested platforms separately. CPU-first; no API keys or cloud services. Initial dependency installation and explicit model downloads may use the internet. Bind the server to 127.0.0.1 by default; never expose it to the LAN without explicit configuration.

## Sources and transport

Provide a selector for browser webcam, RTSP camera, and browser-selected local video file. Support one source per monitoring session while keeping the architecture extensible.

**Browser webcam and file:** use getUserMedia for webcam and a browser video element for preview. Allow camera selection, start/stop, resolution, processing FPS, mirroring, and local video selection. Sample frames through an off-screen canvas, resize and JPEG-encode them, then send binary frames over a WebSocket. Default to approximately 5 processing FPS, configurable. Allow only one frame in flight; skip capture opportunities while busy and submit the newest frame next. Include timeout, connection recovery, permission and unsupported-browser messages, and cleanup. Document that camera access requires a secure context, with localhost supported in suitable browsers.

**RTSP:** Python connects to the IP camera and decodes frames using a suitable OpenCV capture backend, such as FFmpeg when available. Show camera name, RTSP URL, test connection, connect/disconnect, status, reconnect settings, resolution, analysis/preview rates and JPEG quality; offer timeouts and TCP/UDP selection only when actually supported. Explain that stream paths vary by camera, with the example `rtsp://CAMERA_IP:554/STREAM_PATH`. Test Connection must attempt to decode a frame and honestly report errors. Put capture in a worker and retain only the newest frame instead of growing a queue. Retry safely without duplicate workers; release all resources on stop. When the stream fails, clear stale output, display disconnected/reconnecting, mark detections unavailable, and resume only after valid input returns.

Browsers do not generally play RTSP directly: send browser-compatible JPEG preview frames from the backend and JSON detections over the WebSocket. Assign frame IDs and display an overlay only for its matching preview frame. Display unmatched previews without stale overlays. Show connection state, capture/analysis FPS and latency where measurable.

**Protocol:** implement a documented versioned WebSocket protocol: JSON session-start and status/error/result messages; binary JPEG frames from browser for browser sources; identified binary JPEG preview frames from backend for RTSP. Document the binary header/format, JSON schema, session/frame IDs, and association. Use relative ws/wss URLs based on page origin, validate message type, image size and frame rate, and enforce reasonable limits. For the browser preview, render results on an overlay canvas, with correct scaling, cropping/letterboxing and mirroring; report latency and clear stale overlays. Track session cleanup and handle disconnects.

## Model selection and fallback

Prefer MediaPipe Face Landmarker if its package, model and runtime work on the actual OS, architecture and Python. Check real model capabilities and licences. If unavailable, try a compatible pretrained OpenCV facial-landmark solution, then another suitable lightweight local landmark model if feasible, and finally basic OpenCV face detection in limited mode. OpenFace is optional, not required. Do not assume OpenCV ships landmark model files. Isolate each backend behind an interface with explicit capabilities.

Offer Automatic and explicitly selectable installed backends. In Automatic mode try the preferred backend followed by fallbacks, show the active backend and reason for fallback. If an explicitly selected backend fails, show the error and offer Automatic; do not silently switch. On runtime failure mark results unavailable and stop alerts based on invalid data. If only face detection works, show it as limited mode and clearly mark eye/mouth/head features unavailable. Never fake data. Validate model files, document source/version/licence and explicit download steps, and do not silently download during normal use.

## Dashboard and measurements

Use a resizable interface: video left; scrollable grouped detection panel right; controls for input, model, calibration, settings, feature toggles, alerts and event log. Draw optional face box, landmarks, eye/mouth outlines and head pose. Show face/tracking and source status, active backend and FPS.

For every feature show name, status, measurement and units, plus a clearly labelled visual level relative to a configurable threshold. Show model confidence only if it is actually provided and meaningful; never label a threshold percentage as confidence or probability. Use Normal, Detected, Warning, Alert, Not visible, Tracking lost, Not available and Insufficient data appropriately. Invalid tracking is not normal.

Implement when the active backend truly supports them:
- Face presence, count, monitored face, tracking lost and insufficient visibility; document face-selection rule and do not presume the largest face is the driver.
- Left/right eye open/closed, blinks and rolling blink rate, continuous eye closure, prolonged closure alerts, PERCLOS over a configurable rolling window and optional winks. PERCLOS uses only valid observed time, requires sufficient coverage and excludes missing tracking; document the exact formula.
- Mouth opening, duration and yawn-like event count; label as yawn-like, not a confirmed yawn.
- Approximate head direction, estimated yaw/pitch/roll if supported, head-away/head-down durations and possible distraction alerts. Do not describe head pose as exact gaze.
- Separate configurable visual and optional audible alerts for eye closure, elevated PERCLOS, repeated yawn-like events, head away/down and tracking lost. Include cooldown, mute and timestamped logging only if enabled. Any combined score must be described as a prototype heuristic with its formula and underlying signals shown.
- Optional security demonstration: face present/absent, face entering/leaving, multiple faces where supported, and prompted blink/head turn/smile. These are gesture demonstrations, not liveness or identity verification; do not unlock devices or claim access is secure.

Do not infer or diagnose fatigue, intoxication, emotion, illness or other mental/medical states. This is not a safety system, medical device or secure access-control product.

## Calibration, timing, privacy

Offer guided neutral face, eyes open/closed, mouth open and forward/turned head calibration when supported. Save only if the user chooses; request recalibration when backend changes invalidate it. Allow configuration of thresholds, observation intervals, sound/cooldowns, cameras, preview, backend, logging and feature toggles. Mark defaults experimental.

Use a monotonic clock for live durations. Define how valid observation intervals and gaps affect every duration and PERCLOS. For local files use source video timestamps when they can be reliably associated with frames; otherwise document wall-clock/processing timing limitations and playback effects. Do not infer state for unobserved time.

Do not save video, face images, biometric templates or RTSP credentials by default. Mask credentials in the UI and redact them from URLs in logs, errors and events. Note ordinary RTSP may transmit video or credentials without encryption; recommend a trusted network and encrypted camera transport if available. Event logging is opt-in, visible, limited by default to timestamps, event types and relevant numeric measurements, with a clear-log control. No third-party transmission.

## Delivery and verification

Include complete source, frontend, configuration, requirements, model setup, tests and a README. Document setup on macOS 13 Intel, commands to run and open the dashboard, camera permission troubleshooting, RTSP paths/codecs, protocol, model and dependency licences, capabilities by backend, calibration, thresholds, privacy, known limitations, tested hardware/platforms, and future Electron packaging. Verify dependency compatibility before pinning.

Write focused tests for blink and eye-closure timing; PERCLOS with invalid or missing observations; yawn-like counting; pose alerts and cooldown; config validation; backend fallback and capability states; model-file validation; WebSocket validation/disconnect; RTSP URL redaction, capture lifecycle/reconnect, old-frame dropping, frame-ID matching and stale results. Test actual browser/camera/RTSP only when available; report precisely what was not tested. Run appropriate checks and fix failures.

Keep `PROJECT_STATUS.md` current throughout. Finish with concise install/run commands, implemented versus unavailable features, actual test results, tested platforms and concrete next steps.
