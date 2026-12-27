# Dumroo Mini Clinical Data Platform

A local PostgreSQL pipeline and FastAPI service for versioned clinical research. Python 3.12 and PostgreSQL 16 are the tested runtime family.

## Open the verified local dataset

The workspace includes a private PostgreSQL cluster and local configuration created for verification. From the project root, the following PowerShell commands reopen the database and serve it on loopback. The JSON report in reports/quality.json identifies the final dataset version. The local .env holds separate researcher and steward credentials. Use the API examples below with that report.

```powershell
$env:PYTHONPATH = '.runtime;.'
& .\.runtime\pgserver\pginstall\bin\pg_ctl.exe -D .pgtest -l .pg-local.log -o "-p 54763 -h 127.0.0.1" -w start
python -m uvicorn clinical_platform.api:app --host 127.0.0.1 --port 8000 --no-access-log
```

After stopping the API, stop PostgreSQL with `& .\.runtime\pgserver\pginstall\bin\pg_ctl.exe -D .pgtest -m fast -w stop`. The portable source distribution excludes the private cluster, credentials and downloaded dependencies.

## Windows setup and demo on a fresh checkout

From the project root in PowerShell, create the Python environment.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
if (!(Test-Path .env)) { Copy-Item .env.example .env }
```

Set POSTGRES_PASSWORD in .env to a fresh hexadecimal secret. Use the same value in DATABASE_URL. Set HMAC_KEY, RESEARCH_TOKEN and QUALITY_TOKEN to three independent secrets. Generate each with `py -c "import secrets; print(secrets.token_hex(32))"`. Keep the HMAC key across runs that require stable pseudonyms.

```powershell
docker compose up -d
$py = '.\.venv\Scripts\python.exe'
& $py -m clinical_platform.cli profile --data-folder examples/unseen --report sample-profile.json
& $py -m clinical_platform.cli ingest --dataset demo --data-folder examples/unseen --report demo.json
& $py -m clinical_platform.audit (Get-Content demo.json -Raw | ConvertFrom-Json).run audit-summary.json
& $py -m uvicorn clinical_platform.api:app --host 127.0.0.1 --port 8000 --no-access-log
```

An existing PostgreSQL server also works. Configure DATABASE_URL with a role that can create tables in a private database. Schema migrations run on ingest. Repeat with a different input directory and family. The default resolver accepts patients(2).csv and conditions(2).csv when canonical filenames are absent. Override any filename with repeatable options such as `--file 'patients=patients(2).csv'`. Input headers and optional cell rules are defined in clinical_platform/clean.py. A missing required column stops the run before loading.

The included unseen fixture contains independently generated fictional patients. To create a fresh cohort, run `py examples/make_sample.py ./data/new-trial`. Each successful ingestion creates a distinct version.

## API demonstration

With the server running, use a second PowerShell window. Supply the research token from your configuration.

```powershell
$base = 'http://127.0.0.1:8000'
$headers = @{Authorization = "Bearer $env:RESEARCH_TOKEN"}
Invoke-RestMethod "$base/health"
Invoke-RestMethod "$base/datasets" -Headers $headers
$id = (Get-Content demo.json -Raw | ConvertFrom-Json).dataset
Invoke-RestMethod "$base/datasets/$id/metformin-hba1c" -Headers $headers
$body = @{diagnosis='44054006'; ingredient='metformin'; min_age=18; lab='4548-4'; unit='%'; operator='gt'; threshold=5.7; timing='after'} | ConvertTo-Json
Invoke-RestMethod "$base/datasets/$id/research" -Method Post -Headers $headers -ContentType application/json -Body $body
Invoke-RestMethod "$base/datasets/$id/quality" -Headers @{Authorization="Bearer $env:QUALITY_TOKEN"}
```

Set the shell token variables before these calls. The Python services independently read .env. The API schema is available at /openapi.json. A released response contains `patients` and `suppressed:false`. A suppressed response is exactly `{"suppressed":true}`. The general endpoint requires all filters shown above. Supported comparisons are gt, ge, eq, lt and le. Supported timings are after, on_or_after, before, on_or_before and any. The mandatory endpoint uses the first metformin calendar date, completed age and a strictly later HbA1c above 5.7%. Diagnosis timing is unrestricted.

## Tests and reports

```powershell
# Set TEST_DATABASE_URL to a private test database where the role can create schemas.
& $py -m pytest -q
```

Database tests create and remove unique test schemas. Without TEST_DATABASE_URL they skip. The unit tests run independently. Quality reports contain exact counts and belong with the data steward. PostgreSQL audit_logs contains per-record reasons with safe logical record numbers. The audit CLI writes a grouped export.

See [architecture and privacy limitations](ARCHITECTURE.md) and the [AI usage log](AI_USAGE.md).

## Verified run

The supplied clinical data produced **66 qualifying patients** in PostgreSQL. An independent CSV calculation agreed. The measured aggregate query took 0.242 seconds locally with refreshed planner statistics. The separate unseen synthetic dataset returned 12 qualifying patients. Six automated tests passed, including PostgreSQL integration and authenticated API checks. Two dependency deprecation warnings were reported. Docker Compose was supplied for fresh installations. Verification used local PostgreSQL 16.2.

| Table | Source rows | Accepted | Removed |
| --- | ---: | ---: | ---: |
| patients | 3,539 | 3,539 | 0 |
| conditions | 35,874 | 35,874 | 0 |
| medications | 371,210 | 371,140 | 70 |
| observations | 1,480,409 | 1,479,160 | 1,249 |

The run removed 1,249 exact duplicate observations and rejected 70 medication records whose stop preceded their start. It retained 226 coded prescriptions with unverified ingredients. These prescriptions do not participate in ingredient filters. The final supplied-data report identifies the run to use for research. An earlier validation version used a temporary key and a narrower local observation vocabulary.

The [quality report](reports/quality.json), [audit summary](reports/audit.json) and [released research result](reports/research.json) are aggregate exports. Restrict the first two to stewards.

## Research website

With PostgreSQL and Uvicorn running, open http://127.0.0.1:8000/ and enter the RESEARCH_TOKEN value from the local .env. The explorer selects the newest ready coherent version when available. Select a dataset by name and version, edit a criterion and choose Run query. Reset restores the original study. Export result downloads the aggregate result and its filters as JSON. The token, saved cohorts and history live in memory until reload or sign-out. Keep this service on loopback. Multi-user hosting requires individual identities, TLS and controls on overlapping queries.
