# ANPR-System Integration Guide

This project now supports an external ANPR API service compatible with `Runoi/ANPR-System`.

## Architecture

- Django sends photo payloads to `ANPR_API_URL` (`/recognize`).
- ANPR service returns JSON with `plate` and `confidence`.
- Django auto-fills order form fields and attaches photo metadata.

## Local Docker feasibility check

1. Start services:
   - `docker compose up -d --build anpr web`
2. Check ANPR health:
   - `curl http://localhost:8081/healthz`
3. Benchmark ANPR endpoint:
   - `python scripts/benchmark_anpr_api.py --url http://localhost:8081/recognize --token local-anpr-token --image <path-to-car-photo> --requests 20`

By default local compose uses `ANPR_ENGINE=mock`, which is fast and deterministic for UI/e2e verification.

## Switching to real Runoi engine

Set environment variables:

- `ANPR_ENGINE=runoi`
- `RUNOI_REPO_PATH=/opt/runoi-anpr`
- `RUNOI_YOLO_MODEL_PATH=<absolute-path-to-best.pt>`
- `RUNOI_OCR_MODEL_PATH=<absolute-path-to-crnn_ocr_model_int8_fx.pth>`
- `RUNOI_DEVICE=cpu` (or `cuda` on GPU host)

The service expects a checked-out `Runoi/ANPR-System` repository and model files available inside the container.

## API contract

Request (`POST /recognize`):

```json
{
  "filename": "car.jpg",
  "content_type": "image/jpeg",
  "image_base64": "<base64>",
  "encoding": "base64"
}
```

Response:

```json
{
  "plate": "A123BC77",
  "confidence": 0.91,
  "provider": "runoi"
}
```

## Production hardening knobs

- Token auth: `ANPR_API_TOKEN`
- Payload limit: `ANPR_MAX_IMAGE_BYTES`
- Rate limit: `ANPR_RATE_LIMIT_PER_MINUTE`
- Observability:
  - Health endpoint: `/healthz`
  - Prometheus metrics: `/metrics`

## Prometheus metrics to alert on

- `anpr_requests_total{status="error"}`: recognition failures.
- `anpr_requests_total{status="startup_error"}`: broken model/container state.
- `anpr_request_latency_seconds`: p95/p99 recognition latency.

Suggested alert thresholds:

- `error_rate > 5%` for 5 minutes.
- `p95_latency > 2.5s` for 10 minutes.
- `healthz != 200` for 2 minutes.

## Staged rollout checklist

1. **Stage**
   - `ANPR_ENGINE=mock`
   - Run `python scripts/anpr_smoke_test.py --base-url http://localhost:8081 --token <token>`
   - Verify order form autofill path and manual fallback.
2. **Pre-prod**
   - Switch to `ANPR_ENGINE=runoi`
   - Mount real Runoi repo/models and repeat smoke tests.
   - Run latency benchmark:
     - `python scripts/benchmark_anpr_api.py --url http://localhost:8081/recognize --token <token> --image <car-photo> --requests 50`
3. **Production**
   - Roll out with conservative timeout (`ANPR_TIMEOUT_SEC=8`) and confidence floor.
   - Observe error/latency metrics for first traffic window.
   - Keep manual-order fallback enabled.
