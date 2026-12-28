# Hexa AI · Mini Clinical Data Platform

A privacy-first clinical data ingestion, normalization, and aggregate research platform built for the **Dumroo Clinical Data Hackathon (Problem 3)**.

![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![PostgreSQL 16](https://img.shields.io/badge/PostgreSQL-16-4169E1?logo=postgresql&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-Backend-009688?logo=fastapi&logoColor=white)
![React 19](https://img.shields.io/badge/React-19-61DAFB?logo=react&logoColor=black)
![Ollama](https://img.shields.io/badge/Ollama-qwen3%3A4b-000000?logo=ollama&logoColor=white)
![Docker](https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white)

[Overview](#overview) · [Architecture](#architecture) · [Docker Setup](#option-1-docker-installation-recommended) · [Local Setup](#option-2-local-installation) · [API](#api-reference) · [Validation](#validation-results) · [Privacy](#privacy-security--limitations)

---

## Overview

The platform ingests four clinical CSV files (`patients`, `conditions`, `medications`, `observations`), removes direct identifiers, normalizes dates, medications, and lab units, and exposes privacy-checked aggregate analytics through a React workspace and FastAPI service.

- **Local LLM interpretation, SQL computation:** Local Ollama (`qwen3:4b`, CPU mode) interprets only *masked* intent stems — it never receives patient rows, identifiers, result numbers, or writes SQL.
- **Database-backed truth:** PostgreSQL 16 executes every aggregate query inside read-only transactions.
- **Active disclosure control:** Groups under 10 (including empty groups) are suppressed, percentages protect both matching and complement groups, and migration `002` tracks released partitions in a private disclosure ledger to block unsafe overlapping releases.
- **Mandatory challenge query:** Counts patients aged **≥18** at their first **metformin** prescription date with **Type 2 diabetes** (`SNOMED 44054006`) and a strictly later **HbA1c** (`LOINC 4548-4`) **> 5.7%**.
  - Full Coherent dataset (`3,539` patients): **`66` qualifying patients**
  - Bundled synthetic fixture (`examples/unseen`, `12` patients): **`12` qualifying patients**

> **No private data or credentials are committed.** The repository ships with a small synthetic fixture under [`examples/unseen/`](examples/unseen/).

---

## Architecture

```mermaid
flowchart LR
    CSV["Raw CSV Folder\n(patients, conditions,\nmedications, observations)"]
    CLI["Ingestion CLI\n(validate, clean, normalize,\nHMAC pseudonymize, dedup)"]
    DB[("PostgreSQL 16\nCleaned tables + audit_logs\n+ disclosure ledger (002)")]
    API["FastAPI Backend\n(auth, planner, SQL queries,\nsuppression guard)"]
    LLM["Local Ollama\n(qwen3:4b, CPU)\nMasked intent only"]
    UI["React Research Workspace\n(Ask Data Chat + Explorer)"]

    CSV --> CLI
    CLI -->|"COPY + ANALYZE\nversioned run"| DB
    UI <-->|"HTTPS/HTTP loopback\nsession cookie or Bearer"| API
    API <-->|"read-only aggregates\n+ ledger check"| DB
    API <-->|"masked stem -> JSON intent"| LLM
```

### Core Components

| Layer | Technology | Responsibility |
| :--- | :--- | :--- |
| **Ingestion & Cleaning** | Python 3.12, Pandas, SQLite temp index | Validates CSV headers, normalizes calendar dates/units/drug ingredients, deduplicates exact tuples across chunks, replaces IDs with keyed HMAC pseudonyms, logs every removal reason |
| **Database** | PostgreSQL 16 ([migrations](database/migrations/)) | Stores versioned cleaned tables, `audit_logs`, `data_quality_statistics`, and the private release partition ledger (`002.sql`) |
| **Backend API** | FastAPI, Pydantic, Psycopg 3, Uvicorn | Enforces authentication, runs parameterized read-only aggregate/longitudinal queries, performs suppression and overlap checks, serves the built frontend |
| **Language Layer** | Ollama (`qwen3:4b`, `num_gpu: 0`) | Classifies masked question stems into bounded statistical intents and verifies explicit reference-group denominators |
| **Frontend** | React 19, esbuild ([source](frontend/src/chat.jsx)) | Provides **Ask Data** chat (with expandable **Local Ollama** trace), **Explorer** cohort filters, and JSON export |

See [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) for the full design rationale and privacy threat model.

---

## Key Features

- **Reusable CLI pipeline:** Point `--data-folder` at any compatible 4-CSV folder; supports canonical filenames and fallback `(2)` variants or explicit `--file table=name.csv` overrides.
- **Zero silent drops:** Every rejected or normalized row is recorded with a logical CSV row ordinal and reason in `audit_logs` and summarized via the audit CLI.
- **Natural-language & structured querying:** Ask simple counts, percentages, means, compound filters, threshold follow-ups, first-event longitudinal studies, and paired before/after lab comparisons — or run parameterized criteria directly in **Explorer**.
- **Transparent local inference:** Expand **Local Ollama** under any interpreted reply to inspect the model name, elapsed latency, generated token count, and FastAPI request reference.
- **Flexible authentication:** Supports Bearer token (`RESEARCH_TOKEN`), salted `scrypt` username/password sign-in (`RESEARCH_USERNAME` / `RESEARCH_PASSWORD_HASH`), and optional Google OAuth.

---

## Project Structure

```text
dumroo-clinical-platform/
├── backend/
│   ├── clinical_platform/
│   │   ├── api.py            # FastAPI routes, auth gates, static frontend serving
│   │   ├── auth.py           # Session cookie login (scrypt) & optional Google OAuth
│   │   ├── chat.py           # Safe query execution & response formatting
│   │   ├── clean.py          # Header validation, normalization & unit/date rules
│   │   ├── cli.py            # profile & ingest CLI entry point
│   │   ├── db.py             # PostgreSQL connection, migrations & bulk COPY
│   │   ├── disclosure.py     # Partition overlap guard (migration 002)
│   │   ├── ollama_chat.py    # Masked-stem local Ollama integration
│   │   ├── pipeline.py       # Chunked processing & cross-chunk deduplication
│   │   ├── planner.py        # Longitudinal/first-event & paired lab planner
│   │   ├── privacy.py        # HMAC pseudonymization & k-anonymity release rule
│   │   └── audit.py          # Grouped audit summary exporter
│   └── requirements.txt
├── database/
│   └── migrations/           # 001.sql (core schema), 002.sql (disclosure ledger)
├── frontend/
│   ├── src/chat.jsx          # React 19 chat workspace source
│   ├── public/               # Prebuilt static bundle served at /
│   └── package.json
├── docs/
│   ├── AI_USAGE.md           # AI assistance log
│   ├── ARCHITECTURE.md       # Design & privacy limitations
│   └── DOCKER.md             # Extended Docker guide for judges
├── examples/
│   ├── unseen/               # Bundled 12-patient synthetic fixture
│   └── make_sample.py        # Synthetic cohort generator
├── tests/                    # Unit, planner, auth, disclosure & PostgreSQL tests
├── Dockerfile                # Multi-stage build (Node 22 + Python 3.12)
├── compose.yaml              # Full stack: db, ollama, model-pull, init, app
└── .env.example              # Environment configuration template
```

---

## Setup & Installation

Both installation methods run the complete platform on **`http://127.0.0.1:8000`**.

### Prerequisites

- **Docker setup:** Docker Desktop / Docker Engine with Compose v2 (~4 GB free disk for images and `qwen3:4b`)
- **Local setup:** Python **3.12**, PostgreSQL **16**, and [Ollama](https://ollama.com/) with `qwen3:4b` (Node.js 22 only needed if rebuilding the React bundle)

---

### Option 1: Docker Installation (Recommended)

One command starts PostgreSQL 16, Ollama (`qwen3:4b`), automatic idempotent schema migration + ingestion (`init`), and the FastAPI + built React app (`app`).

#### 1. Clone and create `.env`

```powershell
git clone https://github.com/501-hashim/dumroo-clinical-platform.git
cd dumroo-clinical-platform
Copy-Item .env.example .env
py -c "import secrets; print('POSTGRES_PASSWORD=' + secrets.token_hex(16)); print('HMAC_KEY=' + secrets.token_hex(32)); print('RESEARCH_TOKEN=' + secrets.token_hex(32)); print('QUALITY_TOKEN=' + secrets.token_hex(32))"
```

Paste the generated hexadecimal values into `.env`. Keep `POSTGRES_PASSWORD` hex-only because Compose embeds it in `DATABASE_URL`.

*(Optional)* Enable username/password sign-in in the UI by adding `RESEARCH_USERNAME` and `RESEARCH_PASSWORD_HASH`:

```powershell
py -c "import hashlib, secrets; pw='ChangeMeNow!'; s=secrets.token_bytes(16); print(s.hex()+':'+hashlib.scrypt(pw.encode(), salt=s, n=16384, r=8, p=1).hex())"
```

#### 2. Choose dataset (optional)

- **Default:** Uses the bundled 12-patient synthetic fixture (`./examples/unseen`) as `demo`.
- **Full Coherent dataset (3,539 patients):** Set these in `.env` before starting:

```dotenv
DATA_FOLDER=D:/path/to/coherent-clinical-data-csv
DATASET_NAME=coherent
```

#### 3. Build and start

```powershell
docker compose up -d --build
```

Verify all services and health:

```powershell
docker compose ps
Invoke-RestMethod http://127.0.0.1:8000/health
```

Open **http://127.0.0.1:8000/** and sign in with your configured credentials or `RESEARCH_TOKEN`.

> See [`docs/DOCKER.md`](docs/DOCKER.md) for ingesting additional folders, tailing logs, and resetting volumes. Note: On Linux, custom host `DATA_FOLDER` files must be readable by non-root UID `10001`.

---

### Option 2: Local Installation

The commands below use **Windows PowerShell** (on macOS/Linux, substitute `python3`, `.venv/bin/python`, and `export PYTHONPATH=backend:.`).

#### 1. Clone and install dependencies

```powershell
git clone https://github.com/501-hashim/dumroo-clinical-platform.git
cd dumroo-clinical-platform

py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
```

#### 2. Configure `.env`

Generate independent secrets and paste them into `.env` (use the same `POSTGRES_PASSWORD` inside `DATABASE_URL`):

```powershell
py -c "import secrets; print('POSTGRES_PASSWORD=' + secrets.token_hex(16)); print('HMAC_KEY=' + secrets.token_hex(32)); print('RESEARCH_TOKEN=' + secrets.token_hex(32)); print('QUALITY_TOKEN=' + secrets.token_hex(32))"
```

Keep the same `HMAC_KEY` across runs whenever stable pseudonyms are required.

#### 3. Start PostgreSQL 16 and Ollama

- **PostgreSQL:** Ensure a PostgreSQL 16 server is running at `DATABASE_URL` with a role that can create tables (e.g., `clinical` database).
- **Ollama:** Start the Ollama app/service and pull the default model:

```powershell
ollama pull qwen3:4b
ollama list
```

#### 4. Profile, ingest, and audit a dataset

```powershell
$env:PYTHONPATH = "backend;."
$py = '.\.venv\Scripts\python.exe'
$data = 'examples/unseen'   # or path to coherent-clinical-data-csv

& $py -m clinical_platform.cli profile --data-folder $data --report sample-profile.json
& $py -m clinical_platform.cli ingest  --dataset demo --data-folder $data --report demo.json
& $py -m clinical_platform.audit (Get-Content demo.json -Raw | ConvertFrom-Json).run audit-summary.json
```

Schema migrations (`001.sql`, `002.sql`) run automatically during `ingest`. To override non-canonical filenames, pass repeatable `--file 'patients=patients(2).csv'` flags.

#### 5. Run the application

```powershell
& $py -m uvicorn clinical_platform.api:app --host 127.0.0.1 --port 8000 --no-access-log
```

Open **http://127.0.0.1:8000/** and sign in with `RESEARCH_TOKEN` (or `RESEARCH_USERNAME`/`RESEARCH_PASSWORD_HASH`). Keep `--workers 1` for local demos so in-memory study plans and session cookies remain consistent.

#### Rebuilding the frontend (optional)

The prebuilt React bundle is already included in [`frontend/public/`](frontend/public/). After editing [`frontend/src/chat.jsx`](frontend/src/chat.jsx):

```powershell
npm.cmd ci --prefix frontend
npm.cmd run build --prefix frontend
```

---

## Using the Platform

1. Open **http://127.0.0.1:8000/** and sign in.
2. Select a ready dataset version (e.g., `coherent v1` or `demo v1`) in the upper-right dropdown.
3. Try sample questions in **Ask Data**:
   - `How many patients are in this dataset?` *(expand **Local Ollama** to inspect inference)*
   - `What percentage of patients have type 2 diabetes?`
   - `How many patients have hypertension and took metformin?`
   - `How many patients have HbA1c above 5.7%?` → follow up with `What about above 7%?`
   - `What is the average latest HbA1c among patients with type 2 diabetes?`
   - `How many adults first started simvastatin between 2015 and 2020 by year?`
   - `How many patients had lower HbA1c using the last reading within 90 days before first metformin and the reading closest to 6 months later within 30 days?`
   - `Show me patient names` *(verifies privacy refusal)*
   - `Run the metformin study` *(mandatory challenge query)*
4. Switch to **Explorer** to edit structured study criteria, run queries, and export aggregate JSON results.

---

## API Reference

Interactive OpenAPI schema is served at `http://127.0.0.1:8000/openapi.json`.

| Method | Endpoint | Auth | Purpose |
| :--- | :--- | :--- | :--- |
| `GET` | `/health` | None | Checks database connectivity (`SELECT 1`) |
| `POST` | `/auth/login` | None | Signs in via `RESEARCH_USERNAME` / `RESEARCH_PASSWORD_HASH` (sets HttpOnly session cookie) |
| `POST` | `/auth/logout` | Cookie | Clears the active session cookie |
| `GET` | `/datasets` | Research | Lists ready ingested dataset families and versions |
| `GET` | `/datasets/{id}/metformin-hba1c` | Research | Runs the mandatory challenge query |
| `POST` | `/datasets/{id}/research` | Research | Runs a parameterized cohort query (`gt`/`ge`/`eq`/`lt`/`le`; `after`/`on_or_after`/`before`/`on_or_before`/`any`) |
| `POST` | `/datasets/{id}/chat` | Research | Natural-language aggregate chat (accepts `question` ≤ 400 chars, optional `run_id` / `context_id`) |
| `GET` | `/datasets/{id}/quality` | Quality | Exact steward quality report (`QUALITY_TOKEN` only) |

```powershell
$base = 'http://127.0.0.1:8000'
$headers = @{ Authorization = "Bearer $env:RESEARCH_TOKEN" }
$id = (Invoke-RestMethod "$base/datasets" -Headers $headers)[0].id

Invoke-RestMethod "$base/datasets/$id/metformin-hba1c" -Headers $headers
$body = @{
    diagnosis = '44054006'; ingredient = 'metformin'; min_age = 18
    lab = '4548-4'; unit = '%'; operator = 'gt'; threshold = 5.7; timing = 'after'
} | ConvertTo-Json
Invoke-RestMethod "$base/datasets/$id/research" -Method Post -Headers $headers -ContentType application/json -Body $body
```

- Released response: `{"suppressed": false, "patients": <count>}`
- Suppressed response: `{"suppressed": true}`

---

## Validation Results

### Coherent Clinical Dataset (3,539 patients)

| Table | Source Rows | Accepted | Removed | Notes |
| :--- | ---: | ---: | ---: | :--- |
| `patients` | 3,539 | 3,539 | 0 | — |
| `conditions` | 35,874 | 35,874 | 0 | — |
| `medications` | 371,210 | 371,140 | 70 | 70 reversed start/stop dates; 226 unverified coded prescriptions retained outside ingredient filters |
| `observations` | 1,480,409 | 1,479,160 | 1,249 | 1,249 exact duplicate rows removed; 12,803 unit normalizations |

- **Mandatory research query result:** **`66` qualifying patients** (independently cross-checked against CSV calculation; measured aggregate query runtime `0.242 s` on PostgreSQL 16.2).
- **Separate synthetic fixture (`examples/unseen`):** **`12` qualifying patients**.

### Automated Tests

```powershell
# Optional: set TEST_DATABASE_URL to a private test database to include PostgreSQL tests
.\.venv\Scripts\python.exe -m pytest -q
```

Database tests create and clean up unique schemas per run; without `TEST_DATABASE_URL` they skip cleanly.

---

## Privacy, Security & Limitations

- **Loopback deployment only:** Bind the server to `127.0.0.1` for local demos. Multi-user deployment requires individual identities, TLS, rate limiting, and formal release policies.
- **Keep secrets and raw data separated:** Never commit `.env`, clinical CSVs, or steward audit/quality exports. Restrict database and backup access away from researchers.
- **Pseudonyms remain sensitive:** Rotate and protect `HMAC_KEY` separately; re-identification risk persists with dates and rare combinations.
- **Conservative disclosure guard:** Small cohorts (`< 10`), complement sides of percentages, and unsafe overlaps against previously released buckets are withheld. A hidden result must never be interpreted as zero.
- **Not differential privacy:** Repeated means, exports outside the ledger, and cross-family comparisons are out of scope for this demo. See [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) for details.

---

## Environment Variables

| Variable | Required | Default | Description |
| :--- | :---: | :--- | :--- |
| `DATABASE_URL` | Local | — | PostgreSQL connection string (built automatically in Docker Compose) |
| `POSTGRES_PASSWORD` | Yes | — | Hex password for the `clinical` PostgreSQL user |
| `HMAC_KEY` | Yes | — | Hex secret used for stable patient pseudonymization |
| `RESEARCH_TOKEN` | Recommended | — | Bearer token for research API and UI sign-in |
| `QUALITY_TOKEN` | Optional | — | Steward-only Bearer token for `/datasets/{id}/quality` |
| `RESEARCH_USERNAME` | Optional | — | Username for cookie-based UI sign-in |
| `RESEARCH_PASSWORD_HASH` | Optional | — | Salted scrypt hash (`salt_hex:digest_hex`) for UI sign-in |
| `OLLAMA_BASE_URL` | Optional | `http://127.0.0.1:11434` | Ollama HTTP endpoint (`http://ollama:11434` in Docker) |
| `OLLAMA_MODEL` | Optional | `qwen3:4b` | Local Ollama model supporting JSON schemas & `think: false` |
| `DATA_FOLDER` | Docker | `./examples/unseen` | Host CSV folder mounted read-only into `init` |
| `DATASET_NAME` | Docker | `demo` | Dataset family name ingested by `init` |
| `APP_PORT` / `POSTGRES_PORT` | Docker | `8000` / `5432` | Host loopback ports |

---

## Repository History & Documentation

| Branch / Doc | Summary |
| :--- | :--- |
| [`feature/01-database`](https://github.com/501-hashim/dumroo-clinical-platform/tree/feature/01-database) | PostgreSQL schema and disclosure partitions |
| [`feature/02-backend`](https://github.com/501-hashim/dumroo-clinical-platform/tree/feature/02-backend) | Ingestion pipeline, FastAPI, local Ollama, and privacy checks |
| [`feature/03-frontend`](https://github.com/501-hashim/dumroo-clinical-platform/tree/feature/03-frontend) | React research chat and cohort explorer |
| [`main`](https://github.com/501-hashim/dumroo-clinical-platform/tree/main) | Complete submission including compound queries and Docker Compose |
| [`docs/DOCKER.md`](docs/DOCKER.md) · [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) · [`docs/AI_USAGE.md`](docs/AI_USAGE.md) | Docker guide, architecture/threat model, and AI assistance log |
