# Running with Docker (Judges Quick Start)

One command starts **PostgreSQL 16**, **Ollama (`qwen3:4b`)**, automatic schema migration + data ingestion (`init`), and the **FastAPI + built React frontend** (`app`) on `http://127.0.0.1:8000`.

## Prerequisites

- Docker Desktop / Docker Engine with Docker Compose v2
- ~4 GB free disk space (for images and the `qwen3:4b` model)

## 1. Configure `.env`

Copy `.env.example` to `.env` and generate independent hexadecimal secrets:

```powershell
Copy-Item .env.example .env
py -c "import secrets; print('POSTGRES_PASSWORD=' + secrets.token_hex(16)); print('HMAC_KEY=' + secrets.token_hex(32)); print('RESEARCH_TOKEN=' + secrets.token_hex(32)); print('QUALITY_TOKEN=' + secrets.token_hex(32))"
```

Paste those generated values into `.env` (and keep `DATABASE_URL` consistent if you also run outside Docker). Use **hex** characters for `POSTGRES_PASSWORD` because Compose embeds it in `DATABASE_URL`.

*(Optional)* To enable username/password sign-in in the UI (in addition to `RESEARCH_TOKEN`), generate a salted scrypt hash and set `RESEARCH_USERNAME` and `RESEARCH_PASSWORD_HASH` in `.env`:

```powershell
py -c "import hashlib, secrets; pw='ChangeMeNow!'; s=secrets.token_bytes(16); print(s.hex()+':'+hashlib.scrypt(pw.encode(), salt=s, n=16384, r=8, p=1).hex())"
```

## 2. Start the Stack

### Option A — Bundled synthetic sample (`examples/unseen`, 12 patients)

```powershell
docker compose up -d --build
```

### Option B — Full Coherent dataset (`coherent-clinical-data-csv`, 3,539 patients)

Set these in `.env` (or pass them in the shell) before starting:

```dotenv
DATA_FOLDER=D:/Downloads/coherent-clinical-data-csv/coherent-clinical-data-csv
DATASET_NAME=coherent
```

Then start:

```powershell
docker compose up -d --build
```

The `init` service mounts `DATA_FOLDER` **read-only** at `/data/input`, runs migrations, and skips ingestion if a `ready` dataset with the same `DATASET_NAME` already exists. Raw CSVs are never copied into the Docker image or mounted into the `app` container.

## 3. Verify

Open **http://127.0.0.1:8000/** and sign in with your configured `RESEARCH_USERNAME`/`RESEARCH_PASSWORD_HASH` or `RESEARCH_TOKEN`.

```powershell
docker compose ps
Invoke-RestMethod http://127.0.0.1:8000/health
```

With the full Coherent dataset loaded as `coherent`:

```powershell
$headers = @{ Authorization = "Bearer $env:RESEARCH_TOKEN" }
$ds = Invoke-RestMethod http://127.0.0.1:8000/datasets -Headers $headers
$id = ($ds | Where-Object { $_.family -eq 'coherent' })[0].id
Invoke-RestMethod "http://127.0.0.1:8000/datasets/$id/metformin-hba1c" -Headers $headers
# Expected: {"suppressed":false,"patients":66}
```

## 4. Ingest Another Dataset Folder

To load an additional dataset into the running database without rebuilding:

```powershell
docker compose run --rm -v "C:\path\to\new-csv-folder:/data/input:ro" init `
  python -m clinical_platform.cli ingest --dataset second_run --data-folder /data/input
```

## Useful Commands

```powershell
docker compose logs -f app          # Tail FastAPI logs
docker compose logs -f init         # Inspect migration/ingestion output
docker compose logs -f model-pull   # Check Ollama model download progress
docker compose down                 # Stop services (keeps DB & model volumes)
docker compose down -v              # Stop services and wipe DB & model volumes
```

## Notes

- **Security:** Ports bind to `127.0.0.1` only. The `app` container runs as non-root user `hexa` (UID `10001`). Never commit `.env` or clinical CSVs.
- **Ollama:** `model-pull` downloads `qwen3:4b` once into the persistent `ollama_data` volume. Inference runs on CPU (`num_gpu: 0`) so no GPU setup is required.
- **Single worker:** Uvicorn runs with `--workers 1` so in-memory review drafts and session cookies work consistently.
