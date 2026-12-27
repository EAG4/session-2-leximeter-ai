"""Google GenAI streaming client with Pydantic validation and single corrective retry."""

import asyncio
import json
import logging
import time
from collections.abc import AsyncIterator
from typing import Any

from google import genai
from google.genai import errors as genai_errors
from google.genai import types
from pydantic import ValidationError

from schemas import ErrorResponse, InsightResponse

logger = logging.getLogger("leximeter.gemini")

SYSTEM_INSTRUCTION = (
    "You are LexiMeter AI, a concise text and prompt analysis assistant. "
    "Analyze the user's selected text and respond ONLY with valid JSON matching the exact schema:\n"
    "- language: primary language of the text (e.g., English, Python)\n"
    "- content_type: category such as technical_explanation, article, code, documentation, or email\n"
    "- summary: clear, concise explanation or summary of the selected text\n"
    "- key_points: non-empty list of important takeaways\n"
    "- key_terms: list of objects with 'term' and 'explanation' for key concepts\n"
    "- token_efficiency_tip: practical suggestion related to token usage or prompt clarity\n"
    "Do not include any extra fields outside this schema."
)


class GeminiAPIError(Exception):
    """Raised for Gemini API, authentication, rate-limit, or network failures (never retried as schema errors)."""

    def __init__(self, error_code: str, message: str) -> None:
        super().__init__(message)
        self.error_code = error_code
        self.message = message


def _strip_additional_properties(node: Any) -> Any:
    """Recursively remove 'additionalProperties' so Gemini's OpenAPI schema accepts it.

    Pydantic still enforces extra='forbid' locally when validating the response.
    """
    if isinstance(node, dict):
        return {
            k: _strip_additional_properties(v)
            for k, v in node.items()
            if k != "additionalProperties"
        }
    if isinstance(node, list):
        return [_strip_additional_properties(item) for item in node]
    return node


def _strip_code_fences(raw_text: str) -> str:
    """Remove optional markdown ```json fences if a model wraps its JSON output."""
    text = raw_text.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    return text


def _classify_api_error(exc: genai_errors.APIError) -> GeminiAPIError:
    """Map Google GenAI APIError status codes to controlled, non-sensitive error codes."""
    status = getattr(exc, "code", None)
    if status in (401, 403):
        return GeminiAPIError(
            error_code="GEMINI_AUTH_ERROR",
            message="Gemini API authentication failed. Check GEMINI_API_KEY in backend/.env.",
        )
    if status == 429:
        return GeminiAPIError(
            error_code="GEMINI_RATE_LIMIT",
            message="Gemini API rate limit exceeded. Please wait and try again.",
        )
    return GeminiAPIError(
        error_code="GEMINI_API_ERROR",
        message=f"Gemini API request failed (status {status or 'unknown'}).",
    )


class GeminiInsightsService:
    """Streams structured AI insights from Gemini with 1-retry Pydantic schema validation."""

    def __init__(
        self,
        api_key: str,
        default_model: str = "gemini-3.5-flash-lite",
        client: Any | None = None,
    ) -> None:
        self._api_key = api_key
        self.default_model = default_model
        self._client = client

    def _get_client(self) -> Any:
        """Lazily initialize the Google GenAI client without ever logging the API key."""
        if self._client is not None:
            return self._client
        if not self._api_key or not self._api_key.strip():
            raise GeminiAPIError(
                error_code="MISSING_API_KEY",
                message="GEMINI_API_KEY is not configured in backend/.env.",
            )
        self._client = genai.Client(api_key=self._api_key.strip())
        return self._client

    async def _stream_raw_attempt(
        self,
        *,
        model: str,
        contents: str,
        thinking_level: types.ThinkingLevel | None = None,
        usage_out: dict[str, int | None] | None = None,
    ) -> AsyncIterator[str]:
        """Stream raw text chunks for a single Gemini generation call."""
        client = self._get_client()
        thinking_cfg = (
            types.ThinkingConfig(thinking_level=thinking_level)
            if thinking_level is not None
            else None
        )
        config = types.GenerateContentConfig(
            system_instruction=SYSTEM_INSTRUCTION,
            response_mime_type="application/json",
            response_json_schema=_strip_additional_properties(InsightResponse.model_json_schema()),
            thinking_config=thinking_cfg,
        )

        try:
            async with asyncio.timeout(45.0):
                stream = await client.aio.models.generate_content_stream(
                    model=model,
                    contents=contents,
                    config=config,
                )
                async for chunk in stream:
                    meta = getattr(chunk, "usage_metadata", None)
                    if meta is not None and usage_out is not None:
                        prompt_tokens = getattr(meta, "prompt_token_count", None)
                        cand_tokens = getattr(meta, "candidates_token_count", None)
                        thought_tokens = getattr(meta, "thoughts_token_count", None)
                        if prompt_tokens is not None:
                            usage_out["input_tokens"] = int(prompt_tokens)
                        if cand_tokens is not None:
                            usage_out["output_tokens"] = int(cand_tokens) + int(thought_tokens or 0)
                        if thought_tokens is not None:
                            usage_out["thinking_tokens"] = int(thought_tokens)
                    chunk_text = getattr(chunk, "text", None)
                    if chunk_text:
                        yield chunk_text
        except TimeoutError as exc:
            logger.warning("Gemini API request timed out for model=%s", model)
            raise GeminiAPIError(
                error_code="GEMINI_TIMEOUT",
                message="Gemini API request timed out.",
            ) from exc
        except genai_errors.APIError as exc:
            logger.warning("Gemini APIError (code=%s)", getattr(exc, "code", None))
            raise _classify_api_error(exc) from exc
        except (OSError, TimeoutError, ConnectionError) as exc:
            logger.warning("Network error communicating with Gemini API: %s", type(exc).__name__)
            raise GeminiAPIError(
                error_code="GEMINI_NETWORK_ERROR",
                message="Network error while communicating with Gemini API.",
            ) from exc

    @staticmethod
    def parse_and_validate(raw_text: str) -> InsightResponse:
        """Parse accumulated JSON text and strictly validate against InsightResponse."""
        cleaned = _strip_code_fences(raw_text)
        parsed = json.loads(cleaned)
        return InsightResponse.model_validate(parsed)

    @staticmethod
    def build_initial_prompt(text: str) -> str:
        """Build the initial analysis prompt for the selected text."""
        return f"Analyze the following text and return the structured JSON insight:\n\n{text}"

    @staticmethod
    def build_retry_prompt(
        original_text: str,
        invalid_output: str,
        validation_error: str,
    ) -> str:
        """Build a corrective prompt containing the invalid output and exact validation error."""
        return (
            "Your previous JSON response failed schema validation.\n\n"
            f"Validation Error:\n{validation_error}\n\n"
            f"Previous Invalid Output:\n{invalid_output}\n\n"
            "Fix the JSON so it strictly matches the required schema with no extra fields, "
            "and analyze the original text below:\n\n"
            f"{original_text}"
        )

    async def stream_insights(
        self,
        text: str,
        model: str | None = None,
    ) -> AsyncIterator[dict[str, Any]]:
        """Run streaming generation, validate JSON, and perform at most 1 corrective retry."""
        target_model = model or self.default_model
        yield {
            "event": "status",
            "data": {"message": f"Streaming insights using {target_model}...", "attempt": 1},
        }

        # --- Attempt 1 ---
        attempt_1_chunks: list[str] = []
        try:
            async for chunk_text in self._stream_raw_attempt(
                model=target_model,
                contents=self.build_initial_prompt(text),
            ):
                attempt_1_chunks.append(chunk_text)
                yield {"event": "chunk", "data": {"text": chunk_text, "attempt": 1}}
        except GeminiAPIError as exc:
            err_payload = ErrorResponse(
                error_code=exc.error_code,
                message=exc.message,
                retried=False,
            )
            yield {"event": "error", "data": err_payload.model_dump()}
            yield {"event": "done", "data": {"ok": False}}
            return

        attempt_1_text = "".join(attempt_1_chunks)
        try:
            validated = self.parse_and_validate(attempt_1_text)
            yield {"event": "result", "data": validated.model_dump()}
            yield {"event": "done", "data": {"ok": True}}
            return
        except (json.JSONDecodeError, ValidationError) as first_err:
            validation_error_str = str(first_err)
            logger.info("Attempt 1 failed validation; performing single corrective retry.")

        # --- Attempt 2 (Exactly One Corrective Retry) ---
        yield {
            "event": "status",
            "data": {
                "message": "Schema validation failed. Retrying once with validation feedback...",
                "attempt": 2,
            },
        }

        retry_prompt = self.build_retry_prompt(
            original_text=text,
            invalid_output=attempt_1_text,
            validation_error=validation_error_str,
        )

        attempt_2_chunks: list[str] = []
        try:
            async for chunk_text in self._stream_raw_attempt(
                model=target_model,
                contents=retry_prompt,
            ):
                attempt_2_chunks.append(chunk_text)
                yield {"event": "chunk", "data": {"text": chunk_text, "attempt": 2}}
        except GeminiAPIError as exc:
            err_payload = ErrorResponse(
                error_code=exc.error_code,
                message=exc.message,
                retried=True,
            )
            yield {"event": "error", "data": err_payload.model_dump()}
            yield {"event": "done", "data": {"ok": False}}
            return

        attempt_2_text = "".join(attempt_2_chunks)
        try:
            validated = self.parse_and_validate(attempt_2_text)
            yield {"event": "result", "data": validated.model_dump()}
            yield {"event": "done", "data": {"ok": True}}
        except (json.JSONDecodeError, ValidationError) as second_err:
            logger.warning("Attempt 2 also failed validation: %s", type(second_err).__name__)
            err_payload = ErrorResponse(
                error_code="SCHEMA_VALIDATION_FAILED",
                message="Model output failed JSON schema validation after one corrective retry.",
                retried=True,
            )
            yield {"event": "error", "data": err_payload.model_dump()}
            yield {"event": "done", "data": {"ok": False}}

    async def run_insights_for_benchmark(
        self,
        *,
        text: str,
        model: str,
        thinking_level: types.ThinkingLevel | None = None,
    ) -> dict[str, Any]:
        """Execute streaming generation + validation + 1-retry and capture latency/usage."""
        t_start = time.perf_counter()
        ttft_ms: float | None = None
        total_input: int | None = None
        total_output: int | None = None
        total_thinking: int | None = None

        def _accumulate_usage(u: dict[str, int | None]) -> None:
            nonlocal total_input, total_output, total_thinking
            if u.get("input_tokens") is not None:
                total_input = (total_input or 0) + int(u["input_tokens"])  # type: ignore[arg-type]
            if u.get("output_tokens") is not None:
                total_output = (total_output or 0) + int(u["output_tokens"])  # type: ignore[arg-type]
            if u.get("thinking_tokens") is not None:
                total_thinking = (total_thinking or 0) + int(u["thinking_tokens"])  # type: ignore[arg-type]

        # --- Attempt 1 ---
        attempt_1_usage: dict[str, int | None] = {}
        attempt_1_chunks: list[str] = []
        try:
            async for chunk_text in self._stream_raw_attempt(
                model=model,
                contents=self.build_initial_prompt(text),
                thinking_level=thinking_level,
                usage_out=attempt_1_usage,
            ):
                if ttft_ms is None:
                    ttft_ms = (time.perf_counter() - t_start) * 1000.0
                attempt_1_chunks.append(chunk_text)
        except GeminiAPIError as exc:
            _accumulate_usage(attempt_1_usage)
            return {
                "schema_valid": False,
                "first_attempt_valid": False,
                "attempts": 1,
                "ttft_ms": round(ttft_ms, 2) if ttft_ms is not None else None,
                "total_latency_ms": round((time.perf_counter() - t_start) * 1000.0, 2),
                "input_tokens": total_input,
                "output_tokens": total_output,
                "thinking_tokens": total_thinking,
                "output": None,
                "error_code": exc.error_code,
                "error_message": exc.message,
            }

        _accumulate_usage(attempt_1_usage)
        attempt_1_text = "".join(attempt_1_chunks)
        try:
            validated = self.parse_and_validate(attempt_1_text)
            return {
                "schema_valid": True,
                "first_attempt_valid": True,
                "attempts": 1,
                "ttft_ms": round(ttft_ms, 2) if ttft_ms is not None else None,
                "total_latency_ms": round((time.perf_counter() - t_start) * 1000.0, 2),
                "input_tokens": total_input,
                "output_tokens": total_output,
                "thinking_tokens": total_thinking,
                "output": validated,
                "error_code": None,
                "error_message": None,
            }
        except (json.JSONDecodeError, ValidationError) as first_err:
            validation_error_str = str(first_err)

        # --- Attempt 2 (Exactly One Corrective Retry) ---
        retry_prompt = self.build_retry_prompt(
            original_text=text,
            invalid_output=attempt_1_text,
            validation_error=validation_error_str,
        )
        attempt_2_usage: dict[str, int | None] = {}
        attempt_2_chunks: list[str] = []
        try:
            async for chunk_text in self._stream_raw_attempt(
                model=model,
                contents=retry_prompt,
                thinking_level=thinking_level,
                usage_out=attempt_2_usage,
            ):
                attempt_2_chunks.append(chunk_text)
        except GeminiAPIError as exc:
            _accumulate_usage(attempt_2_usage)
            return {
                "schema_valid": False,
                "first_attempt_valid": False,
                "attempts": 2,
                "ttft_ms": round(ttft_ms, 2) if ttft_ms is not None else None,
                "total_latency_ms": round((time.perf_counter() - t_start) * 1000.0, 2),
                "input_tokens": total_input,
                "output_tokens": total_output,
                "thinking_tokens": total_thinking,
                "output": None,
                "error_code": exc.error_code,
                "error_message": exc.message,
            }

        _accumulate_usage(attempt_2_usage)
        attempt_2_text = "".join(attempt_2_chunks)
        try:
            validated = self.parse_and_validate(attempt_2_text)
            return {
                "schema_valid": True,
                "first_attempt_valid": False,
                "attempts": 2,
                "ttft_ms": round(ttft_ms, 2) if ttft_ms is not None else None,
                "total_latency_ms": round((time.perf_counter() - t_start) * 1000.0, 2),
                "input_tokens": total_input,
                "output_tokens": total_output,
                "thinking_tokens": total_thinking,
                "output": validated,
                "error_code": None,
                "error_message": None,
            }
        except (json.JSONDecodeError, ValidationError):
            return {
                "schema_valid": False,
                "first_attempt_valid": False,
                "attempts": 2,
                "ttft_ms": round(ttft_ms, 2) if ttft_ms is not None else None,
                "total_latency_ms": round((time.perf_counter() - t_start) * 1000.0, 2),
                "input_tokens": total_input,
                "output_tokens": total_output,
                "thinking_tokens": total_thinking,
                "output": None,
                "error_code": "SCHEMA_VALIDATION_FAILED",
                "error_message": "Model output failed JSON schema validation after one corrective retry.",
            }
