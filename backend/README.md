# Clinical backend

From the repository root, activate your Python environment and set the import path before running the CLI or Uvicorn.

~~~powershell
$env:PYTHONPATH = "backend;."
python -m clinical_platform.cli ingest --dataset demo --data-folder examples/unseen --report demo.json
python -m uvicorn clinical_platform.api:app --host 127.0.0.1 --port 8000 --no-access-log
~~~

- [Pipeline](clinical_platform/pipeline.py) streams validated input. [Cleaning](clinical_platform/clean.py) handles clinical codes, units and dates.
- [Database access](clinical_platform/db.py) applies the SQL migrations and loads each version transactionally.
- [API](clinical_platform/api.py) authenticates requests and selects the dataset. Research and quality access use different credentials.
- [Chat](clinical_platform/chat.py) computes aggregates. [Ollama](clinical_platform/ollama_chat.py) interprets masked language and [the planner](clinical_platform/planner.py) validates study designs.
- [Disclosure checks](clinical_platform/disclosure.py) screen a proposed release against earlier answers. Patient records stay on the server.

Use the project-level tests directory for the full suite.
