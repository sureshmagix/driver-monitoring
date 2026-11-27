"""CPU inference adapters. A single visible face is required for measurements."""

from dataclasses import dataclass, field
from hashlib import file_digest
from importlib.util import find_spec
from pathlib import Path
from typing import Protocol

import cv2
import numpy as np

MODEL_DIR = Path(__file__).resolve().parents[1] / "models"
ASSETS = {
    "mediapipe": (
        "face_landmarker.task",
        "64184e229b263107bc2b804c6625db1341ff2bb731874b0bcc2fe6544e0bc9ff",
    ),
    "lbf": (
        "lbfmodel.yaml",
        "70dd8b1657c42d1595d6bd13d97d932877b3bed54a95d3c4733a0f740d1fd66b",
    ),
}

FACE = ("face",)
LANDMARKS = (*FACE, "landmarks", "eyes", "mouth", "pose")
CAPABILITIES = {"mediapipe": (*LANDMARKS, "smile"), "lbf": LANDMARKS, "haar": FACE}
NAMES = {
    "mediapipe": "MediaPipe Face Landmarker",
    "lbf": "OpenCV Facemark LBF",
    "haar": "OpenCV Haar · limited",
}


class ModelError(RuntimeError):
    pass


@dataclass
class Observation:
    boxes: list = field(default_factory=list)
    points: list = field(default_factory=list)
    outlines: dict = field(default_factory=dict)
    values: dict = field(default_factory=dict)
    count_capped: bool = False


class Backend(Protocol):
    def detect(self, image: np.ndarray) -> Observation: ...
    def close(self) -> None: ...


def verify_model(path: Path, digest: str):
    try:
        with path.open("rb") as file:
            if (
                path.stat().st_size > 64_000_000
                or file_digest(file, "sha256").hexdigest() != digest
            ):
                raise ModelError(f"{path.name} failed integrity verification")
    except OSError:
        raise ModelError(f"{path.name} is missing or unreadable") from None
    return path


def model_path(key):
    filename, digest = ASSETS[key]
    return verify_model(MODEL_DIR / filename, digest)


def availability(key):
    if key == "mediapipe" and find_spec("mediapipe") is None:
        return "MediaPipe package is missing"
    if key == "lbf" and not hasattr(getattr(cv2, "face", None), "createFacemarkLBF"):
        return "OpenCV contrib Facemark is missing"
    if key in ASSETS and not (MODEL_DIR / ASSETS[key][0]).is_file():
        return f"{ASSETS[key][0]} is missing"
    return None


def select_backend(requested, factory=None):
    factory = factory or FACTORIES
    reasons = []
    for key in tuple(factory) if requested == "auto" else (requested,):
        try:
            return key, factory[key](), reasons
        except ModelError as error:
            reasons.append(f"{NAMES[key]}: {error}")
        except Exception as error:  # noqa: BLE001 - a backend may fail while loading native code.
            reason = "initialization or inference self-check failed"
            if key == "mediapipe" and "NSOpenGLPixelFormat" in str(error):
                reason = "the MediaPipe runtime could not initialize an OpenGL context in this macOS session"
            reasons.append(f"{NAMES[key]}: {reason}")
    raise ModelError(" / ".join(reasons))


def _ratio(points, corners, gaps):
    width = np.linalg.norm(points[corners[0]] - points[corners[1]])
    if width < 5:
        return None
    return float(
        np.mean([np.linalg.norm(points[a] - points[b]) for a, b in gaps]) / width
    )


def _pose(rotation):
    if rotation.shape != (3, 3) or not np.isfinite(rotation).all():
        return {}
    pitch, yaw, roll = cv2.RQDecomp3x3(rotation)[0]
    if all(np.isfinite((pitch, yaw, roll))):
        return {"pitch": float(pitch), "yaw": float(yaw), "roll": float(roll)}
    return {}


def _landmarks(result, normalized, width, height, eyes, mouth):
    if not np.isfinite(normalized).all():
        return False
    points = normalized * (width, height)
    if np.ptp(points[:, 0]) < 35 or np.ptp(points[:, 1]) < 35:
        return False
    for name, (corners, gaps, outline) in {**eyes, "mouth": mouth}.items():
        subset = normalized[list(outline)]
        result.outlines[name] = subset.tolist()
        if np.all((subset >= 0) & (subset <= 1)):
            value = _ratio(points, corners, gaps)
            if value is not None:
                result.values[name] = value
    result.points = normalized.tolist()
    return True


MP_EYES = {
    "left_eye": ((362, 263), ((385, 380), (387, 373)), (362, 385, 387, 263, 373, 380)),
    "right_eye": ((33, 133), ((160, 144), (158, 153)), (33, 160, 158, 133, 153, 144)),
}
MP_MOUTH = (
    (78, 308),
    ((13, 14),),
    (
        78,
        191,
        80,
        81,
        82,
        13,
        312,
        311,
        310,
        415,
        308,
        324,
        318,
        402,
        317,
        14,
        87,
        178,
        88,
        95,
    ),
)
LBF_EYES = {
    "left_eye": ((42, 45), ((43, 47), (44, 46)), tuple(range(42, 48))),
    "right_eye": ((36, 39), ((37, 41), (38, 40)), tuple(range(36, 42))),
}
LBF_MOUTH = ((60, 64), ((61, 67), (62, 66), (63, 65)), tuple(range(60, 68)))


class MediaPipe:
    def __init__(self):
        missing = availability("mediapipe")
        if missing:
            raise ModelError(missing)
        path = model_path("mediapipe")
        import mediapipe as mp

        self.mp = mp
        self.detector = mp.tasks.vision.FaceLandmarker.create_from_options(
            mp.tasks.vision.FaceLandmarkerOptions(
                base_options=mp.tasks.BaseOptions(
                    model_asset_path=str(path),
                    delegate=mp.tasks.BaseOptions.Delegate.CPU,
                ),
                num_faces=4,
                output_face_blendshapes=True,
                output_facial_transformation_matrixes=True,
            )
        )
        try:
            self.detect(np.zeros((96, 96, 3), np.uint8))
        except Exception:
            self.close()
            raise

    def detect(self, image):
        height, width = image.shape[:2]
        rgb = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
        raw = self.detector.detect(
            self.mp.Image(image_format=self.mp.ImageFormat.SRGB, data=rgb)
        )
        result = Observation(count_capped=len(raw.face_landmarks) == 4)
        arrays = [np.array([(p.x, p.y) for p in face]) for face in raw.face_landmarks]
        for points in arrays:
            if not np.isfinite(points).all():
                raise ModelError("Invalid Face Landmarker output")
            lo, hi = np.clip([points.min(axis=0), points.max(axis=0)], 0, 1)
            result.boxes.append([*lo, *(hi - lo)])
        if len(arrays) != 1 or not _landmarks(
            result, arrays[0], width, height, MP_EYES, MP_MOUTH
        ):
            return result
        if raw.facial_transformation_matrixes and np.all(
            (arrays[0] >= 0) & (arrays[0] <= 1)
        ):
            matrix = np.asarray(raw.facial_transformation_matrixes[0])[:3, :3]
            # MediaPipe uses image Y up and Z toward the camera. Convert both axes.
            basis = np.diag([1, -1, -1])
            if np.isfinite(matrix).all():
                u, _, vh = np.linalg.svd(matrix)
                result.values.update(_pose(basis @ (u @ vh) @ basis))
        if raw.face_blendshapes and "mouth" in result.values:
            scores = {
                item.category_name: item.score for item in raw.face_blendshapes[0]
            }
            smile = [scores.get(k) for k in ("mouthSmileLeft", "mouthSmileRight")]
            if all(x is not None and np.isfinite(x) for x in smile):
                result.values["smile"] = sum(smile) / 2
        return result

    def close(self):
        self.detector.close()


class Haar:
    def __init__(self):
        self.detector = cv2.CascadeClassifier(
            cv2.data.haarcascades + "haarcascade_frontalface_default.xml"
        )
        if self.detector.empty():
            raise ModelError("OpenCV frontal face cascade failed to load")

    def boxes(self, image):
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        return self.detector.detectMultiScale(
            cv2.equalizeHist(gray), 1.15, 5, minSize=(40, 40)
        )

    def detect(self, image):
        height, width = image.shape[:2]
        return Observation(
            boxes=[
                [x / width, y / height, w / width, h / height]
                for x, y, w, h in self.boxes(image)
            ]
        )

    def close(self):
        pass


class Lbf(Haar):
    def __init__(self):
        missing = availability("lbf")
        if missing:
            raise ModelError(missing)
        path = model_path("lbf")
        super().__init__()
        self.facemark = cv2.face.createFacemarkLBF()
        self.facemark.loadModel(str(path))
        probe = np.zeros((96, 96, 3), np.uint8)
        ok, landmarks = self.facemark.fit(
            probe, np.array([[16, 16, 64, 64]], dtype=np.int32)
        )
        if not ok or np.asarray(landmarks).shape != (1, 1, 68, 2):
            raise ModelError("Facemark self-check returned invalid landmarks")

    def detect(self, image):
        height, width = image.shape[:2]
        boxes = self.boxes(image)
        result = Observation(
            boxes=[
                [x / width, y / height, w / width, h / height] for x, y, w, h in boxes
            ]
        )
        if len(boxes) != 1:
            return result
        ok, landmarks = self.facemark.fit(image, boxes)
        if not ok:
            return result
        points = np.asarray(landmarks).reshape(68, 2)
        normalized = points / (width, height)
        if not _landmarks(result, normalized, width, height, LBF_EYES, LBF_MOUTH):
            return result
        keypoints = points[[30, 8, 36, 45, 48, 54]].astype(np.float64)
        if not np.all((normalized >= 0) & (normalized <= 1)):
            return result
        # Generic face geometry in arbitrary units (image Y down and Z away).
        template = np.float64(
            [
                [0, 0, 0],
                [0, 63, 12],
                [-43, -33, 26],
                [43, -33, 26],
                [-29, 29, 24],
                [29, 29, 24],
            ]
        )
        camera = np.float64([[width, 0, width / 2], [0, width, height / 2], [0, 0, 1]])
        ok, vector, translation = cv2.solvePnP(template, keypoints, camera, None)
        if ok and translation[2, 0] > 0:
            projected = cv2.projectPoints(template, vector, translation, camera, None)[
                0
            ].reshape(-1, 2)
            error = np.sqrt(np.mean(np.sum((projected - keypoints) ** 2, axis=1)))
            if error <= 0.15 * np.linalg.norm(keypoints[2] - keypoints[3]):
                result.values.update(_pose(cv2.Rodrigues(vector)[0]))
        return result


FACTORIES = {"mediapipe": MediaPipe, "lbf": Lbf, "haar": Haar}
