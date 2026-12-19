# AI-Powered Cloud Cost Optimizer (LLM-Driven)

A modular, CLI-driven FinOps tool built in Python that converts a plain-English project description into a structured cloud architecture profile, realistic budget-aware synthetic monthly billing, deterministic cost variance analysis, multi-cloud & open-source optimization recommendations, and a self-contained interactive HTML report.

---

## Key Features

- **LLM-Driven Profile Extraction (`Step 1`):** Converts free-form plain-English requirements into `project_profile.json` (project name, normalized monthly INR budget with `user_provided` / `llm_estimated` tracking, third-person intent summary, normalized `tech_stack`, `non_functional_requirements`, `scale_assumptions`, and 5-layer `cloud_components`), with an interactive assumption-clarification loop.
- **Budget-Aware Synthetic Billing (`Step 2`):** Generates `mock_billing.json` containing `12–20` provider-consistent monthly billing records across all five cloud categories (`compute`, `database`, `storage`, `networking`, `monitoring`) covering AWS, Azure, GCP, or cloud-agnostic topologies.
- **Deterministic Cost Analysis & Multi-Cloud Recommendations (`Step 3`):**
  - Calculates exact total monthly spend, budget variance, per-service totals, high-cost service flags (`>= 20%` of spend), and overlapping-service-capped savings targets in Python.
  - Generates `6–10` actionable recommendations (`cost_optimization_report.json`) spanning AWS, Azure, GCP, Open Source, and Free Tier alternatives with effort, risk, and step-by-step plans.
- **Prompt Retry & Strict Schema Validation:** Automatically validates every LLM JSON output against strict typed dataclasses and retries once with explicit schema error feedback if an LLM response violates structure or bounds.
- **Interactive HTML Report Export (`Option 4`):** Generates a standalone, offline-ready `cost_optimization_report.html` dashboard featuring KPI cards, SVG category spend donut chart, service breakdown bars, provider-filterable recommendation cards, and the full billing ledger.
- **Multi-Project Workspaces & Checkpoint Resume:** Each new project profile automatically saves into its own timestamped folder under `data/<project-slug>_<YYYYMMDD-HHMMSS>/`. On startup, the CLI lists any incomplete projects so you can pick a letter shortcut (`a`, `b`, …) to resume from its exact checkpoint, run `--menu` for classic prompt mode, or start a new project seamlessly.

---

## Project Structure

```text
opentext-intern-project/
├── cost_optimizer.py                 # CLI entrypoint (`--menu` optional flag)
├── requirements.txt                  # Runtime & test dependencies
├── .env.example                      # Sample environment configuration
├── samples/                          # Tracked example workflow artifacts
│   ├── project_description.txt
│   ├── project_profile.json
│   ├── mock_billing.json
│   ├── cost_optimization_report.json
│   └── cost_optimization_report.html
├── src/
│   ├── core/
│   │   ├── config.py                 # `.env` settings & `data/` artifact paths
│   │   ├── exceptions.py             # Domain exception hierarchy
│   │   ├── llm_client.py             # OpenAI-compatible HTTP client & retry wrapper
│   │   ├── models.py                 # Validated dataclasses & schema checks
│   │   └── storage.py                # Multi-project workspace discovery & JSON I/O
│   ├── pipeline/
│   │   ├── prompts.py                # LLM prompts for Stages 1, 2, and 3
│   │   ├── profile_extractor.py      # Stage 1: project profile extraction
│   │   ├── billing_generator.py      # Stage 2: synthetic billing generation
│   │   ├── cost_analyzer.py          # Stage 3a: deterministic math & variance
│   │   ├── recommender.py            # Stage 3b: multi-cloud recommendations
│   │   └── report_exporter.py        # Stage 4: self-contained HTML report export
│   └── cli/
│       └── menu.py                   # Interactive CLI & checkpoint orchestration
└── tests/
    ├── test_profile_extractor.py
    ├── test_billing_generator.py
    ├── test_cost_analysis.py
    ├── test_report_exporter.py
    └── test_cli.py
```

---

## Prerequisites & Setup

- **Python:** `3.10+`
- **LLM API Key:** Works with any OpenAI-compatible `/chat/completions` endpoint (Groq, Google AI Studio Gemini, Hugging Face Inference Providers, OpenRouter, etc.).

1. **Create and activate a virtual environment**

   On Windows (PowerShell):
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   ```

   On macOS / Linux:
   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   pip install -r requirements.txt
   ```

2. **Configure `.env`**

   Copy `.env.example` to `.env` and fill in your credentials:
   ```env
   LLM_BASE_URL=https://api.groq.com/openai/v1
   LLM_API_KEY=your_api_key_here
   LLM_MODEL=openai/gpt-oss-20b
   LLM_REASONING_EFFORT=low
   LLM_TIMEOUT_SECONDS=20
   LLM_TEMPERATURE=0.1
   DATA_DIR=data
   ```

---

## How to Run

### Default Mode (Menu + Continuous Flow + Checkpoint Resume)
```bash
python cost_optimizer.py
```
At startup you can:
- Type a project description directly (submit with `END` on a new line or double Enter) to create a new `data/<project-slug>_<timestamp>/` workspace and step sequentially through **Step 1 -> Step 2 -> Step 3 -> HTML Export**. Between steps, press `Enter` (or any key) to advance, or type **`m`** at any time to open a context-aware menu tailored to your current stage.
- Pick any listed **Incomplete Project** by its shortcut letter (`a`, `b`, …) to resume sequentially from its saved checkpoint.
- Choose any startup option (`1–5`):
  1. `Enter new project description.`
  2. `Run Complete Cost Analysis.`
  3. `View Recommendations.`
  4. `Export Report.` *(writes `cost_optimization_report.html` inside the project's folder)*
  5. `Exit.`

### Classic Numbered Menu Mode
```bash
python cost_optimizer.py --menu
```

---

## Sample Workflow & Artifacts

A complete reference run (Food Delivery App, ₹50,000/month budget) is stored in [`samples/`](samples/):
- [`samples/project_description.txt`](samples/project_description.txt) — Raw user project prompt
- [`samples/project_profile.json`](samples/project_profile.json) — Extracted structured profile
- [`samples/mock_billing.json`](samples/mock_billing.json) — 12+ category-balanced monthly billing records
- [`samples/cost_optimization_report.json`](samples/cost_optimization_report.json) — Deterministic cost breakdown + multi-cloud recommendations
- [`samples/cost_optimization_report.html`](samples/cost_optimization_report.html) — Open in any browser to inspect the interactive FinOps dashboard

*(Active runs create timestamped folders inside `data/<project-slug>_<timestamp>/`, which is gitignored so the interactive workspaces stay separate from submitted sample files.)*

---

## Running Tests

Run the full unit test suite (all HTTP calls mocked via `requests.Session`):

```bash
pytest -v
```

---

## Tools Used

- **Python 3.12**, **`requests`**, **`python-dotenv`**, **`pytest`** — Core CLI runtime, HTTP integration, `.env` configuration, and unit testing.
- **Groq / OpenAI-Compatible Chat Completions API** (`openai/gpt-oss-20b`, configurable for Gemini / Hugging Face / OpenRouter) — LLM-powered profile extraction, synthetic billing generation, and multi-cloud cost optimization recommendations.
- **Groq API (`openai/gpt-oss-20b` via OpenAI-compatible `/chat/completions`)** —I used this instead of the Hugging Face Inference API since Hugging Face removed its free tier recently.
- **Antigravity AI Coding Assistant (Gemini Hydrogen Free Tier)** — Assisted interactively with modular architecture planning, prompt engineering refinements, HTML report templating, debugging, and unit test scaffolding.
