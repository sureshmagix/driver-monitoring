import argparse

import uvicorn

from .protocol import HEADER, MAX_JPEG


def main():
    parser = argparse.ArgumentParser(
        description="Start the local driver-monitoring dashboard"
    )
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", default=8765, type=int)
    args = parser.parse_args()
    uvicorn.run(
        "driver_monitor.server:app",
        host=args.host,
        port=args.port,
        access_log=False,
        ws="websockets",
        ws_max_size=MAX_JPEG + HEADER.size,
        ws_max_queue=2,
        ws_per_message_deflate=False,
    )


if __name__ == "__main__":
    main()
