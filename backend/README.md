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

## Researcher sign-in

Hexa AI supports one configured researcher account through RESEARCH_USERNAME and
RESEARCH_PASSWORD_HASH in the private .env file. The hash format is salt_hex:digest_hex,
using hashlib.scrypt with n=16384, r=8, p=1 and a random 16-byte salt.
The browser receives an HttpOnly, SameSite=Lax session cookie for eight hours.
Sessions are stored in the API process and expire on restart. Run one API worker
with this session store. Existing research and quality API tokens retain their roles.

Google sign-in requires GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET,
GOOGLE_REDIRECT_URI and a comma-separated GOOGLE_ALLOWED_EMAILS allowlist.
Register the exact redirect URI with a Google OAuth web application, for example
http://127.0.0.1:8000/auth/google/callback for local use. Only verified Google email
addresses on the researcher allowlist receive access. The button displays a setup
message until these settings are provided.
