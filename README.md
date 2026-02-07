# Virtue Foundation Agentic Healthcare Intelligence Layer (Hackathon MVP)

Databricks-first architecture scaffold implemented as a runnable FastAPI service in this repo, with:

- Ingestion and normalization for facility/NGO records.
- Identity resolution to canonical facilities.
- Claim extraction for `procedure`, `equipment`, `capability`, and `specialty`.
- High-precision claim verification with suspicious/incomplete detection.
- Facility readiness profiling and medical desert scoring.
- Planner query endpoint with row-level citations and step-level traces.
- Monthly human-in-loop voice verification workflow (ElevenLabs adapter surface).

## Run

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install fastapi uvicorn pydantic pytest httpx
python main.py
```

Service: `http://localhost:8000`

## Key Endpoints

- `POST /intelligence/ingest-csv`
- `POST /intelligence/compatibility-matrix`
- `POST /intelligence/build`
- `POST /documents/parse-extract` (PDF/DOCX/HTML/TXT parsing + extraction preview, optional ingest)
- `POST /planner/query`
- `POST /planner/referral-plan` (need + origin lat/lng -> referral steps + estimated travel minutes)
- `GET /map/deserts`
- `GET /dashboard/overview`
- `GET /dashboard/facilities/{facility_id}`
- `GET /explanations/recommendations/{recommendation_id}`
- `GET /databricks/health`
- `POST /databricks/sync` (local snapshot + Databricks connectivity validation)
- `POST /persistence/save`
- `POST /persistence/load`

Required voice endpoints:

- `POST /voice-verification/runs`
- `GET /voice-verification/tasks/{task_id}`
- `POST /voice-verification/proposals/{proposal_id}/decision`
- `GET /voice-verification/facilities/{facility_id}/history`

Human-in-loop support endpoints:

- `POST /voice-verification/tasks/{task_id}/approve`
- `POST /voice-verification/tasks/{task_id}/execute-call`

## Notes

- Monthly voice run defaults to `Africa/Accra` and first week constraint unless `manual_trigger=true`.
- Claim status changes are reviewer-gated (no automatic mutation without decision approval).
- Failed/no-answer calls use bounded retries then move to `pending_manual_followup`.
- API key protection is available via env vars:
  - `VIRTUE_REQUIRE_API_KEY=true`
  - `VIRTUE_API_KEY=<your-key>`
- Specialty/procedure compatibility matrix can be loaded before build:
  - Long CSV/JSON format fields: `specialty`, `procedure_term`, `compatibility_score` (0-1), optional `risk_penalty_if_mismatch`, `rationale`.
  - Wide CSV format supported: first column specialty, remaining columns procedure terms with score values.
  - Starter template included at `data/compatibility_matrix_template.csv`.
