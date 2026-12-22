from __future__ import annotations

import base64
import hashlib
import importlib.util
import logging
import os
import threading
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse, PlainTextResponse
from pydantic import BaseModel, Field
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest


logger = logging.getLogger("anpr-service")
logging.basicConfig(
    level=os.environ.get("ANPR_LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)


REQUEST_COUNTER = Counter(
    "anpr_requests_total",
    "Total ANPR requests grouped by status.",
    ["status"],
)
LATENCY_HISTOGRAM = Histogram(
    "anpr_request_latency_seconds",
    "ANPR request duration in seconds.",
)


class RecognizeRequest(BaseModel):
    filename: str = ""
    content_type: str = "application/octet-stream"
    image_base64: str = Field(min_length=8)
    encoding: str = "base64"


class RecognizeResponse(BaseModel):
    plate: str = ""
    confidence: float | None = None
    provider: str


@dataclass(slots=True)
class Recognition:
    plate: str
    confidence: float | None


class MockEngine:
    def __init__(self) -> None:
        self.default_plate = os.environ.get("ANPR_MOCK_PLATE", "A000AA77").strip().upper()

    def recognize(self, image_bytes: bytes, filename: str = "") -> Recognition:
        if not image_bytes:
            return Recognition(plate="", confidence=None)
        if os.environ.get("ANPR_MOCK_STABLE", "false").lower() in {"1", "true", "yes"}:
            return Recognition(plate=self.default_plate, confidence=0.75)
        digest = hashlib.sha1(image_bytes + filename.encode("utf-8")).hexdigest().upper()
        region = int(digest[:2], 16) % 99 + 1
        digits = "0123456789"
        letters = "ABCEHKMOPTXY"
        d1 = digits[int(digest[2], 16) % 10]
        d2 = digits[int(digest[3], 16) % 10]
        d3 = digits[int(digest[4], 16) % 10]
        l1 = letters[int(digest[5], 16) % len(letters)]
        l2 = letters[int(digest[6], 16) % len(letters)]
        l3 = letters[int(digest[7], 16) % len(letters)]
        plate = f"{l1}{d1}{d2}{d3}{l2}{l3}{region:02d}"
        return Recognition(plate=plate, confidence=0.75)


class RunoiEngine:
    def __init__(self) -> None:
        repo_path = Path(os.environ.get("RUNOI_REPO_PATH", "/opt/runoi-anpr")).resolve()
        inference_path = repo_path / "inference.py"
        if not inference_path.exists():
            raise RuntimeError(
                f"Runoi inference.py not found at {inference_path}. "
                "Set RUNOI_REPO_PATH or mount the repository."
            )

        spec = importlib.util.spec_from_file_location("runoi_inference", inference_path)
        if spec is None or spec.loader is None:
            raise RuntimeError("Could not load runoi inference module.")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)

        yolo_path = os.environ.get(
            "RUNOI_YOLO_MODEL_PATH",
            str(repo_path / "models" / "yolo" / "model" / "best.pt"),
        )
        ocr_path = os.environ.get(
            "RUNOI_OCR_MODEL_PATH",
            str(repo_path / "models" / "ocr_crnn" / "quant" / "crnn_ocr_model_int8_fx.pth"),
        )

        if not Path(yolo_path).exists():
            raise RuntimeError(f"YOLO model file not found: {yolo_path}")
        if not Path(ocr_path).exists():
            raise RuntimeError(f"OCR model file not found: {ocr_path}")

        module.Config.YOLO_MODEL_PATH = yolo_path
        module.Config.OCR_MODEL_PATH = ocr_path
        module.Config.DEVICE = module.torch.device(os.environ.get("RUNOI_DEVICE", "cpu"))

        self._module = module
        self._detector = module.YOLODetector(module.Config.YOLO_MODEL_PATH, module.Config.DEVICE)
        self._recognizer = module.CRNNRecognizer(module.Config.OCR_MODEL_PATH, module.Config.DEVICE)
        self._pipeline = module.ANPR_Pipeline(self._recognizer)

    def recognize(self, image_bytes: bytes, filename: str = "") -> Recognition:
        np_arr = np.frombuffer(image_bytes, dtype=np.uint8)
        frame = cv2.imdecode(np_arr, cv2.IMREAD_COLOR)
        if frame is None:
            raise ValueError("Image decode failed. Unsupported file or invalid payload.")
        detections = self._detector.detect(frame)
        if not detections:
            return Recognition(plate="", confidence=None)
        results = self._pipeline.process_frame(frame, detections)
        if not results:
            return Recognition(plate="", confidence=None)

        best = max(results, key=lambda x: float(x.get("confidence", 0.0)))
        plate = (best.get("text") or "").strip().upper()
        conf = best.get("confidence")
        return Recognition(plate=plate, confidence=float(conf) if conf is not None else None)


class InMemoryRateLimiter:
    def __init__(self, limit_per_minute: int) -> None:
        self._limit = max(1, int(limit_per_minute))
        self._calls_by_ip: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def check_or_raise(self, ip: str) -> None:
        now = time.monotonic()
        window_start = now - 60.0
        with self._lock:
            bucket = self._calls_by_ip.setdefault(ip, deque())
            while bucket and bucket[0] < window_start:
                bucket.popleft()
            if len(bucket) >= self._limit:
                raise HTTPException(status_code=429, detail="Rate limit exceeded.")
            bucket.append(now)


class EngineManager:
    def __init__(self) -> None:
        self.engine_name = os.environ.get("ANPR_ENGINE", "mock").strip().lower()
        self.provider = self.engine_name
        self.engine = self._build_engine(self.engine_name)

    def _build_engine(self, name: str) -> Any:
        if name == "mock":
            logger.info("ANPR engine: mock")
            return MockEngine()
        if name == "runoi":
            logger.info("ANPR engine: runoi")
            return RunoiEngine()
        raise RuntimeError(f"Unsupported ANPR_ENGINE value: {name}")

    def recognize(self, image_bytes: bytes, filename: str = "") -> Recognition:
        return self.engine.recognize(image_bytes=image_bytes, filename=filename)


MAX_IMAGE_BYTES = int(os.environ.get("ANPR_MAX_IMAGE_BYTES", str(8 * 1024 * 1024)))
TOKEN = (os.environ.get("ANPR_API_TOKEN", "") or "").strip()
RATE_LIMITER = InMemoryRateLimiter(int(os.environ.get("ANPR_RATE_LIMIT_PER_MINUTE", "120")))

try:
    ENGINE_MANAGER = EngineManager()
    STARTUP_ERROR = ""
except Exception as exc:
    ENGINE_MANAGER = None
    STARTUP_ERROR = str(exc)
    logger.exception("ANPR service initialization failed: %s", exc)


app = FastAPI(title="ANPR Service", version="1.0.0")


def _decode_payload(payload: RecognizeRequest) -> bytes:
    if payload.encoding.lower() != "base64":
        raise HTTPException(status_code=400, detail="Only base64 encoding is supported.")
    try:
        image_bytes = base64.b64decode(payload.image_base64, validate=True)
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Invalid base64 payload.") from exc
    if not image_bytes:
        raise HTTPException(status_code=400, detail="Empty image payload.")
    if len(image_bytes) > MAX_IMAGE_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"Image payload is too large. Max allowed bytes: {MAX_IMAGE_BYTES}.",
        )
    return image_bytes


def _check_token(auth_header: str | None) -> None:
    if not TOKEN:
        return
    expected = f"Bearer {TOKEN}"
    if auth_header != expected:
        raise HTTPException(status_code=401, detail="Invalid ANPR API token.")


@app.get("/healthz")
def healthz() -> JSONResponse:
    if STARTUP_ERROR:
        return JSONResponse(
            status_code=503,
            content={"ok": False, "engine": os.environ.get("ANPR_ENGINE", "mock"), "error": STARTUP_ERROR},
        )
    return JSONResponse(
        status_code=200,
        content={"ok": True, "engine": ENGINE_MANAGER.provider if ENGINE_MANAGER else "unknown"},
    )


@app.get("/metrics")
def metrics() -> PlainTextResponse:
    return PlainTextResponse(generate_latest().decode("utf-8"), media_type=CONTENT_TYPE_LATEST)


@app.post("/recognize", response_model=RecognizeResponse)
def recognize(
    payload: RecognizeRequest,
    request: Request,
    authorization: str | None = Header(default=None),
) -> RecognizeResponse:
    if STARTUP_ERROR or ENGINE_MANAGER is None:
        REQUEST_COUNTER.labels(status="startup_error").inc()
        raise HTTPException(status_code=503, detail=f"ANPR engine unavailable: {STARTUP_ERROR}")

    RATE_LIMITER.check_or_raise(request.client.host if request.client else "unknown")
    _check_token(authorization)
    image_bytes = _decode_payload(payload)

    started = time.perf_counter()
    try:
        result = ENGINE_MANAGER.recognize(image_bytes=image_bytes, filename=payload.filename)
        REQUEST_COUNTER.labels(status="ok").inc()
        return RecognizeResponse(plate=result.plate, confidence=result.confidence, provider=ENGINE_MANAGER.provider)
    except HTTPException:
        REQUEST_COUNTER.labels(status="http_error").inc()
        raise
    except Exception as exc:
        REQUEST_COUNTER.labels(status="error").inc()
        logger.exception("ANPR recognize failed: %s", exc)
        raise HTTPException(status_code=422, detail=f"ANPR recognition failed: {exc}") from exc
    finally:
        LATENCY_HISTOGRAM.observe(time.perf_counter() - started)
