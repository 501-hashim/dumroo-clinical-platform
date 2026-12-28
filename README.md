# Dumroo · Clinical research platform

**Judges: open [feature/03-frontend](https://github.com/501-hashim/dumroo-clinical-platform/tree/feature/03-frontend) for the complete submission.** The branches build on one another. One checkout includes the whole application.

| Branch | What to review |
| --- | --- |
| [feature/01-database](https://github.com/501-hashim/dumroo-clinical-platform/tree/feature/01-database) | PostgreSQL schema and disclosure partitions |
| [feature/02-backend](https://github.com/501-hashim/dumroo-clinical-platform/tree/feature/02-backend) | Ingestion, FastAPI, local Ollama and privacy checks |
| [feature/03-frontend](https://github.com/501-hashim/dumroo-clinical-platform/tree/feature/03-frontend) | Complete research chat and cohort explorer |

## Start here

[Backend](backend/) · [Frontend](frontend/) · [Database](database/) · [Docker](DOCKER.md) · [Tests](tests/) · [Synthetic data](examples/unseen/) · [Privacy design](ARCHITECTURE.md) · [AI usage](AI_USAGE.md)

The app loads four clinical CSVs, removes identifying information, then answers aggregate questions from the selected cleaned dataset. Local Ollama interprets the request. PostgreSQL calculates the result. A disclosure check screens every research release.

Clone the complete branch with GitHub access, or download its ZIP and open the extracted project folder. Python 3.12 and PostgreSQL 16 are the tested versions. For chat, start Ollama and install the local model. The prebuilt React app is included.

~~~powershell
git clone --branch feature/03-frontend https://github.com/501-hashim/dumroo-clinical-platform.git
cd dumroo-clinical-platform
ollama pull qwen3:4b
~~~

## Windows setup and demo on a fresh checkout

From the project root in PowerShell, create the Python environment.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
if (!(Test-Path .env)) { Copy-Item .env.example .env }
```

Set POSTGRES_PASSWORD in .env to a fresh hexadecimal secret. Use the same value in DATABASE_URL. Set HMAC_KEY, RESEARCH_TOKEN and QUALITY_TOKEN to three independent secrets. Generate each with `py -c "import secrets; print(secrets.token_hex(32))"`. Keep the HMAC key across runs that require stable pseudonyms.

```powershell
$env:PYTHONPATH = "backend;."
docker compose up -d --wait
$py = '.\.venv\Scripts\python.exe'
& $py -m clinical_platform.cli profile --data-folder examples/unseen --report sample-profile.json
& $py -m clinical_platform.cli ingest --dataset demo --data-folder examples/unseen --report demo.json
& $py -m clinical_platform.audit (Get-Content demo.json -Raw | ConvertFrom-Json).run audit-summary.json
& $py -m uvicorn clinical_platform.api:app --host 127.0.0.1 --port 8000 --no-access-log
```

An existing PostgreSQL server also works. Configure DATABASE_URL with a role that can create tables in a private database. Schema migrations run on ingest. Repeat with a different input directory and family. The default resolver accepts patients(2).csv and conditions(2).csv when canonical filenames are absent. Override any filename with repeatable options such as `--file 'patients=patients(2).csv'`. Input headers and optional cell rules are defined in backend/clinical_platform/clean.py. A missing required column stops the run before loading.

The included unseen fixture contains independently generated fictional patients. To create a fresh cohort, run `py examples/make_sample.py ./data/new-trial`. Each successful ingestion creates a distinct version.

## Three-minute walkthrough

1. Open [the workspace](http://127.0.0.1:8000/) and sign in with the RESEARCH_TOKEN you configured. Choose the demo version. The example data are fictional.
2. Ask **How many patients are there?** Expand **Local Ollama** to inspect the inference. Ask **What is the average latest HbA1c?** to see a different calculation and its sources.
3. Ask **Show me patient names** to verify the privacy refusal. Ask **How many patients had HbA1c above 12%?** to see how an empty or small group is handled with the demo fixture.
4. Open Explorer, run the metformin study and inspect the filters. Counts depend on the selected dataset. No private clinical dataset or credentials are included.

## API demonstration

With the server running, use a second PowerShell window. Supply the research token from your configuration. Set the shell variables RESEARCH_TOKEN and QUALITY_TOKEN before using the examples.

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

## Recorded validation run

The supplied clinical data produced **66 qualifying patients** in PostgreSQL. An independent CSV calculation agreed. The measured aggregate query took 0.242 seconds locally with refreshed planner statistics. The separate unseen synthetic dataset returned 12 qualifying patients. The current suite includes 48 automated tests covering synthetic ingestion, PostgreSQL, model boundaries and API access. Two dependency deprecation warnings were reported. Docker Compose was supplied for fresh installations. Verification used local PostgreSQL 16.2.

| Table | Source rows | Accepted | Removed |
| --- | ---: | ---: | ---: |
| patients | 3,539 | 3,539 | 0 |
| conditions | 35,874 | 35,874 | 0 |
| medications | 371,210 | 371,140 | 70 |
| observations | 1,480,409 | 1,479,160 | 1,249 |

The run removed 1,249 exact duplicate observations and rejected 70 medication records whose stop preceded their start. It retained 226 coded prescriptions with unverified ingredients. These prescriptions do not participate in ingredient filters. The final supplied-data report identifies the run to use for research. An earlier validation version used a temporary key and a narrower local observation vocabulary.

Quality and audit exports are generated locally. Keep steward reports private.

## Research website

With PostgreSQL and Uvicorn running, open http://127.0.0.1:8000/ and enter the RESEARCH_TOKEN value from the local .env. The explorer selects the newest ready coherent version when available. Select a dataset by name and version, edit a criterion and choose Run query. Reset restores the original study. Export result downloads the aggregate result and its filters as JSON. The token, saved cohorts and history live in memory until reload or sign-out. Keep this service on loopback. Multi-user hosting requires individual identities, TLS and controls on overlapping queries.

## Ask data (React and FastAPI)

Open http://127.0.0.1:8000/ and sign in with RESEARCH_TOKEN. Choose the ready dataset in the upper right. Ask data opens first. The conversation stays in this tab and clears on dataset changes, sign-out, reload or New chat. Use Explorer for custom age and timing filters.

Try these questions.

- How many patients are in this dataset?
- What percentage of patients have type 2 diabetes?
- How many patients have hypertension and took metformin?
- How many patients have HbA1c above 5.7%?
- What about above 7%? (after a threshold question, the UI shows the expanded query)
- What is the average latest HbA1c among patients with type 2 diabetes?
- Run the metformin study

POST /datasets/{dataset}/chat accepts a research bearer token and a JSON body containing only a question string up to 400 characters. Complex study drafts use a time-limited server-side review ID. The React client expands simple threshold follow-ups before sending them. The endpoint checks ready status and runs a read-only transaction with a statement timeout. Answers include the method and source tables when released.

The aggregate chat uses local Ollama for interpretation. Unknown clinical terms and unsupported restrictions cannot be turned into database filters. All released statistics come from approved queries.

Counts represent distinct patients. Unless running the Explorer study, filters apply independently at any recorded date. Medication evidence means a mapped prescription. Threshold comparisons check any qualifying observation. Means use the most recent numeric lab per patient with the last input row breaking date ties. Groups under ten are hidden, including empty groups. Percentages also require ten patients outside the matching group. The disclosure ledger also checks overlaps between patient sets released after migration 002. See the limitations below.

The static React bundle is included. To rebuild after editing frontend/src/chat.jsx from the project root in PowerShell, run:

```powershell
npm.cmd ci --prefix frontend
npm.cmd run build --prefix frontend
```

### Ollama interpretation for natural questions

Run Ollama locally on 127.0.0.1:11434 with qwen3:4b installed. On a fresh machine run `ollama pull qwen3:4b` and start the Ollama desktop application. Use `ollama list` to check the model. Leave PostgreSQL and the FastAPI app running. The model runs on CPU to avoid a CUDA startup failure observed on this workstation. The optional OLLAMA_MODEL setting selects another local model that supports JSON schemas and disabling thinking.

Ask “Among everyone in our cohort, how many were prescribed metformin?” Review the suggested question and click Run this query or edit it. For a proportion try “What share of people in our sample have high blood pressure?” The denominator is the full selected dataset. A condition means a recorded code. Medication filters match a mapped prescription and cannot confirm adherence.

Simple aggregate chat questions now require a fresh Ollama call, including repeated questions. The backend checks the language for unsupported qualifiers, masks recognized clinical filters and values, and sends a bounded intent question only to the local loopback API. Ollama chooses the statistical operation. For explicit subgroup percentages, a second local call verifies the reference group against the parsed filters. If the operation conflicts with the wording, the app asks for clarification. PostgreSQL supplies all figures. The model never receives matching patient rows or result numbers and cannot supply SQL. A timeout or an invalid model reply returns an explicit error, without a silent statistical fallback.

Expand **Local Ollama** below an interpreted message to check the model, elapsed time, local request reference and generated token count. The reference is assigned by FastAPI for the successful inference and is not an Ollama server ID. Safety refusals, help, predefined study execution and running an already reviewed plan do not require a fresh model call. A hidden count can indicate an unsafe intersection with earlier releases. Hidden counts cannot be interpreted as zero. Medication evidence is an ever-recorded prescription. Numeric test coverage requires at least one numeric observation in the expected unit. A percentage uses the entire selected dataset unless you explicitly name a reference group and the model and parser both agree.

Useful verification questions on the same dataset version:

- How many distinct patients do we have?
- How many patients had a numeric HbA1c test?
- What percentage of patients had an HbA1c test?
- What is the average latest HbA1c?
- How many patients had HbA1c above 7%?
- Among patients with type 2 diabetes, what percentage were prescribed metformin?

Run **ollama ps** in PowerShell to check model residency. To verify a fresh call, expand the Ollama detail under consecutive answers. Repeating the same question should show a new request reference with the same database result as long as the data and release policy are unchanged.

If a model request fails, retry a direct count or use Explorer. An unsupported response means the question cannot be resolved by these queries. It does not establish absence of data. Check the proposed interpretation, particularly the denominator, units and timing. The system cannot validate unrestricted research questions, causation, medical recommendations, or arbitrary time or subgroup filters. Keep identifiers out of questions. Model inference is local, bounded to two simultaneous calls, and time-limited. Only sanitized intent stems are cached.

## Reviewable longitudinal studies

Open Ask data on the loopback server. Select the intended dataset version. Try these in a new chat.

- How many people first started metformin between 2000 and 2020?
- How many patients were aged 65 or older at their first lisinopril prescription?
- What was the mean first HbA1c from 1900 through 2025?
- How many adults first started simvastatin between 2015 and 2020 by year?
- How many patients had lower HbA1c using the last reading within 90 days before first metformin and the reading closest to 6 months later within 30 days?

For a research plan, read the method, check the date anchor and select **Run this query**. The review runs no clinical aggregate. Only the confirmed plan runs SQL. A first event means the earliest recorded event over the entire selected version. Date and age filters apply after choosing that event. Diagnosis as a secondary filter can occur at any date. Adult means completed age of at least 18. Medication evidence is a mapped prescription. A before/after result is an observed association. It cannot prove a treatment effect.

Use **By year**, **By age band** or ask “What about 2019?” after a released plan. Age bands use completed years in ten-year intervals. Previous filters stay visible for review. You can also ask “What about 65 or older?” to replace the age filter. Each result runs against the same version. Drafts are dataset-bound, expire in 30 minutes, and are held in one server process. Restarting the service clears drafts. Run a single worker for this local demo.

The API accepts question, optional run_id for a reviewed proposal or context_id for follow-ups. Send the proposal title as question when confirming. The client cannot supply SQL or edit the server’s query plan. Study plans accept reviewed ingredient names, supported diagnosis and lab aliases, explicit SNOMED codes and known single-unit LOINC codes. Numeric thresholds for first measurements use the displayed lab unit. Integer calendar years are inclusive. Paired comparisons require a baseline lookback in days, a target month and a tolerance in days. Missing pairs are excluded, with ties and direction shown in the result. The comparison only describes patients with both measurements.

Before starting the API with an existing database, apply migrations once with the virtual environment active.

```powershell
python -c "from clinical_platform.db import connect,migrate; c=connect(); migrate(c); c.close()"
```

The read-only clinical query uses the cleaned tables. A separate internal write transaction records privacy partitions. Restrict the app database account and keep the internal table and backups inaccessible to researchers. If the guard blocks an analysis, widening the cohort might still produce a blocked result.
