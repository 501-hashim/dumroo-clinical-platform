# PostgreSQL

Start PostgreSQL from the repository root with `docker compose up -d db`. The root Compose file reads the local .env and preserves the PostgreSQL volume across restarts.

| Migration | Purpose |
| --- | --- |
| [001.sql](migrations/001.sql) | Versioned clinical tables, dataset-scoped keys, ingestion runs, audit and query indexes |
| [002.sql](migrations/002.sql) | Private disclosure partitions for checking overlaps between released cohorts |

Ingestion applies pending migrations in filename order under a transaction lock. Existing databases can be upgraded from the repository root with the virtual environment active.

```powershell
$env:PYTHONPATH = "backend;."
python -c "from clinical_platform.db import connect,migrate; c=connect(); migrate(c); c.close()"
```

Keep the application database and backups private. Only the backend should access partition labels and pseudonyms. The research API exposes approved aggregates. Use a dedicated test database for TEST_DATABASE_URL.
