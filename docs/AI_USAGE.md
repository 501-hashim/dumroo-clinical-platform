# AI assistance

Codex read the assignment and inspected CSV headers and aggregate clinical vocabularies. It authored the Python modules, SQL migration, tests, synthetic data generator and documentation. The drug catalog contains manually interpreted product descriptions and a smaller set of brand mappings. The metformin mapping was checked against DailyMed. No patient identifiers were sent to a terminology service. Independent terminology review is still needed for use beyond the hackathon.

Execution evidence is summarized in README.md. Synthetic tests verify the specified boundary cases. They do not establish regulatory compliance, production security or clinical validity.

Codex implemented the React research chat, bounded SQL filters, local intent model and synthetic tests. A local Ollama experiment timed out. The active classifier uses scikit-learn with synthetic question stems. The chat uses PostgreSQL aggregates for data and fixed wording for factual replies.

Ollama integration update. The GPU runner failed during initialization. Local CPU-mode Qwen 3 4B via /api/chat succeeded. Codex added the structured classification path, validation, React confirmation flow, tests and documentation. Ollama classifies masked question stems. PostgreSQL calculates the released facts.

Codex extended the aggregate chat with reviewed research plans, context, PostgreSQL event and lab analyses, disclosure safeguards and synthetic tests. Local Ollama classified masked requests for statistic, grouping and event. Conditions, thresholds, units and SQL were validated separately. Tests included live Edge interaction, local Qwen inference, synthetic cohorts and separate SQL checks on the cleaned clinical dataset. No patient-level records were sent to the model.

Added per-request inference evidence and removed the ordinary direct-intent bypass. Codex tested questions with the local Qwen model, compared independent patient and measurement aggregates with SQL, verified safeguards and exercised the app using Edge. Synthetic API tests mock the local model transport to cover repeat calls, blocked requests, invalid model output, denominator checks and outages. Evaluation failed initially on unrecognized cohort wording and a removed variable in the proposal path. Those defects were corrected and retested. Ambiguous reference groups can still trigger clarification.
