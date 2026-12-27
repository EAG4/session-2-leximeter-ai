"""Fixed-case sequential benchmarking service for comparing Gemini models."""

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from google.genai import types

from config import ModelPricingRate, Settings
from schemas import (
    BenchmarkCaseResult,
    BenchmarkModelAggregate,
    BenchmarkResponse,
)
from services.gemini_client import GeminiInsightsService

DEFAULT_RESULTS_DIR = Path(__file__).resolve().parents[1] / "results"


@dataclass(frozen=True)
class BenchmarkCaseDefinition:
    """Immutable definition of a fixed synthetic benchmark test case."""

    case_id: str
    title: str
    input_text: str
    rubric: str


FIXED_BENCHMARK_CASES: tuple[BenchmarkCaseDefinition, ...] = (
    BenchmarkCaseDefinition(
        case_id="case_1_english_llm",
        title="English Technical Explanation (LLMs & Tokenization)",
        input_text=(
            "Large Language Models (LLMs) do not read raw characters or whole words directly. "
            "Instead, they split text into subword units called tokens using algorithms such as "
            "Byte Pair Encoding (BPE). Common words may map to a single token, while rare words, "
            "URLs, or punctuation are split into multiple tokens. Because model context windows "
            "and API billing are measured in tokens, concise wording directly lowers latency and cost."
        ),
        rubric=(
            "Pass if language is English, content_type reflects technical explanation, summary "
            "accurately describes LLM subword tokenization, key_points cover BPE/splitting and "
            "context/cost impact, key_terms accurately define relevant concepts, and "
            "token_efficiency_tip is actionable."
        ),
    ),
    BenchmarkCaseDefinition(
        case_id="case_2_hindi_tokenization",
        title="Hindi Paragraph (Tokenization & Language Differences)",
        input_text=(
            "टोकनाइज़ेशन एक ऐसी प्रक्रिया है जिसमें किसी भी पाठ को छोटे-छोटे हिस्सों में बांटा जाता है, "
            "जिन्हें टोकन कहा जाता है। भाषा के आधार पर टोकन की संख्या बदल सकती है। उदाहरण के लिए, "
            "अंग्रेजी की तुलना में हिंदी या अन्य भारतीय भाषाओं के एक ही वाक्य को अक्सर अधिक टोकन की "
            "आवश्यकता होती है, क्योंकि देवनागरी लिपि के अक्षर और मात्राएं कई उप-शब्द टुकड़ों में बंट जाते हैं।"
        ),
        rubric=(
            "Pass if language is Hindi, summary accurately explains that tokenization splits text "
            "and Hindi often requires more tokens than English due to Devanagari characters/matras, "
            "key_points capture language-dependent token counts, key_terms explain relevant terms "
            "accurately, and token_efficiency_tip is relevant."
        ),
    ),
    BenchmarkCaseDefinition(
        case_id="case_3_python_even_filter",
        title="Python Code Snippet (Filter Even Numbers)",
        input_text=(
            "def filter_even_numbers(numbers: list[int]) -> list[int]:\n"
            '    """Return only even integers from the input list."""\n'
            "    return [n for n in numbers if n % 2 == 0]"
        ),
        rubric=(
            "Pass if language is Python (or Python code), content_type reflects code, summary "
            "accurately explains filtering even integers from a list, key_points mention list "
            "comprehension and modulo check (n % 2 == 0), key_terms explain relevant Python concepts, "
            "and token_efficiency_tip is sensible for code prompts."
        ),
    ),
)

# Low thinking setting documented per model for fair, low-latency comparison.
MODEL_THINKING_SETTINGS: dict[str, tuple[types.ThinkingLevel, str]] = {
    "gemini-3.5-flash-lite": (types.ThinkingLevel.LOW, "thinking_level=LOW"),
    "gemini-3.8-flash": (types.ThinkingLevel.LOW, "thinking_level=LOW"),
}


def compute_standard_tier_cost_usd(
    *,
    input_tokens: int | None,
    output_tokens: int | None,
    pricing_rate: ModelPricingRate | None,
) -> float | None:
    """Compute estimated standard-tier USD cost from actual token counts, or None if unavailable."""
    if input_tokens is None or output_tokens is None or pricing_rate is None:
        return None
    cost = (input_tokens / 1_000_000.0) * pricing_rate.input_per_million_usd + (
        output_tokens / 1_000_000.0
    ) * pricing_rate.output_per_million_usd
    return round(cost, 8)


def _mean_or_none(values: list[float | None]) -> float | None:
    valid = [v for v in values if v is not None]
    return round(sum(valid) / len(valid), 2) if valid else None


def _sum_or_none(values: list[int | None]) -> int | None:
    valid = [v for v in values if v is not None]
    return sum(valid) if len(valid) == len(values) and valid else (sum(valid) if valid else None)


def _sum_float_or_none(values: list[float | None]) -> float | None:
    valid = [v for v in values if v is not None]
    return round(sum(valid), 8) if valid else None


class BenchmarkService:
    """Runs the fixed 3-case benchmark sequentially across configured Gemini models."""

    def __init__(
        self,
        *,
        gemini_service: GeminiInsightsService,
        settings: Settings,
        results_dir: Path = DEFAULT_RESULTS_DIR,
    ) -> None:
        self._gemini = gemini_service
        self._settings = settings
        self._results_dir = results_dir

    async def run_benchmark(self) -> BenchmarkResponse:
        """Execute all fixed test cases sequentially for each model and save JSON + Markdown."""
        now_utc = datetime.now(timezone.utc)
        run_id = now_utc.strftime("%Y%m%d_%H%M%S")
        timestamp_utc = now_utc.isoformat()

        models = list(self._settings.benchmark_models)
        case_results: list[BenchmarkCaseResult] = []
        aggregates: list[BenchmarkModelAggregate] = []

        for model_id in models:
            thinking_level, thinking_label = MODEL_THINKING_SETTINGS.get(
                model_id,
                (types.ThinkingLevel.LOW, "thinking_level=LOW"),
            )
            pricing_rate = self._settings.model_pricing.get(model_id)
            model_cases: list[BenchmarkCaseResult] = []

            for case_def in FIXED_BENCHMARK_CASES:
                raw = await self._gemini.run_insights_for_benchmark(
                    text=case_def.input_text,
                    model=model_id,
                    thinking_level=thinking_level,
                )

                est_cost = compute_standard_tier_cost_usd(
                    input_tokens=raw["input_tokens"],
                    output_tokens=raw["output_tokens"],
                    pricing_rate=pricing_rate,
                )
                actual_free_cost = (
                    0.0
                    if (self._settings.is_free_tier and raw["error_code"] is None)
                    else (0.0 if self._settings.is_free_tier else None)
                )

                case_res = BenchmarkCaseResult(
                    case_id=case_def.case_id,
                    title=case_def.title,
                    rubric=case_def.rubric,
                    model=model_id,
                    thinking_setting=thinking_label,
                    schema_valid=raw["schema_valid"],
                    first_attempt_valid=raw["first_attempt_valid"],
                    attempts=raw["attempts"],
                    ttft_ms=raw["ttft_ms"],
                    total_latency_ms=raw["total_latency_ms"],
                    input_tokens=raw["input_tokens"],
                    output_tokens=raw["output_tokens"],
                    thinking_tokens=raw["thinking_tokens"],
                    estimated_standard_tier_cost_usd=est_cost,
                    actual_free_tier_cost_usd=actual_free_cost,
                    task_success=None,  # Kept separate for manual rubric review.
                    error_code=raw["error_code"],
                    error_message=raw["error_message"],
                    output=raw["output"],
                )
                model_cases.append(case_res)
                case_results.append(case_res)

            agg = BenchmarkModelAggregate(
                model=model_id,
                thinking_setting=thinking_label,
                total_cases=len(model_cases),
                schema_pass_count=sum(1 for c in model_cases if c.schema_valid),
                first_attempt_pass_count=sum(1 for c in model_cases if c.first_attempt_valid),
                api_error_count=sum(
                    1
                    for c in model_cases
                    if c.error_code is not None and c.error_code != "SCHEMA_VALIDATION_FAILED"
                ),
                total_attempts=sum(c.attempts for c in model_cases),
                avg_ttft_ms=_mean_or_none([c.ttft_ms for c in model_cases]),
                avg_total_latency_ms=_mean_or_none([c.total_latency_ms for c in model_cases]),
                total_input_tokens=_sum_or_none([c.input_tokens for c in model_cases]),
                total_output_tokens=_sum_or_none([c.output_tokens for c in model_cases]),
                total_thinking_tokens=_sum_or_none([c.thinking_tokens for c in model_cases]),
                total_estimated_standard_tier_cost_usd=_sum_float_or_none(
                    [c.estimated_standard_tier_cost_usd for c in model_cases]
                ),
                total_actual_free_tier_cost_usd=(
                    0.0 if self._settings.is_free_tier else None
                ),
            )
            aggregates.append(agg)

        pricing_dict: dict[str, dict[str, float | str]] = {
            m: {
                "input_per_million_usd": rate.input_per_million_usd,
                "output_per_million_usd": rate.output_per_million_usd,
                "effective_note": rate.effective_note,
            }
            for m, rate in self._settings.model_pricing.items()
        }

        self._results_dir.mkdir(parents=True, exist_ok=True)
        json_path = self._results_dir / f"benchmark_{run_id}.json"
        md_path = self._results_dir / f"benchmark_{run_id}.md"

        response = BenchmarkResponse(
            run_id=run_id,
            timestamp_utc=timestamp_utc,
            pricing_snapshot_date=self._settings.pricing_snapshot_date,
            pricing_rates_per_million_usd=pricing_dict,
            is_free_tier=self._settings.is_free_tier,
            models=models,
            cases=case_results,
            aggregates=aggregates,
            json_report_path=str(json_path),
            markdown_report_path=str(md_path),
        )

        json_path.write_text(
            json.dumps(response.model_dump(), indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        md_path.write_text(self._render_markdown(response), encoding="utf-8")

        return response

    @staticmethod
    def _fmt_num(val: float | int | None, suffix: str = "") -> str:
        if val is None:
            return "unavailable"
        return f"{val}{suffix}"

    def _render_markdown(self, report: BenchmarkResponse) -> str:
        """Render a clean Markdown benchmark report with pricing, per-case, and aggregate tables."""
        lines: list[str] = [
            f"# LexiMeter AI Benchmark Report (`{report.run_id}`)",
            "",
            f"- **Timestamp (UTC):** {report.timestamp_utc}",
            f"- **Pricing Snapshot Date:** {report.pricing_snapshot_date}",
            f"- **Free Tier Active:** {report.is_free_tier}",
            "",
            "## Pricing Reference Rates (Standard-Tier Equivalent, USD / 1M tokens)",
            "",
            "| Model | Input ($/1M) | Output ($/1M) | Note |",
            "| :--- | ---: | ---: | :--- |",
        ]
        for model_id, rate in report.pricing_rates_per_million_usd.items():
            lines.append(
                f"| `{model_id}` | ${rate['input_per_million_usd']:.2f} | "
                f"${rate['output_per_million_usd']:.2f} | {rate['effective_note']} |"
            )

        lines.extend(
            [
                "",
                "## Aggregate Results",
                "",
                "| Model | Thinking | Schema Pass | 1st-Attempt Pass | API Errors | Attempts | Avg TTFT (ms) | Avg Latency (ms) | Input Tok | Output Tok (incl. Thinking) | Thinking Tok | Est. Std Cost (USD) | Actual Free-Tier Cost |",
                "| :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
            ]
        )
        for agg in report.aggregates:
            std_cost = (
                f"${agg.total_estimated_standard_tier_cost_usd:.6f}"
                if agg.total_estimated_standard_tier_cost_usd is not None
                else "unavailable"
            )
            free_cost = (
                f"${agg.total_actual_free_tier_cost_usd:.2f}"
                if agg.total_actual_free_tier_cost_usd is not None
                else "N/A"
            )
            lines.append(
                f"| `{agg.model}` | `{agg.thinking_setting}` | "
                f"{agg.schema_pass_count}/{agg.total_cases} | "
                f"{agg.first_attempt_pass_count}/{agg.total_cases} | "
                f"{agg.api_error_count} | {agg.total_attempts} | "
                f"{self._fmt_num(agg.avg_ttft_ms)} | {self._fmt_num(agg.avg_total_latency_ms)} | "
                f"{self._fmt_num(agg.total_input_tokens)} | {self._fmt_num(agg.total_output_tokens)} | "
                f"{self._fmt_num(agg.total_thinking_tokens)} | {std_cost} | {free_cost} |"
            )

        lines.extend(
            [
                "",
                "## Per-Case Results",
                "",
                "| Case | Model | Schema Valid | 1st Attempt | Attempts | TTFT (ms) | Total Latency (ms) | Input Tok | Output Tok | Thinking Tok | Est. Std Cost (USD) | Task Success (Manual) | Error |",
                "| :--- | :--- | :---: | :---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | :---: | :--- |",
            ]
        )
        for c in report.cases:
            std_cost = (
                f"${c.estimated_standard_tier_cost_usd:.6f}"
                if c.estimated_standard_tier_cost_usd is not None
                else "unavailable"
            )
            task_str = (
                "Pending manual review"
                if c.task_success is None
                else ("PASS" if c.task_success else "FAIL")
            )
            err_str = c.error_code or "—"
            lines.append(
                f"| `{c.case_id}` | `{c.model}` | {'PASS' if c.schema_valid else 'FAIL'} | "
                f"{'PASS' if c.first_attempt_valid else 'FAIL'} | {c.attempts} | "
                f"{self._fmt_num(c.ttft_ms)} | {self._fmt_num(c.total_latency_ms)} | "
                f"{self._fmt_num(c.input_tokens)} | {self._fmt_num(c.output_tokens)} | "
                f"{self._fmt_num(c.thinking_tokens)} | {std_cost} | {task_str} | {err_str} |"
            )

        lines.extend(["", "## Evaluation Rubrics", ""])
        for case_def in FIXED_BENCHMARK_CASES:
            lines.append(f"- **`{case_def.case_id}` ({case_def.title}):** {case_def.rubric}")

        return "\n".join(lines) + "\n"
