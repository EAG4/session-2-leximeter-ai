# LexiMeter AI — Chrome Extension with Streaming LLM Insights

LexiMeter AI extends the original LexiMeter Chrome extension with an AI-powered text analysis workflow. It combines a browser-based character and token counter with a local FastAPI service that streams structured insights from Google Gemini.

> **Session 2 project:** Streaming responses, schema-constrained JSON output, Pydantic validation, a single corrective retry for validation failures, and a two-model benchmark.

## Table of contents

- [What it does](#what-it-does)
- [Features](#features)
- [Architecture](#architecture)
- [AI response schema](#ai-response-schema)
- [How streaming, validation, and retry work](#how-streaming-validation-and-retry-work)
- [Technology stack](#technology-stack)
- [Getting started](#getting-started)
- [Load the Chrome extension](#load-the-chrome-extension)
- [Run the backend](#run-the-backend)
- [Use AI Insights](#use-ai-insights)
- [Run tests](#run-tests)
- [Model benchmark](#model-benchmark)
- [Illustrative JSON-validation scenario](#illustrative-json-validation-scenario)
- [Security and privacy notes](#security-and-privacy-notes)
- [Known limitations](#known-limitations)
- [Demo video](#demo-video)
- [Project structure](#project-structure)

## What it does

LexiMeter helps users understand the size and token cost of text while browsing. The original extension provides instant text metrics and model-oriented token estimates. The Session 2 addition lets a user submit selected or pasted text to an AI analysis service and receive a structured explanation in the extension popup.

The AI feature is optional. Core text and token counting continues to work when the local AI backend is stopped or unavailable.

## Features

### Core LexiMeter extension

- Character, word, and UTF-8 byte counting.
- Offline tokenization using bundled BPE tokenizers (`o200k_base`, `cl100k_base`, and `p50k_base`).
- Token estimates for additional model families, including Gemini and Claude, plus a custom ratio option.
- Works with text selected on webpages and text entered in supported form fields.
- Floating selection HUD, browser context-menu action, and keyboard shortcut (`Alt+Shift+L`).

### Session 2 AI Insights

- AI analysis of selected or pasted text from the extension popup.
- Streaming response display using Server-Sent Events (SSE).
- Structured JSON output with a defined Pydantic schema.
- Local validation of the completed model response.
- One corrective retry when the returned JSON cannot be parsed or fails schema validation.
- Separate handling for API/network errors; these are not treated as JSON validation failures.
- Backend Online/Offline indicator.
- The original token-counting experience remains usable without the backend.

## Architecture

```text
Chrome browser
  └── LexiMeter extension (Manifest V3)
        ├── Content script / background service worker
        │     └── Selection HUD, context menu, token counting
        └── Popup UI
              ├── Character / word / byte / token metrics
              └── AI Insights
                    │ HTTP + SSE
                    ▼
             Local FastAPI backend
                    ├── Gemini client and streaming
                    ├── JSON parsing
                    ├── Pydantic schema validation
                    └── One corrective retry for validation failures
                              │
                              ▼
                       Google Gemini API
```

The backend is designed for local development and binds to `127.0.0.1:8000`. The extension calls the local service; the Gemini API key remains on the backend and is not included in extension JavaScript.

## AI response schema

Each successful AI analysis returns a JSON object with the following fields:

| Field | Description |
|---|---|
| `language` | Primary language or programming language detected in the input. |
| `content_type` | Content category, such as a technical explanation, article, email, or code. |
| `summary` | Concise summary of the supplied text. |
| `key_points` | List of the main takeaways. |
| `key_terms` | List of `{ "term", "explanation" }` objects. |
| `token_efficiency_tip` | Actionable tip related to token usage. |

The Pydantic models reject unexpected fields and enforce required, non-empty values where defined. Schema validation checks the response structure; it does **not** independently guarantee that every statement in the generated summary is factually correct.

## How streaming, validation, and retry work

1. The popup sends the input text to `POST /api/insights/stream`.
2. FastAPI opens a Gemini streaming request and forwards progress/content as SSE events.
3. The backend accumulates the response. It waits until generation has completed before parsing and validating the full JSON document.
4. The completed response is parsed and validated against the Pydantic response schema.
5. If JSON parsing or schema validation fails, the backend makes **one corrective retry**, passing the validation error back to the model.
6. A valid response is sent as the final result and rendered in the AI Insights card.
7. API, network, authentication, or service-availability errors are reported separately. They do not trigger the schema-correction retry.

The SSE flow uses event types including `status`, `chunk`, `result`, `error`, and `done`. Provisional streamed text is not treated as a validated result.

## Technology stack

- **Browser:** Chrome Extension, Manifest V3, JavaScript, HTML, CSS.
- **Backend:** Python, FastAPI, Uvicorn.
- **Validation/configuration:** Pydantic, pydantic-settings, python-dotenv.
- **Model integration:** Google GenAI Python SDK (`google-genai`).
- **Streaming/HTTP:** Server-Sent Events (SSE), HTTPX.
- **Testing:** pytest.
- **Models evaluated:** `gemini-3.5-flash-lite` and `gemini-3.8-flash`.

## Getting started

### Prerequisites

- Google Chrome.
- Python with support for the dependencies in `backend/requirements.txt` (the project was developed and tested in Python 3.14.11).
- A Google Gemini API key from Google AI Studio for the AI Insights feature.

### 1. Get the project

```bash
git clone https://github.com/EAG4/session-2-leximeter-ai.git
cd session-2-leximeter-ai
```

### 2. Create a Python environment and install dependencies

macOS / Linux:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r backend/requirements.txt
```

Windows PowerShell:

```powershell
py -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r backend/requirements.txt
```

### 3. Configure the backend

Create the local environment file:

```bash
cp backend/.env.example backend/.env
```

Edit `backend/.env` and set your own key:

```ini
GEMINI_API_KEY=YOUR_GEMINI_API_KEY
DEFAULT_GEMINI_MODEL=gemini-3.5-flash-lite
HOST=127.0.0.1
PORT=8000
ALLOWED_ORIGINS=http://127.0.0.1:8000,http://localhost:8000,chrome-extension://YOUR_CHROME_EXTENSION_ID
LOG_LEVEL=INFO
```

Load the unpacked extension first to obtain its Chrome extension ID, then replace `YOUR_CHROME_EXTENSION_ID` with that exact ID. Keep the origin list comma-separated, with no quotes or wildcard. The `backend/.env` file is ignored by Git; **never commit or share it**.

## Load the Chrome extension

1. Open `chrome://extensions` in Chrome.
2. Enable **Developer mode**.
3. Select **Load unpacked**.
4. Choose the project folder containing `manifest.json`.
5. Copy the extension ID shown on the extension card.
6. Add `chrome-extension://YOUR_CHROME_EXTENSION_ID` to `ALLOWED_ORIGINS` in `backend/.env` as shown above.
7. Restart the backend after changing `.env`.

The extension requires the local host permission for `http://127.0.0.1:8000/*` to communicate with the development backend.

## Run the backend

From the project root:

```bash
cd backend
python -m uvicorn main:app --host 127.0.0.1 --port 8000 --reload
```

Keep this terminal running while using AI Insights. Check the health endpoint in a browser:

```text
http://127.0.0.1:8000/health
```

A healthy backend returns:

```json
{"status":"ok"}
```

The main endpoints are:

| Method | Endpoint | Purpose |
|---|---|---|
| `GET` | `/health` | Backend health check. |
| `POST` | `/api/insights/stream` | Stream AI analysis and return the validated structured result. |
| `POST` | `/api/benchmark` | Run the configured model benchmark and save JSON/Markdown reports. |

## Use AI Insights

1. Start the FastAPI backend.
2. Open the LexiMeter extension popup.
3. Select or enter text for analysis in the popup.
4. Click **Analyse with AI**.
5. Watch the provisional streamed response, if displayed.
6. Once validation succeeds, review the structured AI Insights card.

The backend indicator should show **Online** when the popup can reach the local health endpoint. When the backend is stopped, AI Insights is unavailable, but the core counting functions continue to work.

## Run tests

From the project root:

```bash
cd backend
python -m pytest -q
```

The backend test suite covers streaming/validation and benchmark behaviour. During implementation, the backend suite completed with **7 passing tests**. The extension integration was also manually smoke-tested for backend connectivity, successful Gemini analysis, and core counting while the backend was offline.

## Model benchmark

### Method

The benchmark compared two configured Gemini models using the same structured-output task and three fixed inputs:

1. English technical text about LLMs and tokenization.
2. A Hindi paragraph about tokenization and language differences.
3. A Python snippet for filtering even numbers.

The backend recorded schema validity, first-attempt validity, API errors, attempts, time to first token (TTFT), total latency, token usage, and cost estimates where available. Manual semantic task-success review was left pending in the generated reports; therefore the figures below should be read as **API and schema measurements**, not as a complete evaluation of factual quality.

### Recorded results — run `20261227_111140`

| Metric | Gemini 3.5 Flash Lite | Gemini 3.8 Flash |
|---|---:|---:|
| Test cases | 3 | 3 |
| Successful API responses | 3/3 | 0/3 |
| Schema-valid outputs | 3/3 | 0 available |
| First-attempt schema-valid outputs | 3/3 | 0 available |
| API errors | 0 | 3 |
| Average TTFT | 959.30 ms | Unavailable |
| Average total latency | 1,531.46 ms | 5,050.30 ms to API failure |
| Total input tokens | 704 | Unavailable |
| Total output tokens | 681 | Unavailable |
| Estimated standard-tier cost | $0.001914 | Unavailable |
| Actual free-tier cost during run | $0.00 | $0.00 |

**Interpretation:** Gemini 3.5 Flash Lite returned valid, schema-compliant output on all three test cases, without needing a corrective retry. Gemini 3.8 Flash encountered API errors (`GEMINI_API_ERROR`; HTTP 503 was observed during these failed requests), so it did not return JSON that could be evaluated for schema compliance. Those API errors must not be described as JSON validation failures. This benchmark run therefore does **not** establish that one model is better than the other at JSON compliance.

The standard-tier cost is an estimate using the pricing reference captured by the benchmark on 2026-12-27. Both models were run while the free tier was active, so the recorded actual free-tier cost was $0.00. Pricing and provider quotas can change.

### Detailed benchmark artifacts

The repository retains the timestamped JSON and Markdown reports for both recorded runs:

- [`benchmark_20261227_111140.md`](backend/results/benchmark_20261227_111140.md) · [`benchmark_20261227_111140.json`](backend/results/benchmark_20261227_111140.json) — later run used for the summary above.
- [`benchmark_20261227_110823.md`](backend/results/benchmark_20261227_110823.md) · [`benchmark_20261227_110823.json`](backend/results/benchmark_20261227_110823.json) — earlier recorded run.

## Illustrative JSON-validation scenario

The following table is a **hypothetical teaching example, not an observed benchmark result from this project**. It illustrates the kind of behaviour a model comparison might reveal when a smaller model struggles with a strict JSON schema and a more capable model follows it successfully.

| Illustrative metric | Smaller model (hypothetical) | Larger model (hypothetical) |
|---|---:|---:|
| Test cases | 3 | 3 |
| First-attempt JSON validation | 2/3 | 3/3 |
| Validation failures | 1 | 0 |
| Corrective retries required | 1 | 0 |

The lesson is that applications should validate structured model output rather than assume it is correct, and should have a controlled recovery path for malformed or schema-invalid responses. A real comparison requires successful API responses from both models under the same prompt, schema, and test conditions.

## Security and privacy notes

- Store the Gemini API key only in `backend/.env`.
- Do not place API keys in `popup.js`, `background.js`, `content.js`, or any other extension-side file.
- Do not commit `.env` files. `.gitignore` excludes `backend/.env` and other local environment files.
- The local backend binds to `127.0.0.1`, not `0.0.0.0`.
- CORS should use the exact Chrome extension origin; do not use a wildcard for this local setup.
- Text submitted for AI analysis is sent from the local backend to the Google Gemini API. Do not submit confidential or sensitive material unless permitted by your organization's policies and the provider's terms.

## Known limitations

- AI Insights requires the local FastAPI backend to be running; the core LexiMeter counting features do not.
- Gemini API availability, rate limits, latency, and model access can vary. A successful local health check does not guarantee that a model request will succeed.
- The benchmark contains only three test cases and is too small to support broad model-quality conclusions.
- The benchmark's manual semantic task-success assessment was pending; schema validity alone is not a measure of factual correctness.
- The illustrative comparison above is hypothetical and must not be interpreted as measured performance.

## Demo video

**Session 2 demonstration:** [Add the published YouTube video link here]

The demonstration should show the extension's core text/token metrics, an AI analysis with streaming, the validated JSON result, and the core counting functionality continuing to work when the backend is offline.

## Project structure

```text
LeximeterAI/
├── backend/
│   ├── services/
│   │   ├── benchmark.py
│   │   └── gemini_client.py
│   ├── tests/
│   │   ├── test_benchmark.py
│   │   └── test_insights_stream.py
│   ├── results/              # Timestamped JSON and Markdown benchmark reports
│   ├── .env.example          # Safe configuration template
│   ├── config.py
│   ├── main.py               # FastAPI application and endpoints
│   ├── schemas.py            # Pydantic request/response models
│   └── requirements.txt
├── icons/
├── background.js
├── content.js
├── manifest.json
├── popup.css
├── popup.html
├── popup.js
├── tokenizer-bundle.js
└── README.md
```

---

Built as the Session 2 project for the EAG4 School of AI assignment.
