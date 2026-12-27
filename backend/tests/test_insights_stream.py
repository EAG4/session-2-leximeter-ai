"""Mocked unit and endpoint tests for Gemini streaming, validation, and single-retry logic."""

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from google.genai import errors as genai_errors
from pydantic import ValidationError

# Ensure backend/ is importable when pytest runs from repo root or backend/.
BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from main import app, get_gemini_service  # noqa: E402
from schemas import InsightResponse  # noqa: E402
from services.gemini_client import GeminiInsightsService  # noqa: E402

VALID_PAYLOAD = {
    "language": "English",
    "content_type": "technical_explanation",
    "summary": "Explains how tokens work in large language models.",
    "key_points": [
        "Tokens are subword units processed by LLMs.",
        "Fewer tokens reduce latency and cost.",
    ],
    "key_terms": [
        {
            "term": "Token",
            "explanation": "A unit of text processed by an LLM.",
        }
    ],
    "token_efficiency_tip": "Remove redundant filler words before sending prompts.",
}


class FakeAsyncModels:
    """Mock for client.aio.models.generate_content_stream."""

    def __init__(self, scripted_attempts: list[list[str] | Exception]) -> None:
        self._attempts = scripted_attempts
        self.calls: list[dict] = []

    async def generate_content_stream(self, *, model: str, contents: str, config=None):
        call_index = len(self.calls)
        self.calls.append({"model": model, "contents": contents, "config": config})

        outcome = self._attempts[call_index]
        if isinstance(outcome, Exception):
            raise outcome

        async def _gen():
            for chunk_text in outcome:
                yield SimpleNamespace(text=chunk_text)

        return _gen()


class FakeGenAIClient:
    """Mock for google.genai.Client."""

    def __init__(self, scripted_attempts: list[list[str] | Exception]) -> None:
        self.models = FakeAsyncModels(scripted_attempts)
        self.aio = SimpleNamespace(models=self.models)


def parse_sse_events(raw_body: str) -> list[tuple[str, dict]]:
    """Parse raw SSE text into a list of (event_name, json_data) tuples."""
    events: list[tuple[str, dict]] = []
    for block in raw_body.strip().split("\n\n"):
        if not block.strip():
            continue
        event_name = ""
        data_line = ""
        for line in block.splitlines():
            if line.startswith("event: "):
                event_name = line[len("event: "):].strip()
            elif line.startswith("data: "):
                data_line = line[len("data: "):].strip()
        events.append((event_name, json.loads(data_line)))
    return events


def test_schema_rejects_unexpected_extra_fields() -> None:
    """InsightResponse must reject unexpected extra fields (extra='forbid')."""
    bad_data = {**VALID_PAYLOAD, "unexpected_field": "should_fail"}
    with pytest.raises(ValidationError):
        InsightResponse.model_validate(bad_data)


def test_first_response_valid_succeeds_without_retry() -> None:
    """Scenario 1: Valid JSON on first attempt succeeds with 1 Gemini call."""
    valid_json = json.dumps(VALID_PAYLOAD)
    midpoint = len(valid_json) // 2
    fake_client = FakeGenAIClient([[valid_json[:midpoint], valid_json[midpoint:]]])

    service = GeminiInsightsService(
        api_key="test-key-not-real",
        default_model="gemini-3.5-flash-lite",
        client=fake_client,
    )
    app.dependency_overrides[get_gemini_service] = lambda: service

    try:
        client = TestClient(app)
        response = client.post("/api/insights/stream", json={"text": "Tokens are units of text."})
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")

        events = parse_sse_events(response.text)
        event_names = [name for name, _ in events]
        assert event_names == ["status", "chunk", "chunk", "result", "done"]

        result_event = next(data for name, data in events if name == "result")
        assert result_event == VALID_PAYLOAD

        done_event = next(data for name, data in events if name == "done")
        assert done_event == {"ok": True}

        # Verify no retry occurred.
        assert len(fake_client.models.calls) == 1
    finally:
        app.dependency_overrides.clear()


def test_first_invalid_second_valid_retries_once_with_error() -> None:
    """Scenario 2: Invalid first response triggers exactly 1 retry containing the validation error."""
    # Missing required field 'token_efficiency_tip' and includes an extra field
    invalid_attempt_1 = json.dumps(
        {
            "language": "English",
            "content_type": "technical_explanation",
            "summary": "Short summary.",
            "key_points": ["Point 1"],
            "key_terms": [],
            "extra_bogus": 123,
        }
    )
    valid_attempt_2 = json.dumps(VALID_PAYLOAD)

    fake_client = FakeGenAIClient([[invalid_attempt_1], [valid_attempt_2]])
    service = GeminiInsightsService(
        api_key="test-key-not-real",
        default_model="gemini-3.5-flash-lite",
        client=fake_client,
    )
    app.dependency_overrides[get_gemini_service] = lambda: service

    try:
        client = TestClient(app)
        response = client.post("/api/insights/stream", json={"text": "Explain tokens."})
        assert response.status_code == 200

        events = parse_sse_events(response.text)
        event_names = [name for name, _ in events]
        assert event_names == ["status", "chunk", "status", "chunk", "result", "done"]

        # Verify retry status event was emitted.
        retry_status = [data for name, data in events if name == "status"][1]
        assert retry_status["attempt"] == 2
        assert "Retrying once" in retry_status["message"]

        # Verify final result and done events.
        result_event = next(data for name, data in events if name == "result")
        assert result_event == VALID_PAYLOAD
        assert events[-1] == ("done", {"ok": True})

        # Verify exactly 2 calls and that attempt 2 prompt includes invalid output + validation error.
        assert len(fake_client.models.calls) == 2
        retry_prompt = fake_client.models.calls[1]["contents"]
        assert "extra_bogus" in retry_prompt
        assert "Validation Error:" in retry_prompt
    finally:
        app.dependency_overrides.clear()


def test_both_responses_invalid_returns_controlled_error_after_one_retry() -> None:
    """Scenario 3: If retry also fails validation, emit controlled error and close stream."""
    invalid_attempt_1 = "{not valid json"
    invalid_attempt_2 = json.dumps({"language": "English"})  # missing required fields

    fake_client = FakeGenAIClient([[invalid_attempt_1], [invalid_attempt_2]])
    service = GeminiInsightsService(
        api_key="test-key-not-real",
        default_model="gemini-3.5-flash-lite",
        client=fake_client,
    )
    app.dependency_overrides[get_gemini_service] = lambda: service

    try:
        client = TestClient(app)
        response = client.post("/api/insights/stream", json={"text": "Explain tokens."})
        assert response.status_code == 200

        events = parse_sse_events(response.text)
        event_names = [name for name, _ in events]
        assert event_names == ["status", "chunk", "status", "chunk", "error", "done"]

        error_event = next(data for name, data in events if name == "error")
        assert error_event["error_code"] == "SCHEMA_VALIDATION_FAILED"
        assert error_event["retried"] is True
        assert events[-1] == ("done", {"ok": False})

        # Must stop after exactly 1 retry (2 total calls).
        assert len(fake_client.models.calls) == 2
    finally:
        app.dependency_overrides.clear()


def test_api_error_is_not_treated_as_validation_failure() -> None:
    """API/rate-limit errors must fail immediately without triggering schema validation retry."""
    rate_limit_exc = genai_errors.APIError(code=429, response_json={"error": {"message": "Quota"}})
    fake_client = FakeGenAIClient([rate_limit_exc])

    service = GeminiInsightsService(
        api_key="test-key-not-real",
        default_model="gemini-3.5-flash-lite",
        client=fake_client,
    )
    app.dependency_overrides[get_gemini_service] = lambda: service

    try:
        client = TestClient(app)
        response = client.post("/api/insights/stream", json={"text": "Explain tokens."})
        assert response.status_code == 200

        events = parse_sse_events(response.text)
        event_names = [name for name, _ in events]
        assert event_names == ["status", "error", "done"]

        error_event = next(data for name, data in events if name == "error")
        assert error_event["error_code"] == "GEMINI_RATE_LIMIT"
        assert error_event["retried"] is False
        assert events[-1] == ("done", {"ok": False})
        assert len(fake_client.models.calls) == 1
    finally:
        app.dependency_overrides.clear()
