"""FastAPI application entrypoint for the LexiMeter AI local backend."""

import json
import logging
from collections.abc import AsyncIterator
from typing import Any

import uvicorn
from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse

from config import get_settings
from schemas import BenchmarkResponse, ErrorResponse, HealthResponse, InsightRequest
from services.benchmark import BenchmarkService
from services.gemini_client import GeminiInsightsService

settings = get_settings()

logging.basicConfig(
    level=getattr(logging, settings.log_level.upper(), logging.INFO),
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger("leximeter.backend")

app = FastAPI(
    title="LexiMeter AI Backend",
    version="0.2.0",
    description="Local FastAPI backend for LexiMeter AI Chrome Extension.",
)

# Explicit origin allowlist only (no wildcards). Extension origin will be added in Phase 4.
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)


def get_gemini_service() -> GeminiInsightsService:
    """Dependency provider for GeminiInsightsService (easy to override in tests)."""
    current = get_settings()
    return GeminiInsightsService(
        api_key=current.gemini_api_key,
        default_model=current.default_gemini_model,
    )


def get_benchmark_service(
    gemini_service: GeminiInsightsService = Depends(get_gemini_service),
) -> BenchmarkService:
    """Dependency provider for BenchmarkService."""
    return BenchmarkService(gemini_service=gemini_service, settings=get_settings())


def format_sse(event: str, data: dict[str, Any]) -> str:
    """Format a Server-Sent Event frame."""
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """Catch unexpected errors and return a controlled ErrorResponse instead of a raw traceback."""
    logger.exception("Unhandled error on %s %s", request.method, request.url.path)
    payload = ErrorResponse(
        error_code="INTERNAL_SERVER_ERROR",
        message="An unexpected backend error occurred.",
        retried=False,
    )
    return JSONResponse(status_code=500, content=payload.model_dump())


@app.get("/health", response_model=HealthResponse, tags=["System"])
async def health_check() -> HealthResponse:
    """Lightweight health check endpoint for the Chrome extension and local monitoring."""
    return HealthResponse(status="ok")


@app.post("/api/insights/stream", tags=["AI Insights"])
async def stream_insights(
    payload: InsightRequest,
    service: GeminiInsightsService = Depends(get_gemini_service),
) -> StreamingResponse:
    """Stream AI insights via Server-Sent Events with schema validation and 1 retry."""

    async def event_generator() -> AsyncIterator[str]:
        async for item in service.stream_insights(text=payload.text, model=payload.model):
            yield format_sse(item["event"], item["data"])

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@app.post("/api/benchmark", response_model=BenchmarkResponse, tags=["Benchmark"])
async def run_benchmark(
    benchmark_service: BenchmarkService = Depends(get_benchmark_service),
) -> BenchmarkResponse:
    """Run the fixed 3-case benchmark sequentially across both configured Gemini models."""
    return await benchmark_service.run_benchmark()


if __name__ == "__main__":
    uvicorn.run(
        "main:app",
        host=settings.host,
        port=settings.port,
        reload=True,
    )
