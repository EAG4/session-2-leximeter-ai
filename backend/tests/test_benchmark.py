"""Mocked unit and endpoint tests for two-model sequential benchmarking."""

import json
import sys
from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient
from google.genai import errors as genai_errors
from google.genai import types

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from config import Settings  # noqa: E402
from main import app, get_benchmark_service  # noqa: E402
from services.benchmark import FIXED_BENCHMARK_CASES, BenchmarkService  # noqa: E402
from services.gemini_client import GeminiInsightsService  # noqa: E402

VALID_JSON = json.dumps(
    {
        "language": "English",
        "content_type": "technical_explanation",
        "summary": "Valid summary.",
        "key_points": ["Point 1"],
        "key_terms": [{"term": "Token", "explanation": "Subword unit."}],
        "token_efficiency_tip": "Keep prompts concise.",
    }
)


class FakeBenchmarkModels:
    """Mock async streaming model that records call order, config, and emits usage_metadata."""

    def __init__(self, scripted_calls: list[dict]) -> None:
        self._scripted = scripted_calls
        self.recorded_calls: list[dict] = []

    async def generate_content_stream(self, *, model: str, contents: str, config=None):
        idx = len(self.recorded_calls)
        self.recorded_calls.append({"model": model, "contents": contents, "config": config})
        spec = self._scripted[idx]

        if "error" in spec:
            raise spec["error"]

        async def _gen():
            chunks = spec["chunks"]
            for i, text in enumerate(chunks):
                is_last = i == len(chunks) - 1
                meta = spec.get("usage") if is_last else None
                yield SimpleNamespace(text=text, usage_metadata=meta)

        return _gen()


class FakeBenchmarkClient:
    def __init__(self, scripted_calls: list[dict]) -> None:
        self.models = FakeBenchmarkModels(scripted_calls)
        self.aio = SimpleNamespace(models=self.models)


def _usage(prompt: int, cand: int, thoughts: int = 0) -> SimpleNamespace:
    return SimpleNamespace(
        prompt_token_count=prompt,
        candidates_token_count=cand,
        thoughts_token_count=thoughts,
    )


def test_benchmark_runs_sequentially_with_usage_cost_and_retry(tmp_path: Path) -> None:
    """Verify 2 models x 3 cases run sequentially, sum retry usage, and write JSON/MD reports."""
    # Model 1 (3.5-flash-lite): case 1 valid, case 2 invalid->valid (1 retry), case 3 valid
    # Model 2 (3.8-flash): all 3 valid
    scripted = [
        {"chunks": [VALID_JSON], "usage": _usage(100, 50, 10)},
        {"chunks": ["{bad json"], "usage": _usage(110, 10, 0)},
        {"chunks": [VALID_JSON], "usage": _usage(140, 60, 5)},
        {"chunks": [VALID_JSON], "usage": _usage(90, 40, 0)},
        {"chunks": [VALID_JSON], "usage": _usage(100, 50, 20)},
        {"chunks": [VALID_JSON], "usage": _usage(110, 55, 15)},
        {"chunks": [VALID_JSON], "usage": _usage(90, 45, 5)},
    ]
    fake_client = FakeBenchmarkClient(scripted)
    gemini_svc = GeminiInsightsService(
        api_key="test-key",
        default_model="gemini-3.5-flash-lite",
        client=fake_client,
    )
    settings = Settings(gemini_api_key="test-key", is_free_tier=True)
    bench_svc = BenchmarkService(
        gemini_service=gemini_svc,
        settings=settings,
        results_dir=tmp_path,
    )

    app.dependency_overrides[get_benchmark_service] = lambda: bench_svc
    try:
        client = TestClient(app)
        resp = client.post("/api/benchmark")
        assert resp.status_code == 200
        data = resp.json()

        assert data["models"] == ["gemini-3.5-flash-lite", "gemini-3.8-flash"]
        assert len(data["cases"]) == 6
        assert len(data["aggregates"]) == 2

        # Sequential order check: all 3.5-flash-lite calls precede 3.8-flash calls.
        called_models = [c["model"] for c in fake_client.models.recorded_calls]
        assert called_models == [
            "gemini-3.5-flash-lite",
            "gemini-3.5-flash-lite",
            "gemini-3.5-flash-lite",
            "gemini-3.5-flash-lite",
            "gemini-3.8-flash",
            "gemini-3.8-flash",
            "gemini-3.8-flash",
        ]

        # Verify low thinking config was passed on all calls.
        for call in fake_client.models.recorded_calls:
            assert call["config"].thinking_config.thinking_level == types.ThinkingLevel.LOW

        # Check retry case (case 2 on 3.5-flash-lite) summed usage from both attempts:
        # input = 110 + 140 = 250; output = (10+0) + (60+5) = 75; thinking = 5
        retry_case = data["cases"][1]
        assert retry_case["case_id"] == FIXED_BENCHMARK_CASES[1].case_id
        assert retry_case["first_attempt_valid"] is False
        assert retry_case["schema_valid"] is True
        assert retry_case["attempts"] == 2
        assert retry_case["input_tokens"] == 250
        assert retry_case["output_tokens"] == 75
        assert retry_case["thinking_tokens"] == 5
        assert retry_case["actual_free_tier_cost_usd"] == 0.0
        assert retry_case["task_success"] is None  # Kept separate for manual review

        # Verify cost calculation for 3.5-flash-lite ($0.30/1M in, $2.50/1M out):
        expected_cost = round((250 / 1_000_000) * 0.30 + (75 / 1_000_000) * 2.50, 8)
        assert retry_case["estimated_standard_tier_cost_usd"] == expected_cost

        # Verify files were written to tmp_path.
        assert Path(data["json_report_path"]).exists()
        assert Path(data["markdown_report_path"]).exists()
    finally:
        app.dependency_overrides.clear()


def test_benchmark_handles_missing_usage_and_api_errors_without_retry(tmp_path: Path) -> None:
    """Missing usage_metadata reports None; API errors are recorded without retry."""
    rate_limit = genai_errors.APIError(code=429, response_json={"error": {"message": "Rate limit"}})
    scripted = [
        {"chunks": [VALID_JSON], "usage": None},  # Missing usage metadata
        {"error": rate_limit},  # API error: must NOT retry
        {"chunks": [VALID_JSON], "usage": _usage(80, 30, 0)},
        {"chunks": [VALID_JSON], "usage": _usage(90, 40, 0)},
        {"chunks": [VALID_JSON], "usage": _usage(90, 40, 0)},
        {"chunks": [VALID_JSON], "usage": _usage(90, 40, 0)},
    ]
    fake_client = FakeBenchmarkClient(scripted)
    gemini_svc = GeminiInsightsService(
        api_key="test-key",
        default_model="gemini-3.5-flash-lite",
        client=fake_client,
    )
    settings = Settings(gemini_api_key="test-key", is_free_tier=True)
    bench_svc = BenchmarkService(
        gemini_service=gemini_svc,
        settings=settings,
        results_dir=tmp_path,
    )

    app.dependency_overrides[get_benchmark_service] = lambda: bench_svc
    try:
        client = TestClient(app)
        resp = client.post("/api/benchmark")
        assert resp.status_code == 200
        data = resp.json()

        # Case 1: missing usage metadata -> None (never invented)
        c0 = data["cases"][0]
        assert c0["input_tokens"] is None
        assert c0["output_tokens"] is None
        assert c0["estimated_standard_tier_cost_usd"] is None

        # Case 2: API error -> 1 attempt only, recorded cleanly
        c1 = data["cases"][1]
        assert c1["schema_valid"] is False
        assert c1["attempts"] == 1
        assert c1["error_code"] == "GEMINI_RATE_LIMIT"

        agg0 = data["aggregates"][0]
        assert agg0["api_error_count"] == 1
        assert agg0["schema_pass_count"] == 2
        assert len(fake_client.models.recorded_calls) == 6
    finally:
        app.dependency_overrides.clear()
