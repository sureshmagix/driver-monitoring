"""Explicit, integrity-checked installation of optional local model assets."""

import argparse
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.request import urlopen

from .models import ASSETS, MODEL_DIR, ModelError, verify_model

SOURCES = {
    "mediapipe": "https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task",
    "lbf": "https://raw.githubusercontent.com/kurnianggoro/GSOC2017/master/data/lbfmodel.yaml",
}


def install(backend, check_only):
    filename, checksum = ASSETS[backend]
    target = MODEL_DIR / filename
    if check_only:
        verify_model(target, checksum)
        return target
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with NamedTemporaryFile(dir=MODEL_DIR, suffix=".part", delete=False) as file:
            temporary = Path(file.name)
            with urlopen(SOURCES[backend], timeout=30) as response:
                total = 0
                while chunk := response.read(1024 * 1024):
                    total += len(chunk)
                    if total > 64_000_000:
                        raise ModelError("Model download exceeded the file size limit")
                    file.write(chunk)
        verify_model(temporary, checksum)
        temporary.replace(target)
        return target
    finally:
        if temporary:
            temporary.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(
        description="Install an optional landmark model. See the README for model terms."
    )
    parser.add_argument("backend", choices=SOURCES)
    parser.add_argument(
        "--check",
        action="store_true",
        help="Verify the existing file without using the network",
    )
    args = parser.parse_args()
    try:
        print(f"Verified {install(args.backend, args.check)}")
    except (OSError, ModelError) as error:
        parser.exit(1, f"Model setup failed: {error}\n")


if __name__ == "__main__":
    main()
