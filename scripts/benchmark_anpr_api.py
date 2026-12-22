from __future__ import annotations

import argparse
import base64
import json
import statistics
import time
from pathlib import Path
from urllib import request


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Benchmark ANPR HTTP API.")
    parser.add_argument("--url", default="http://localhost:8081/recognize")
    parser.add_argument("--image", required=True, help="Path to test image")
    parser.add_argument("--requests", type=int, default=20)
    parser.add_argument("--token", default="", help="Bearer token (optional)")
    return parser.parse_args()


def percentile(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    idx = int(round((p / 100.0) * (len(values) - 1)))
    return sorted(values)[idx]


def main() -> None:
    args = parse_args()
    image_bytes = Path(args.image).read_bytes()
    payload = json.dumps(
        {
            "filename": Path(args.image).name,
            "content_type": "image/jpeg",
            "image_base64": base64.b64encode(image_bytes).decode("ascii"),
            "encoding": "base64",
        }
    ).encode("utf-8")

    latencies_ms: list[float] = []
    for _ in range(args.requests):
        req = request.Request(
            args.url,
            data=payload,
            headers={
                "Content-Type": "application/json",
                **({"Authorization": f"Bearer {args.token}"} if args.token else {}),
            },
            method="POST",
        )
        started = time.perf_counter()
        with request.urlopen(req, timeout=20) as resp:
            _ = resp.read()
        latencies_ms.append((time.perf_counter() - started) * 1000.0)

    print("ANPR benchmark results")
    print(f"requests={args.requests}")
    print(f"mean_ms={statistics.fmean(latencies_ms):.2f}")
    print(f"p50_ms={percentile(latencies_ms, 50):.2f}")
    print(f"p95_ms={percentile(latencies_ms, 95):.2f}")
    print(f"p99_ms={percentile(latencies_ms, 99):.2f}")
    print(f"max_ms={max(latencies_ms):.2f}")


if __name__ == "__main__":
    main()
