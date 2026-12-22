from __future__ import annotations

import argparse
import base64
import json
import sys
from urllib import request


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Smoke-test ANPR service.")
    parser.add_argument("--base-url", default="http://localhost:8081")
    parser.add_argument("--token", default="")
    return parser.parse_args()


def get(url: str) -> str:
    with request.urlopen(url, timeout=5) as resp:
        return resp.read().decode("utf-8")


def post(url: str, token: str) -> str:
    payload = {
        "filename": "smoke.jpg",
        "content_type": "image/jpeg",
        "image_base64": base64.b64encode(bytes([255, 216, 255, 217])).decode("ascii"),
        "encoding": "base64",
    }
    req = request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            **({"Authorization": f"Bearer {token}"} if token else {}),
        },
        method="POST",
    )
    with request.urlopen(req, timeout=10) as resp:
        return resp.read().decode("utf-8")


def main() -> int:
    args = parse_args()
    health = get(f"{args.base_url}/healthz")
    recognize = post(f"{args.base_url}/recognize", token=args.token)
    print("healthz:", health)
    print("recognize:", recognize)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
