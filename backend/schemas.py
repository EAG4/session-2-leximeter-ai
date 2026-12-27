"""Pydantic schemas defining the API request, AI insight output, and error contracts."""

from pydantic import BaseModel, ConfigDict, Field


class HealthResponse(BaseModel):
    """Response returned by GET /health."""

    status: str = Field(default="ok", description="Service health status.")


class KeyTerm(BaseModel):
    """A single important term and its beginner-friendly explanation."""

    model_config = ConfigDict(extra="forbid")

    term: str = Field(..., min_length=1, description="Key term or concept found in the text.")
    explanation: str = Field(..., min_length=1, description="Clear, concise explanation of the term.")


class InsightRequest(BaseModel):
    """Incoming payload from the Chrome extension for AI analysis."""

    model_config = ConfigDict(extra="forbid")

    text: str = Field(
        ...,
        min_length=1,
        max_length=50000,
        description="Selected or pasted text to analyze.",
    )
    model: str | None = Field(
        default=None,
        min_length=1,
        description="Optional Gemini model override; defaults to DEFAULT_GEMINI_MODEL.",
    )


class InsightResponse(BaseModel):
    """Structured JSON schema that Gemini responses are validated against."""

    model_config = ConfigDict(extra="forbid")

    language: str = Field(
        ...,
        min_length=1,
        description="Primary language of the input text (e.g., English, Python).",
    )
    content_type: str = Field(
        ...,
        min_length=1,
        description="Category of content (e.g., technical_explanation, article, code, email).",
    )
    summary: str = Field(
        ...,
        min_length=1,
        description="Concise summary of the input text.",
    )
    key_points: list[str] = Field(
        ...,
        min_length=1,
        description="List of main takeaways from the text.",
    )
    key_terms: list[KeyTerm] = Field(
        ...,
        description="Important terms and their explanations.",
    )
    token_efficiency_tip: str = Field(
        ...,
        min_length=1,
        description="Actionable tip related to token usage.",
    )


class ErrorResponse(BaseModel):
    """Controlled error payload returned to the extension when processing fails."""

    model_config = ConfigDict(extra="forbid")

    error_code: str = Field(..., description="Machine-readable error identifier.")
    message: str = Field(..., description="Human-readable error description.")
    retried: bool = Field(default=False, description="Whether an automatic retry was attempted.")


class BenchmarkCaseResult(BaseModel):
    """Recorded measurements for a single model + test case benchmark execution."""

    case_id: str
    title: str
    rubric: str
    model: str
    thinking_setting: str
    schema_valid: bool
    first_attempt_valid: bool
    attempts: int
    ttft_ms: float | None = None
    total_latency_ms: float
    input_tokens: int | None = None
    output_tokens: int | None = None
    thinking_tokens: int | None = None
    estimated_standard_tier_cost_usd: float | None = None
    actual_free_tier_cost_usd: float | None = None
    task_success: bool | None = Field(
        default=None,
        description="Manual task-success assessment (separate from schema validity).",
    )
    error_code: str | None = None
    error_message: str | None = None
    output: InsightResponse | None = None


class BenchmarkModelAggregate(BaseModel):
    """Aggregate benchmark metrics for one model across all fixed test cases."""

    model: str
    thinking_setting: str
    total_cases: int
    schema_pass_count: int
    first_attempt_pass_count: int
    api_error_count: int
    total_attempts: int
    avg_ttft_ms: float | None = None
    avg_total_latency_ms: float | None = None
    total_input_tokens: int | None = None
    total_output_tokens: int | None = None
    total_thinking_tokens: int | None = None
    total_estimated_standard_tier_cost_usd: float | None = None
    total_actual_free_tier_cost_usd: float | None = None


class BenchmarkResponse(BaseModel):
    """Complete response returned by POST /api/benchmark and saved to backend/results/."""

    run_id: str
    timestamp_utc: str
    pricing_snapshot_date: str
    pricing_rates_per_million_usd: dict[str, dict[str, float | str]]
    is_free_tier: bool
    models: list[str]
    cases: list[BenchmarkCaseResult]
    aggregates: list[BenchmarkModelAggregate]
    json_report_path: str
    markdown_report_path: str
