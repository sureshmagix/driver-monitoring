# Project status — Driver monitoring web application

## Current snapshot

- **Last updated** 2026-11-27 17:10 IST (Asia/Kolkata, UTC+05:30).
- **Status** Runnable local prototype. Implementation and automated checks complete. Physical devices and secondary platforms await validation.
- **Workspace** `/Users/admin/VSCODE/WII/driver-monitoring`, branch `main`, no commits.
- **Entry point** `python -m driver_monitor` → `http://127.0.0.1:8765/`. Installation, troubleshooting, model terms and protocol are in `README.md`.

| Area | Current state |
|---|---|
| Server and dashboard | FastAPI and plain HTML/CSS/JS, loopback default, same-origin versioned WebSocket, one source per session |
| Browser inputs | Webcam selection and browser file preview, one frame in flight, configurable sampling, mirror and matching geometry, timeout and socket recovery |
| RTSP | Isolated FFmpeg/OpenCV capture, TCP/UDP options, decode-based test, separate preview and analysis rates, frame matching and reconnect |
| Models | Automatic or explicit MediaPipe, OpenCV LBF and Haar. Missing or failed model states are surfaced. Runtime model failure closes the session |
| Research measurements | Face presence/count, eye closure and blinks, PERCLOS/coverage, optional winks, mouth opening/yawn-like events, approximate head pose and tracking loss |
| Controls | Guided calibration, optional calibration persistence, configurable feature and alert thresholds, mute and opt-in timestamped event log, optional prompted gesture demo |
| Privacy | No frame storage, masked input URL, endpoint redaction, isolated capture stderr, ephemeral log, explicit model downloads |

## Verification

- **Tested platform** Intel macOS 13.0 Ventura, CPython 3.11.5, Chrome 158.0.8127.37 in headless browser mode. Application Python/OpenCV ran on the same host. Windows 11, Ubuntu 24.04, Raspberry Pi 4, Jetson and other browsers are untested.
- **Sources tested** Chrome simulated webcam and local H.264 file using a public sample image, with face detection and file seek/pause checks. Generated loopback H.264 stream from FFmpeg through MediaMTX 1.12.3, with TCP and UDP connection tests and continuous TCP preview, matched overlay, feed removal and recovery. No physical webcam was reported by macOS System Information. No physical USB or IP camera and no external RTSP or RTSPS stream was tested.
- **Models tested** MediaPipe 0.10.21 actively detected a face with eye, mouth and pose fields in Chrome smoke sessions. Its CPU delegate initializes with OpenGL context access. Under the restricted macOS sandbox it could not create that context, and Automatic selected OpenCV 4.11.0 LBF. LBF returned 68 points plus eye, mouth and pose fields. Haar returned a face box without landmark fields.
- **Checks** `.venv/bin/python -m pytest -q` passed 17 tests, with a transitive Starlette/AnyIO deprecation warning. `node --test tests/frontend.test.mjs` passed 2 tests. Ruff, Python compilation, JavaScript syntax, dependency resolution, pip check and both model SHA-256 checks passed.
- **Experimental or unverified** Subject calibration, audible alerts and gesture prompts are implemented. Long sessions, behavior across faces or lighting conditions, live gesture sensitivity, real camera codecs/authentication and transport differences still need hardware testing. The app gives research readings only. The optional LBF asset stays outside the repo because a separate weight license grant was not confirmed.

## Next step

On the target Mac, start the dashboard, connect a physical webcam, and run the guided calibration while stationary. Then test the intended IP camera using its documented H.264 RTSP substream and record codec, transport, reconnect timing and measured FPS here without a private URL.

## Change log

- **2026-11-27:** Created planning template and consolidated development prompt. No application has been implemented or tested.

- **2026-11-27 16:46 IST (+05:30):** Inspected the two-file workspace, unborn `main`, and found no applicable AGENTS.md. Host is Intel macOS 13.0 with Python 3.11.5, Chrome, FFmpeg, and system OpenCV 4.10.0 with contrib and FFmpeg enabled. Confirmed PyPI wheel tags for MediaPipe 0.10.21 and OpenCV 4.11.0.86. Initial sandboxed pip and curl commands failed on network access, then explicitly fetched Google's model and checked its SHA-256. Clean virtual environment package installation and LBF evaluation are in progress. Next implement session protocol, capture workers, backend adapters, and timing.
- **2026-11-27, implementation milestone (IST):** Added strict session configuration and JPEG protocol validation in `driver_monitor/config.py` and `protocol.py`, three inference adapters in `models.py`, and interval-based measurements in `metrics.py`. Downloaded the OpenCV tutorial LBF weights and recorded the digest. Current model files are local and ignored by Git. Automatic initialization and real face inference are still unverified. Next wire capture and WebSockets to the dashboard.
- **2026-11-27 16:57 IST (+05:30):** Connected FastAPI session handling, OpenCV FFmpeg worker and latest-frame slot, browser/RTSP preview, feature settings, alerts, and calibration. `python3 -m compileall -q driver_monitor` and `node --check driver_monitor/static/app.js` passed. Clean installation initially failed because the MediaPipe dependency resolver chose a SentencePiece source release that failed to compile on this SDK. Retrying with an Intel wheel constraint. macOS System Information did not report a camera. Next add focused tests and verify Chrome and a generated loopback RTSP feed.
- **2026-11-27 17:05 IST (+05:30):** Clean install passed after constraining SentencePiece to 0.2.1, and pip check passed. Python tests passed 16/16 and Node tests 2/2. Chrome 158 headless verified MediaPipe CPU inference with simulated webcam and H.264 local-file seek/pause. OpenCV LBF detected one face with 68 landmarks and eye/mouth/pose readings on the public sample, and Haar detected one face. The sandboxed macOS session cannot create the OpenGL context required by the MediaPipe wheel even with the CPU delegate, so Automatic fell back to LBF. The application passed TCP Test Connection with generated loopback RTSP. UDP and continuous browser preview are under diagnosis. Documentation and model integrity scripts are in place.

- **2026-11-27 17:09 IST (+05:30):** Diagnosed the generated RTSP fixture's initial failures as a long H.264 keyframe interval relative to the read timeout. Regenerated the feed with one-second keyframes and disabled B-frames, bounded OpenCV decoder threads, and verified TCP/UDP decode plus continuous TCP browser preview, matching overlay and loss recovery. Fixed the tightened Host validation test URLs, verified inference-error cleanup, and reran the final focused suite (17 Python and 2 JavaScript tests).

- **2026-11-27 17:10 IST (+05:30):** Repeated the Chrome smoke test against the final protocol and dashboard changes. Simulated webcam, file seek/pause, TCP and UDP Test Connection, matched TCP overlay and loss/recovery passed. Test processes were shut down. Rechecked both model hashes, the installed dependency set, Python and JavaScript syntax, Ruff and whitespace. Workspace is ready for physical-camera validation.
