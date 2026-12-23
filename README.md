# ARIA -- Automated Risk Intelligence Assistant

Underwriters read long submissions, look for similar past claims, then write up a decision. ARIA drafts that first pass: PDF in, explainable risk assessment out. Four FastAPI services extract entities, score the risk with XGBoost and SHAP, retrieve similar cases from FAISS, and have an LLM write the narrative.

It runs the way a production system should: every request is traced, SLOs have alerts, and it keeps giving useful answers when the LLM goes down. Everything runs locally for $0 with Ollama, or on Claude with one setting.

**Live demo (demo mode):** [aria-pi-blond.vercel.app](https://aria-pi-blond.vercel.app)

---

## Highlights

- **Survives LLM outages**: time budgets, retries, a circuit breaker and a template fallback. See [failure tests](#failure-tests) for before and after
- **Never invents a score**: if the risk model is unavailable, the API returns an error instead of a default
- **Traced end to end**: OpenTelemetry spans across all four services, including every LLM and tool call, with no applicant data in them
- **SLOs and alerts**: latency, errors, degraded answers and estimated cost, each with a [runbook](docs/runbook.md) entry
- **Live narrative evals**: 24 cases check that what the model writes matches the score and cites only real cases and amounts
- **Swappable LLM**: Claude with tool-use, or Ollama, behind one interface
- **Infrastructure as code**: API Gateway, Lambda, S3 and IAM in Terraform, applied to LocalStack in CI

---

## Screenshots

### Dashboard During an LLM Outage
The LLM was stopped for 100 seconds. The error rate stays at zero while the degraded share rises and falls.

![Grafana dashboard](docs/screenshots/grafana.png)

### One Submission, Traced Through Every Service
Taken with the 2 second stand-in LLM used for load tests.

![Jaeger trace](docs/screenshots/trace.png)

### Landing Page
![Landing Page](docs/screenshots/landing.png)

### Upload Dashboard
![Upload Dashboard](docs/screenshots/upload.png)

### Risk Analysis (Live Pipeline)
![Risk Analysis](docs/screenshots/analysis.png)

### Submission Evaluation Modal
![Evaluation Modal](docs/screenshots/eval-modal.png)

### Pipeline Evaluation (20 Cases)
![Pipeline Evaluation](docs/screenshots/eval-page.png)

---

## Table of Contents

- [Architecture](#architecture)
- [Quick Start](#quick-start)
- [Failure Tests](#failure-tests)
- [Pipeline Stages](#pipeline-stages)
- [Tech Stack](#tech-stack)
- [Project Structure](#project-structure)
- [Local Development](#local-development)
- [Running the Frontend](#running-the-frontend)
- [Training the Model](#training-the-model)
- [Evaluation Framework](#evaluation-framework)
- [API Reference](#api-reference)
- [Data Sources](#data-sources)
- [Configuration](#configuration)
- [Testing](#testing)
- [Limitations](#limitations)
- [License](#license)

---

## Architecture

```
                         +------------------+
                         |   React Frontend |
                         |  (Vite + Tailwind)|
                         +--------+---------+
                                  |
                    Upload PDF    |   View Results
                                  |
                    +-------------v--------------+
                    |    Ingestion Service :8000  |
                    |    PySpark + spaCy NER      |
                    +-------------+--------------+
                                  |
                          entity_summary
                                  |
                    +-------------v--------------+
                    |    LLM Orchestrator :8003   |
                    |    Claude / Ollama          |
                    +---+--------------------+---+
                        |                    |
              tool call |                    | tool call
                        |                    |
          +-------------v------+   +---------v-----------+
          | Prediction  :8001  |   |   RAG Search :8002  |
          | XGBoost + SHAP     |   |   FAISS + MiniLM    |
          +--------------------+   +---------------------+
```

Four FastAPI microservices orchestrated by Docker Compose:

| Service    | Port | Purpose                                  | Stack                          |
|------------|------|------------------------------------------|--------------------------------|
| ingestion  | 8000 | PDF text extraction and entity recognition | PySpark, spaCy (rule-based NER)    |
| prediction | 8001 | Risk tier classification and explainability | XGBoost, SHAP (28 features)    |
| rag        | 8002 | Similar case retrieval                   | FAISS IndexFlatIP, all-MiniLM-L6-v2 |
| llm        | 8003 | Orchestration and narrative generation   | Claude (tool-use) / Ollama     |

---

How requests flow, what each failure does and where telemetry goes: [docs/architecture.md](docs/architecture.md).

---

## Quick Start

You need Docker with about 6 GB of memory, and [Ollama](https://ollama.com/download).

```bash
ollama pull llama3.2:3b
```

```bash
git clone https://github.com/Tejasvaidya10/ARIA.git && cd ARIA && cp .env.example .env
```

```bash
docker compose up -d --build
```

The first run downloads a few GB of images and packages. With the base images and the model already on the machine, a clean clone went from build to first answer in about 2 minutes on an M4. Once `docker compose ps` shows the services as healthy, send the sample PDF through:

```bash
scripts/demo.sh
```

| What | Where |
|---|---|
| Dashboard | http://localhost:3000/d/aria-pipeline |
| Traces | http://localhost:16686 |
| Alerts | http://localhost:9090/alerts |

A fresh clone has no historical cases, because the index is built from data that isn't in the repo. Answers work but list no similar cases. To index the SEC filings that are included, follow [FAISS index](#faiss-index).

---

## Failure Tests

`make drill` breaks one part at a time for 90 seconds at one request per second. The table compares the code before the guardrails (commit `239de68`) with the code after. A valid answer is a 200 with a score and a complete narrative.

| Fault | Valid before | Valid after | p95 before | p95 after | First alert before | First alert after |
|---|---|---|---|---|---|---|
| LLM down | 0% | **100%**, marked degraded | 1.8 s | 0.4 s | 59 s | 44 s |
| LLM slow | 0% | **100%**, marked degraded | 30.7 s | 44.5 s | 68 s | 93 s |
| Malformed LLM output | 1% | **100%**, marked degraded | 2.1 s | 2.1 s | 52 s | 53 s |
| Retriever killed | 100%, but no cases and no warning | **100%**, marked degraded | 6.9 s | 3.1 s | none | 52 s |
| Risk model errors | 100%, but 96% with a made-up score | 1%, the rest a clear 503 | 5.9 s | 0.6 s | none | 53 s |
| Token use spikes | 100% | 100% | 2.5 s | 2.4 s | none | 53 s (cost) |

The risk model row is deliberate: an error is safer than a score nobody computed. After each repair, complete answers came back within 6 seconds, except for the slow LLM (15 s) and the retriever (43 s, most of it loading its embedding model).

A hanging LLM is still the worst case. Local models need a long time budget (45 seconds, up from 30), so requests wait it out until the circuit breaker opens, and the alert comes later than it did on the old code. With a hosted model, lower `LLM_REQUEST_BUDGET`.

The LLM in these tests is a stand-in that answers in 2 seconds, so the numbers show how ARIA handles failure, not how fast a model writes. The alert rules were added in this project, so "before" means the old code watched by the new rules. Raw results are in [reliability/results](reliability/results), and one outage is written up in the [postmortem](docs/postmortem-01.md).

### Normal speed and cost

On `llama3.2:3b` on a fanless Apple M4 with 16 GB, one user, a full answer takes about 20 seconds at the median. The slowest of 7 requests took 30 seconds, after the Mac had warmed up. That is a small sample, and nearly all of the time is the local model writing. [docs/slo.md](docs/slo.md) compares it with the original code.

Ollama costs nothing. The same tokens (about 900 in, 640 out) would cost about $0.012 per request at Claude Sonnet 4.6 list prices. That is an estimate, not a bill.

---

## Pipeline Stages

### Stage 1: Ingestion (NER)

- Accepts PDF uploads via multipart form data
- Extracts text using PyMuPDF (fitz)
- Runs spaCy with insurance-specific entity rules to identify:
  - `PERIL` (fire, flood, wind, earthquake, theft)
  - `MONEY` (dollar amounts)
  - `COVERAGE_TYPE` (general liability, umbrella, property)
  - `PROPERTY_TYPE` (warehouse, commercial, residential)
  - `VEHICLE`, `INJURY`, `POLICY_NUMBER`, `DATE`, `ORG`, `GPE`, `CARDINAL`
- Outputs an `entity_summary` dict used by all downstream stages

### Stage 2: Prediction (XGBoost + SHAP)

- Consumes the `entity_summary` and extracts 28 numerical features
- Runs an XGBoost classifier trained on severity-based risk tiers (LOW / MODERATE / HIGH / CRITICAL)
- Produces:
  - `risk_tier` -- ordinal classification
  - `risk_probability` -- probability of a severe claim
  - `predicted_claim_amount` -- dollar estimate
  - `key_risk_factors` -- top 5 SHAP values with direction (increases/decreases risk)
- Training and inference share one `extract_features()` function

### Stage 3: RAG (FAISS Vector Search)

- Encodes the entity summary into a 384-dim vector using `all-MiniLM-L6-v2`
- Searches a FAISS IndexFlatIP index containing 2,126 vectors:
  - Kaggle insurance claims (IDs 0-9999)
  - SEC EDGAR 10-K filings from 8 major insurers (IDs 10000+)
- Returns top-k similar cases with similarity scores
- Sub-50ms latency at current index size

### Stage 4: LLM Narrative (Claude / Ollama)

- The LLM service acts as an orchestrator using the tool-use pattern
- Calls prediction and RAG as tools, then synthesizes results into a narrative
- Produces a structured underwriter report with:
  - Risk assessment summary
  - Key concerns with supporting data
  - Mitigating factors
  - Historical comparison from similar cases
  - Recommendation (approve / conditional / deny)
- Provider protocol pattern: `AnthropicProvider` for production (Claude), `OllamaProvider` for local development

---

## Tech Stack

### Backend
- **Python 3.12** with FastAPI
- **PySpark** for distributed text processing
- **spaCy** with insurance entity rules on top of `en_core_web_sm`
- **XGBoost** for gradient-boosted risk classification
- **SHAP** for model explainability
- **FAISS** for approximate nearest-neighbor search
- **sentence-transformers** (all-MiniLM-L6-v2) for text embeddings
- **Anthropic SDK** (Claude) and **Ollama** for LLM inference
- **Docker Compose** for service orchestration

### Frontend
- **React 19** with Vite 8
- **Tailwind CSS 4** for styling
- **React Router 7** for client-side routing
- Deployed on **Vercel**

### Tooling
- **Ruff** for Python linting and formatting
- **pytest** for backend testing
- **OpenTelemetry, Jaeger, Prometheus, Grafana** for traces, metrics and alerts
- **k6** for load, **Terraform** and **LocalStack** for infrastructure
- **ESLint** for frontend linting
- **pre-commit hooks** for code quality

---

## Project Structure

```
ARIA/
|-- services/
|   |-- ingestion/        # PDF upload, text extraction, spaCy NER
|   |-- prediction/       # XGBoost risk tier + SHAP explanations
|   |-- rag/              # FAISS similarity search
|   |-- llm/              # LLM orchestrator (Claude / Ollama tool-use)
|   |-- shared/           # Common utilities
|
|-- frontend/
|   |-- app/              # React + Vite + Tailwind application
|   |   |-- src/
|   |   |   |-- components/   # UI components (dashboard, layout, shared, landing)
|   |   |   |-- pages/        # LandingPage, DashboardPage, EvalPage
|   |   |   |-- hooks/        # useDemoData
|   |   |   |-- lib/          # api.js (backend API client)
|   |   |   |-- data/         # Demo JSON fixtures
|   |   |-- public/           # Logo assets, favicon
|   |-- mockup/           # HTML/Tailwind design mockups
|   |-- assets/           # Brand assets
|
|-- scripts/
|   |-- train_xgboost.py      # Train model on Kaggle data
|   |-- build_case_index.py   # Build FAISS index from Kaggle claims
|   |-- download_edgar.py     # Download SEC EDGAR 10-K filings
|   |-- index_edgar.py        # Chunk + index EDGAR filings into FAISS
|   |-- eval_pipeline.py      # 20-case stratified evaluation
|   |-- check.sh              # Lint, types and all tests, side by side
|   |-- demo.sh               # Send the sample PDF through the running stack
|
|-- data/
|   |-- raw/              # insurance_claims.csv (Kaggle)
|   |-- edgar/            # SEC EDGAR 10-K text files
|   |-- faiss/            # FAISS index files (gitignored)
|   |-- eval/             # eval_report.json
|
|-- monitoring/           # Collector, Prometheus rules, Grafana dashboard
|-- reliability/          # Fault proxy, k6 load, failure drill, results
|-- evals/                # Narrative checks on a live local model
|-- infra/                # Terraform and the intake Lambda, on LocalStack
|-- docs/                 # Architecture, SLOs, runbook, postmortem
|-- models/               # Trained XGBoost model artifacts
|-- notebooks/            # Exploration notebooks
|-- docker-compose.yml    # Multi-service orchestration
|-- pyproject.toml        # Python project config (Ruff, mypy, pytest)
```

---

## Local Development

For running tests and scripts outside Docker. Needs Python 3.12 and Node 20 or newer.

```bash
python3.12 -m venv .venv && source .venv/bin/activate
```

```bash
for s in ingestion prediction rag llm; do pip install -r services/$s/requirements.txt; done; pip install pytest pytest-asyncio mypy ruff pre-commit && python -m spacy download en_core_web_sm
```

```bash
cd frontend/app && npm install
```

### Settings

`.env.example` lists every setting. The ones that matter most:

| Setting | Default | Meaning |
|---|---|---|
| `LLM_PROVIDER` | `ollama` | `anthropic` uses Claude and needs `LLM_ANTHROPIC_API_KEY` |
| `LLM_OLLAMA_MODEL` | `llama3.2:3b` | any model you have pulled |
| `LLM_REQUEST_BUDGET` | `45` | seconds one request may take in total |
| `LLM_MAX_OUTPUT_TOKENS` | `900` | caps the length and cost of a narrative |

---

## Running the Frontend

### Development

```bash
cd frontend/app
npm run dev
# Opens at http://localhost:5173
```

### Demo mode vs Live mode

- **Demo mode** -- Works without a backend. Four pre-loaded submissions (CRITICAL / HIGH / MODERATE / LOW risk) with static JSON data. Available on the Vercel deployment.
- **Live mode** -- Upload any PDF. Requires Docker services running on localhost. The frontend calls `POST /extract` (ingestion) and `POST /synthesize` (LLM orchestrator) to run the full pipeline.

### Deployment

The frontend is deployed on Vercel with the root directory set to `frontend/app`.

---

## Training the Model

### XGBoost risk classifier

```bash
# Train on Kaggle insurance claims data
python scripts/train_xgboost.py
```

- Uses `data/raw/insurance_claims.csv` as training data
- Target variable: `incident_severity` mapped to risk tiers (LOW / MODERATE / HIGH / CRITICAL)
- Extracts 28 features from entity summaries using `extract_features()`
- Outputs model artifacts to `models/`

### FAISS index

```bash
# Optional, needs the Kaggle file: build index from Kaggle claims
python scripts/build_case_index.py

# Download and index SEC EDGAR filings
python scripts/download_edgar.py
python scripts/index_edgar.py
```

- Kaggle cases indexed with IDs 0-9999
- EDGAR cases offset by 10000 to avoid ID collisions
- Final index: 2,126 vectors, 384 dimensions (all-MiniLM-L6-v2)

---

## Evaluation Framework

### Narratives

`make evals` sends 24 fixed submissions through the live pipeline on Ollama and checks each narrative: it has a recommendation, it states the same tier as the model, and every case number and dollar amount it cites exists in the input, the score or the retrieved cases.

On `llama3.2:3b`, 20 of 24 pass (83%). Every narrative had the right structure and stated the model's tier. The four failures were a miscopied case ID or a dollar amount that isn't in the evidence, which is what the check is for. Full reports are in [evals/reports](evals/reports).

To confirm the evals catch a bad prompt, the same 8 cases were run with [a deliberately weak one](evals/weak_prompt.txt): 0 of 8 passed, against 8 of 8 with the real prompt. CI runs those 8 cases when the LLM service or the evals change, and fails below 60%.

### Risk model

`scripts/eval_pipeline.py` runs 20 stratified claims (5 per severity tier, seed=42) through scoring and retrieval.

### Run evaluation

```bash
# Direct mode (no Docker needed)
python scripts/eval_pipeline.py

# Against running Docker services
python scripts/eval_pipeline.py --live

# Include LLM narrative + hallucination detection
python scripts/eval_pipeline.py --include-llm
```

### Checks per case

| Check             | What it validates                                              |
|-------------------|---------------------------------------------------------------|
| tier_match        | Predicted risk tier matches expected tier                      |
| tier_adjacent     | Predicted tier within 1 ordinal step of expected               |
| claim_reasonable  | Predicted claim > 0, ratio to actual between 0.05x-20x        |
| shap_grounded     | All SHAP factor names exist in valid feature list              |
| rag_has_results   | At least 1 FAISS result with similarity > 0                    |
| rag_type_match    | Retrieved case contains same incident type keyword             |
| consistency       | Re-running same case produces identical results                |

### Current results

The honest measure of the risk model is the 20% of claims it never saw in training:

| Metric (200 held-out claims) | Value |
|---|---|
| AUC, severe or not | 0.61 |
| Tier exact match | 31% |
| Tier within one step | 75% |

That is weak. The features describe a submission's wording more than the accident, and the model fits its training data far better than new claims. Treat its scores as a demonstration of the pipeline, not as underwriting advice.

The 20-case report behind the dashboard shows higher numbers (55% exact, 100% within one step), but 17 of those 20 claims were in the training data.

---

## Key Design Decisions

- **Severity-based ML target**: `incident_severity` mapped to ordinal risk tiers, not raw dollar amounts
- **No target leakage**: `CLAIM_STATUS` excluded from entity summaries to prevent data leakage
- **Provider protocol pattern**: Common interface for `AnthropicProvider` and `OllamaProvider`, switchable via env var
- **Tool-use orchestration**: LLM service calls prediction and RAG as tools rather than chaining HTTP calls
- **FAISS IndexFlatIP**: Inner-product similarity on normalized vectors, exact search at current scale
- **EDGAR ID offset**: Case IDs from EDGAR filings start at 10000 to avoid collisions with Kaggle case IDs
- **PySpark environment**: `PYSPARK_PYTHON` set to `sys.executable` before SparkSession creation

### Frontend submission evaluation

The dashboard includes an "Evaluate" button that runs 9 client-side quality checks on any submission (demo or live):

1. **SHAP Grounded** -- All risk factor names are valid model features
2. **RAG Retrieved** -- Similar cases found with meaningful similarity (> 50%)
3. **Narrative Generated** -- Underwriter narrative exceeds 50 characters
4. **Tier Referenced** -- Narrative mentions the predicted risk tier
5. **Factors Referenced** -- Narrative mentions at least one SHAP factor
6. **Tier-Probability Aligned** -- Risk tier falls within expected probability range
7. **Claim Positive** -- Predicted claim amount is greater than zero
8. **Model Confident** -- Model confidence exceeds 60% threshold
9. **No Hallucinations** -- Dollar amounts and percentages in narrative are traceable to source data

---

## API Reference

### Ingestion Service (port 8000)

**POST /extract**

Upload a PDF for entity extraction.

- Content-Type: `multipart/form-data`
- Body: `file` (PDF)
- Response:
```json
{
  "submission_id": "uuid",
  "filename": "document.pdf",
  "full_text": "extracted text...",
  "entity_summary": {
    "PERIL": ["fire", "flood"],
    "MONEY": ["$1,200,000"],
    "ORG": ["Acme Corp"]
  },
  "processing_time_ms": 142
}
```

### LLM Orchestrator (port 8003)

**POST /synthesize**

Run prediction + RAG + narrative generation.

- Content-Type: `application/json`
- Body:
```json
{
  "submission_id": "uuid",
  "entity_summary": { ... },
  "full_text": "extracted text..."
}
```
- Response:
```json
{
  "submission_id": "uuid",
  "risk_tier": "HIGH",
  "risk_probability": 0.7274,
  "predicted_claim_amount": 82991,
  "key_risk_factors": [
    { "name": "Highest monetary value", "shap_value": 0.921, "direction": "increases_risk" }
  ],
  "underwriter_narrative": "## Risk Assessment Summary\n...",
  "similar_cases": [
    { "policy_id": "PLY-2023-00847", "similarity_score": 0.92, "summary": "..." }
  ],
  "confidence_score": 0.657,
  "processing_time_ms": 2603,
  "degraded": false,
  "degraded_reasons": []
}
```

`degraded` is true when the narrative or the similar cases are missing, and `degraded_reasons` says which and why. If there is no risk score, the reply is a 503 with no score in it.

### Internal Services

- **POST /predict** (prediction:8001) -- Called by LLM orchestrator via tool-use
- **POST /search** (rag:8002) -- Called by LLM orchestrator via tool-use
- **GET /health** (all services) -- Health check endpoint

---

## Data Sources

- **Kaggle**: [Auto Insurance Claims Dataset](https://www.kaggle.com/datasets) at `data/raw/insurance_claims.csv`
- **SEC EDGAR**: 10-K annual filings from 6 major insurers:
  - AIG, Travelers, Allstate, Progressive, Hartford, Markel

---

## Configuration

### Python (pyproject.toml)

- Ruff linting with pycodestyle, pyflakes, isort, pyupgrade, bugbear
- Line length: 99
- mypy strict mode with Pydantic plugin
- pytest configured for `services/` and `tests/` directories

### Frontend

- Vite 8 with React plugin
- Tailwind CSS 4 with custom brand tokens
- Path aliases via `@/` prefix

### Design tokens

| Token          | Value     |
|----------------|-----------|
| Brand cyan     | `#00d4ff` |
| Brand blue     | `#1e3a8a` |
| Brand purple   | `#8b5cf6` |
| Risk LOW       | `#10b981` |
| Risk MODERATE  | `#f59e0b` |
| Risk HIGH      | `#f97316` |
| Risk CRITICAL  | `#ef4444` |
| Font primary   | Poppins   |
| Font mono      | Fira Code |

---

## Testing

```bash
# Activate venv
source .venv/bin/activate

# Lint, types and all tests, side by side
scripts/check.sh

# Run with verbose output
python -m pytest services/ -v

# Lint Python
ruff check .

# Lint frontend
cd frontend/app && npm run lint
```

Tests use `TestClient` (not `httpx.AsyncClient`) to ensure FastAPI lifespan events fire correctly.

---

## Limitations

- Tested on one machine, not with production traffic.
- The infrastructure was validated on LocalStack, not real AWS. That doesn't prove the IAM permissions or how AWS would behave.
- Costs are estimates from Claude Sonnet 4.6 list prices. Ollama itself costs nothing.
- A local 3B model's speed says nothing about how fast hosted Claude would be.
- The failure tests use a canned LLM reply so there is enough traffic to measure. They show how ARIA handles faults, not model speed.
- The risk model is weak on claims it hasn't seen (AUC 0.61).

---

## Status & Roadmap

Actively developed. Next up:

- [ ] Improve the risk model: incident type isn't a feature yet, and typed PDFs rarely fill the injury and incident-detail ones
- [ ] CD pipeline: build + push service images, deploy to cloud target
- [ ] Calibrate tier probabilities (currently raw softmax outputs)

---

## License

This project is licensed under the MIT License.
