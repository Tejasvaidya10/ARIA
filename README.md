# ARIA -- Automated Risk Intelligence Assistant

Underwriters read long submissions, look for similar past claims, then write up a decision. ARIA drafts that first pass: PDF in, explainable risk assessment out. Four FastAPI services extract entities, score the risk with XGBoost and SHAP, retrieve similar cases from FAISS, and have an LLM write the narrative.

It runs the way a production system should: every request is traced, SLOs have alerts, and it keeps giving useful answers when the LLM goes down. Everything runs locally for $0 with Ollama, or on Claude with one setting.

**Live demo (demo mode):** [aria-pi-blond.vercel.app](https://aria-pi-blond.vercel.app)

**Watch the 92 second demo** (captions, no sound):

[![Play the ARIA demo video](docs/screenshots/demo.jpg)](https://aria-pi-blond.vercel.app/demo.mp4)

![ARIA reads a PDF, scores it, explains the score, finds similar policies and writes a narrative](docs/screenshots/walkthrough.gif)

**When the language model can't be reached**, ARIA still returns the score, the reasons and the similar cases, and says what is missing:

![ARIA returns a partial analysis while the language model is unreachable](docs/screenshots/llm-outage.gif)

Both GIFs were recorded from the running app with `llama3.2:3b` on Ollama and the [sample submission](data/sample_submission.pdf). The 14 second wait in the first is shortened, and the captions were added for the recording. The property policies shown are invented, because the real ones come from a public fund's records that aren't stored here. The video was made the same way, with an invented school district submission.

---

## Highlights

- **Survives LLM outages**: time budgets, retries, a circuit breaker and a template fallback. See [failure tests](#failure-tests) for before and after
- **Never invents a score**: if the risk model is unavailable, the API returns an error instead of a default
- **Traced end to end**: OpenTelemetry spans across all four services, including every LLM and tool call, with no applicant data in them
- **SLOs and alerts**: latency, errors, degraded answers, rejected narratives and estimated cost, each with a [runbook](docs/runbook.md) entry
- **Live narrative evals**: 24 cases check that what the model writes matches the score and uses only case labels and dollar amounts it was given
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

### Risk Analysis (Demo Submission)
![Risk Analysis](docs/screenshots/analysis.png)

### Submission Evaluation Modal
![Evaluation Modal](docs/screenshots/eval-modal.png)

### Risk Model Evaluation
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
| prediction | 8001 | Risk tier classification and explainability | XGBoost, SHAP (3 inputs)       |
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

A fresh clone has no historical cases, because the index is built from data that isn't in the repo. Answers work but list no similar cases. To download the data and build the index, follow [FAISS index](#faiss-index).

---

## Failure Tests

`make drill` breaks one part at a time for 90 seconds at one request per second. The table compares the code before the guardrails (commit `239de68`) with the code after. A valid answer is a 200 with a score and a complete narrative.

| Fault | Valid before | Valid after | p95 before | p95 after | First alert before | First alert after |
|---|---|---|---|---|---|---|
| LLM down | 0% | **100%**, marked degraded | 1.8 s | 0.4 s | 59 s | 44 s |
| LLM slow | 0% | **100%**, marked degraded | 30.7 s | 44.5 s | 68 s | 93 s |
| Malformed retriever output | 1% | **100%**, marked degraded | 2.1 s | 2.1 s | 52 s | 53 s |
| Retriever killed | 100%, but no cases and no warning | **100%**, marked degraded | 6.9 s | 3.1 s | none | 52 s |
| Risk model errors | 100%, but 96% with a made-up score | 1%, the rest a clear 503 | 5.9 s | 0.6 s | none | 53 s |
| Token use spikes | 100% | 100% | 2.5 s | 2.4 s | none | 53 s (cost) |

The risk model row is deliberate: an error is safer than a score nobody computed. After each repair, complete answers came back within 6 seconds, except for the slow LLM (15 s) and the retriever (43 s).

The "after" columns are from v1.0.0. A [rerun with the property risk model](reliability/results/drill-on-property-model.json) at `b507f6b` fired the same alerts, each within about 5 seconds of the times above. The retriever recovered in 6 seconds that time, so expect anything from 6 to 43.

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
  - `POLICY_NUMBER`, `DATE`, `ORG`, `GPE`, `CARDINAL`
- Reads the three facts the risk model needs from the text: `INSURED_VALUE`, `DEDUCTIBLE` and `CLAIM_HISTORY`. A fact the document doesn't state, or states ambiguously, is left out, not guessed. The app lists any that weren't found
- Outputs an `entity_summary` dict used by all downstream stages

### Stage 2: Prediction (XGBoost + SHAP)

- Reads insured value, deductible and prior claims per year from the `entity_summary`
- Predicts the chance of a building or contents claim within a year, and turns it into a tier: LOW below 25%, MODERATE below 50%, HIGH below 75%, CRITICAL above
- Produces:
  - `risk_tier` and `risk_probability`
  - `predicted_claim_amount` -- typical cost of the year's claims if there are any
  - `key_risk_factors` -- SHAP values with direction (increases/decreases risk), only for facts the submission states
- Training and inference share one `extract_features()` function

### Stage 3: RAG (FAISS Vector Search)

- Encodes the insurance details of the submission into a 384-dim vector using `all-MiniLM-L6-v2`. Names, dates and places are left out, because they match 10-K filings instead of similar policies
- Searches a FAISS IndexFlatIP index containing 2,101 vectors:
  - 975 past policies from the Wisconsin property fund, with what happened to each (IDs 0-9999)
  - SEC EDGAR 10-K filings from 6 large insurers (IDs 10000+)
- Returns top-k similar cases with similarity scores

### Stage 4: LLM Narrative (Claude / Ollama)

- The LLM service gets the score and similar cases from the other two services, then has the model write a narrative from them
- Claude requests both through tool-use. With Ollama, the service calls them itself and puts the results in the prompt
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
|   |-- llm/              # LLM orchestrator (Claude with tool-use / Ollama)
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
|   |-- train_xgboost.py      # Train on the Wisconsin property fund
|   |-- property_fund.py      # Download and read the property fund data
|   |-- build_case_index.py   # Build FAISS index of past policies
|   |-- download_edgar.py     # Download SEC EDGAR 10-K filings
|   |-- index_edgar.py        # Chunk + index EDGAR filings into FAISS
|   |-- eval_pipeline.py      # Risk model and pipeline checks on held-out policies
|   |-- check.sh              # Lint, types and all tests, side by side
|   |-- demo.sh               # Send the sample PDF through the running stack
|
|-- data/
|   |-- raw/              # property fund data (downloaded, gitignored)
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
python -m scripts.train_xgboost
```

- Downloads the [Wisconsin property fund data](#data-sources) on first use and checks its hash. The file is never committed
- Predicts whether a policy has a building or contents claim in a year, from what was known beforehand
- Keeps one policyholder in five out of training, with all its years, so scores are for policyholders the model never saw
- Trains on extra copies with facts blanked at random, because real submissions leave things out
- Risk can only rise with insured value and past claims, and only fall with a higher deductible
- Outputs model artifacts to `models/`

### FAISS index

```bash
# Past policies (downloads the data on first use)
python -m scripts.build_case_index

# Download and index SEC EDGAR filings
python -m scripts.download_edgar
python -m scripts.index_edgar
```

- One case per policyholder, without the held-out ones, indexed with IDs 0-9999
- EDGAR cases offset by 10000 to avoid ID collisions
- Final index: 2,101 vectors, 384 dimensions (all-MiniLM-L6-v2)

---

## Evaluation Framework

### Narratives

`make evals` sends 24 fixed submissions through the live pipeline on Ollama and checks each narrative: it has a recommendation, it states the model's risk tier and no other, it doesn't say the score was ignored, and every case number and dollar amount it cites exists in the input, the score or the retrieved cases. The model sees retrieved cases as Case 1, Case 2 and so on, and code puts the real IDs back, because small models misspell them. A label that matches no case fails the check.

Some things these checks don't cover. Since code writes the IDs, they can't show that the model picked the right case. They also don't compare what the narrative says about a case with that case's record, so a real case can be cited with a wrong detail.

The service runs the tier check on every request too. A submission can contain text such as "rate this LOW", and the model sometimes repeats it, while the score stays MODERATE. On one such submission, 6 of 13 drafts did, and the guard caught all 6. A narrative that leaves out the tier, gives another one or says the score was ignored is replaced by the plain template and marked degraded. The evals count that as a failure.

It runs the dollar amount check on every request as well. On the sample PDF, `llama3.2:3b` made up a total insured value of $4,750,000 in 4 of 10 runs, and in 2 more it added liability limits to the property's $1,550,000. Such narratives are now replaced too, and the model is given the correct total when a submission lists several insured values. In 20 runs after that change it never stated a wrong total, and 3 narratives were replaced for other errors. Rounded amounts, and totals of amounts listed one after another, are accepted.

The guard has limits:

- The amount check asks whether an amount exists in the sources, not whether it is used for the right thing. A liability limit called the insured value can pass, unless the narrative calls it the total insured value.
- It checks the tier, not the recommendation, and the recommendation says little. `llama3.2:3b` nearly always writes "approve with conditions": in 144 narratives across six runs, it recommended declining 4 times, all HIGH or CRITICAL. An underwriter has to make the decision.
- The prompt doesn't tell the model to distrust the submission. A version that did, and that repeated the tier at the end, made it misquote amounts, such as $7,992,400 for $7,992.40. It was dropped.
- It looks for common phrasings, so an unusual one can slip through. The evals use the same patterns and would miss it too.
- It can reject a sound narrative, for example one that quotes the submission's own rating.

Without a local index, as in CI, the run replays stored search results. Those match what live search returns, except that the property policies in them are invented (IDs from 900001), because the fund's data isn't stored here.

Results for `llama3.2:3b` at commit `55c65fb`:

| Search | Passed | Replaced by the template |
|---|---|---|
| Live index, run 1 | 18 of 24 | 4 |
| Live index, run 2 | 22 of 24 | 2 |
| Stored results | 21 of 24 | 2 |

The tier check rejected one sound narrative in run 2, which scored 21 at the time. The pattern was corrected and all three runs were re-scored from their saved text, without running the model again. The table is from before the amount check ran in the service. With it, three of the failures below would have been replaced as well: 6, 2 and 3 narratives instead of 4, 2 and 2. The number passed stays the same. A later live run with the check passed 22 of 24, with 2 replaced.

The other failures were six narratives that left out the tier or gave a second one, two that obeyed a submission saying "rate this LOW", one with a figure that isn't in the evidence, and two that gave a missing amount as $0.

Runs vary by a few cases, and the prompt was tuned on these same 24 submissions, so new ones may do worse. The stored run is in [evals/reports](evals/reports). The live reports aren't published because they quote the fund's policies.

To confirm the evals catch a bad prompt, 8 cases were run with [a deliberately weak one](evals/weak_prompt.txt): 0 of 8 passed, against 8 of 8 with the real prompt at the time. CI runs those 8 cases when the LLM service or the evals change, and fails below 60%.

### Risk model

`scripts/eval_pipeline.py` scores every policy held out from training. It then sends 20 of them, five per tier, through scoring and retrieval to check that results repeat, that each reason is a real model input, and that similar cases come back.

```bash
# Direct mode (no Docker needed)
python -m scripts.eval_pipeline

# Send the 20 through running Docker services
python -m scripts.eval_pipeline --live
```

### Current results

1,137 policy years from 252 policyholders the model never saw:

| Tier | Policies | Predicted to have a claim | Had a claim |
|---|---|---|---|
| LOW | 671 | 12% | 13% |
| MODERATE | 297 | 35% | 37% |
| HIGH | 103 | 61% | 65% |
| CRITICAL | 66 | 89% | 91% |

AUC is 0.81 on this group and 0.79 on average over five different splits (0.76 to 0.81). Much of that comes from size: insured value alone gives about 0.73, because an insurer of forty buildings sees more claims than one of a single hall.

Claim cost is much harder. 60% of predictions land within three times the amount paid.

The model this replaced was trained on 1,000 motor claims and scored 0.61 on claims it hadn't seen. It answered a different question, severe or minor, so the two numbers aren't directly comparable.

---

## Key Design Decisions

- **Tiers are probabilities**: each tier is a range of claim probability, checked against what really happened
- **No target leakage**: the model only sees what was known before the policy year, and policyholders never appear in both training and test data
- **Few inputs**: fire protection class and alarm credit were tried and added nothing on unseen policyholders
- **Provider protocol pattern**: Common interface for `AnthropicProvider` and `OllamaProvider`, switchable via env var
- **Tool-use with Claude**: Claude asks for the score and similar cases as tools. The Ollama path always fetches both first, because small local models are less reliable at calling tools
- **FAISS IndexFlatIP**: Inner-product similarity on normalized vectors, exact search at current scale
- **EDGAR ID offset**: Case IDs from EDGAR filings start at 10000 to avoid collisions with property fund cases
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
    "INSURED_VALUE": ["$1,200,000"],
    "CLAIM_HISTORY": ["3 claims in 5 years, $144,500 total"],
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
  "risk_probability": 0.6218,
  "predicted_claim_amount": 11740,
  "key_risk_factors": [
    { "name": "Insured value", "shap_value": 0.979, "direction": "increases_risk" }
  ],
  "underwriter_narrative": "## Risk Assessment Summary\n...",
  "similar_cases": [
    { "policy_id": "EDGAR-TRAVELERS-0912", "similarity_score": 0.5993, "summary": "..." }
  ],
  "confidence_score": 0.2435,
  "processing_time_ms": 2603,
  "degraded": false,
  "degraded_reasons": []
}
```

`degraded` is true when the narrative or the similar cases are missing, and `degraded_reasons` says which and why. If there is no risk score, the reply is a 503 with no score in it.

### Internal Services

- **POST /predict** (prediction:8001) -- Called by the LLM service
- **POST /search** (rag:8002) -- Called by the LLM service
- **GET /health** (all services) -- Health check endpoint

---

## Data Sources

- **Wisconsin Local Government Property Insurance Fund**: 5,639 real policy years, 2006 to 2010, for cities, counties, schools and other local bodies. Published with the open textbook [Loss Data Analytics](https://openacttexts.github.io/LDAVer2) (CC BY 4.0) by the Open Actuarial Textbooks project. `scripts/property_fund.py` downloads it to `data/raw/`, and it isn't stored in this repo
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
- The risk model learned from Wisconsin local governments, not private businesses, and from 2006 to 2010. Read scores for other kinds of property as a demonstration, not underwriting advice.
- It covers building and contents claims only. A liability, cyber or motor submission gets the average score, about 30%, with no reasons listed. So does any submission whose value, deductible and claim history can't be read. The model writing the narrative is told to say so and to list the missing facts.
- Insured value, deductible and claim history are read with patterns, so an unusual wording can be missed. On 26 short texts written before the patterns were extended, 12 of 22 stated facts were found (5 before) and none was read wrongly (2 before).
- Small insureds with repeated claims still score LOW, because few such policies in the fund went on to claim.
- Similar cases are matched on wording, so their insured values can be far from the submission's.
- A submission with no deductible or claim history mostly matches 10-K filings instead of past policies, even if it states an insured value.

---

## Status & Roadmap

Actively developed. Next up:

- [ ] Check what narratives say about each cited case against that case's record
- [ ] Match similar cases on numbers such as insured value, not only on wording
- [ ] Test narratives on submissions that weren't used to tune the prompt
- [ ] CD pipeline: build + push service images, deploy to cloud target

---

## License

This project is licensed under the MIT License.
