from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

from fastapi import Depends, FastAPI, HTTPException, Request
from pydantic import BaseModel, Field

from virtue_ai.auth import ApiKeyAuth
from virtue_ai.databricks_adapter import DatabricksAdapter
from virtue_ai.documents import DocumentExtractionPreview, DocumentParser
from virtue_ai.models import (
    CallOutcome,
    OrganizationType,
    RawFacilityRecord,
    ReviewerDecisionType,
)
from virtue_ai.pipeline import IntelligenceEngine
from virtue_ai.persistence import JsonPersistence
from virtue_ai.routing import ReferralPlanner
from virtue_ai.storage import InMemoryStore
from virtue_ai.voice import VoiceVerificationService


class IngestCsvRequest(BaseModel):
    csv_path: str


class CompatibilityMatrixRequest(BaseModel):
    matrix_path: str


class PlannerQueryRequest(BaseModel):
    question: str
    top_k: int = 5


class ReferralPlanRequest(BaseModel):
    need: str
    origin_lat: float
    origin_lng: float
    top_k: int = 5


class VoiceRunRequest(BaseModel):
    manual_trigger: bool = False
    run_at: Optional[datetime] = None


class DocumentParseRequest(BaseModel):
    file_paths: List[str]
    ingest_into_store: bool = False


class ApproveTaskRequest(BaseModel):
    reviewer_id: str = Field(description="Reviewer approving this outbound call task")


class ExecuteCallRequest(BaseModel):
    outcome: CallOutcome
    transcript: str = ""
    agent_confidence: float = 0.5
    audio_uri: Optional[str] = None


class ProposalDecisionRequest(BaseModel):
    reviewer_id: str
    decision: ReviewerDecisionType
    comment: Optional[str] = None


def _records_from_document_preview(
    preview: dict,
    file_paths: List[str],
    store: InMemoryStore,
) -> List[RawFacilityRecord]:
    facilities = preview.get("organization_extraction", {}).get("facilities", []) or []
    claims = preview.get("claims_preview", {}) or {}
    procedure_claims = claims.get("procedure", []) or []
    equipment_claims = claims.get("equipment", []) or []
    capability_claims = claims.get("capability", []) or []

    if not facilities:
        facilities = [Path(file_path).stem.replace("_", " ").strip() for file_path in file_paths]

    records: List[RawFacilityRecord] = []
    for index, name in enumerate(facilities):
        source_path = file_paths[min(index, len(file_paths) - 1)]
        records.append(
            RawFacilityRecord(
                row_id=store.next_id("row"),
                source_url=f"file://{source_path}",
                name=name,
                organization_type=OrganizationType.FACILITY,
                procedure=procedure_claims[:20],
                equipment=equipment_claims[:20],
                capability=capability_claims[:30],
            )
        )
    return records


def create_app() -> FastAPI:
    auth = ApiKeyAuth()

    def require_api_key(request: Request) -> None:
        auth.guard(request)

    app = FastAPI(
        title="Virtue Foundation Agentic Healthcare Intelligence Layer",
        version="0.1.0",
        summary="Hackathon MVP, Databricks-first architecture scaffold with monthly voice verification",
        dependencies=[Depends(require_api_key)],
    )

    store = InMemoryStore()
    engine = IntelligenceEngine(store)
    voice_service = VoiceVerificationService(store)
    routing = ReferralPlanner(store)
    parser = DocumentParser()
    extraction_preview = DocumentExtractionPreview()
    persistence = JsonPersistence()
    databricks = DatabricksAdapter()
    persistence.load(store)

    @app.get("/health")
    def health() -> Dict[str, str]:
        return {"status": "ok"}

    @app.post("/intelligence/ingest-csv")
    def ingest_csv(payload: IngestCsvRequest) -> Dict[str, int]:
        try:
            records = engine.ingest_csv(payload.csv_path)
            persistence.save(store)
            return {"records_ingested": records}
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Failed to ingest CSV: {exc}") from exc

    @app.post("/intelligence/compatibility-matrix")
    def load_compatibility_matrix(payload: CompatibilityMatrixRequest) -> Dict[str, int]:
        try:
            loaded_rules = engine.load_compatibility_matrix(payload.matrix_path)
            persistence.save(store)
            return {"rules_loaded": loaded_rules}
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Failed to load matrix: {exc}") from exc

    @app.post("/intelligence/build")
    def build_intelligence() -> Dict[str, int]:
        if not store.raw_records:
            raise HTTPException(status_code=400, detail="No records available. Ingest data first.")
        result = engine.run_full_pipeline()
        persistence.save(store)
        return result

    @app.post("/documents/parse-extract")
    def parse_extract_documents(payload: DocumentParseRequest) -> dict:
        if not payload.file_paths:
            raise HTTPException(status_code=400, detail="No file paths provided")
        try:
            parsed = parser.parse_paths(payload.file_paths)
            preview = extraction_preview.summarize(parsed)
            ingested_records = 0
            if payload.ingest_into_store:
                records = _records_from_document_preview(preview, payload.file_paths, store)
                ingested_records = engine.ingest_records(records)
                persistence.save(store)
            return {
                "documents_parsed": len(parsed),
                "preview": preview,
                "records_ingested": ingested_records,
            }
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Failed to parse documents: {exc}") from exc

    @app.get("/intelligence/readiness/{facility_id}")
    def get_readiness(facility_id: str):
        profile = store.readiness_profiles.get(facility_id)
        if not profile:
            raise HTTPException(status_code=404, detail="Facility readiness profile not found")
        return profile

    @app.get("/map/deserts")
    def get_deserts() -> List[dict]:
        return [cell.model_dump() for cell in store.desert_cells.values()]

    @app.get("/dashboard/overview")
    def dashboard_overview(top_n_claims: int = 3) -> dict:
        if not store.readiness_profiles:
            raise HTTPException(status_code=400, detail="Intelligence pipeline not built yet.")
        overview = engine.get_dashboard_overview(top_n_claims=top_n_claims)
        return overview.model_dump()

    @app.get("/dashboard/facilities/{facility_id}")
    def dashboard_facility(facility_id: str, top_n_claims: int = 5) -> dict:
        if not store.readiness_profiles:
            raise HTTPException(status_code=400, detail="Intelligence pipeline not built yet.")
        try:
            card = engine.get_dashboard_facility(facility_id, top_n_claims=top_n_claims)
            return card.model_dump()
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/planner/query")
    def planner_query(payload: PlannerQueryRequest) -> dict:
        recommendation, traces = engine.planner_query(payload.question, top_k=payload.top_k)
        persistence.save(store)
        return {
            "recommendation": recommendation.model_dump(),
            "traces": [trace.model_dump() for trace in traces],
        }

    @app.post("/planner/referral-plan")
    def planner_referral_plan(payload: ReferralPlanRequest) -> dict:
        if not store.readiness_profiles:
            raise HTTPException(status_code=400, detail="Intelligence pipeline not built yet.")
        return routing.build_plan(
            need=payload.need,
            origin_lat=payload.origin_lat,
            origin_lng=payload.origin_lng,
            top_k=payload.top_k,
        )

    @app.get("/explanations/recommendations/{recommendation_id}")
    def get_recommendation_explanation(recommendation_id: str) -> dict:
        recommendation = store.recommendations.get(recommendation_id)
        if not recommendation:
            raise HTTPException(status_code=404, detail="Recommendation not found")
        trace = store.traces.get(recommendation.agent_trace_id, [])
        return {
            "recommendation": recommendation.model_dump(),
            "step_level_trace": [item.model_dump() for item in trace],
        }

    # Required voice endpoints
    @app.post("/voice-verification/runs")
    def create_voice_run(payload: VoiceRunRequest) -> dict:
        try:
            run = voice_service.create_monthly_run(
                manual_trigger=payload.manual_trigger,
                run_at=payload.run_at,
            )
            persistence.save(store)
            return run.model_dump()
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/voice-verification/tasks/{task_id}")
    def get_voice_task(task_id: str) -> dict:
        try:
            task = voice_service.get_task(task_id)
            return task.model_dump()
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/voice-verification/proposals/{proposal_id}/decision")
    def apply_proposal_decision(proposal_id: str, payload: ProposalDecisionRequest) -> dict:
        try:
            decision = voice_service.apply_reviewer_decision(
                proposal_id=proposal_id,
                reviewer_id=payload.reviewer_id,
                decision=payload.decision,
                comment=payload.comment,
            )
            persistence.save(store)
            return decision.model_dump()
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/voice-verification/facilities/{facility_id}/history")
    def get_facility_voice_history(facility_id: str) -> dict:
        if facility_id not in store.canonical_facilities:
            raise HTTPException(status_code=404, detail="Facility not found")
        return voice_service.facility_history(facility_id)

    # Extra workflow endpoints for human-in-loop queue control and call execution
    @app.post("/voice-verification/tasks/{task_id}/approve")
    def approve_task(task_id: str, payload: ApproveTaskRequest) -> dict:
        _ = payload.reviewer_id  # retained for audit extensions
        try:
            task = voice_service.approve_task(task_id)
            persistence.save(store)
            return task.model_dump()
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/voice-verification/tasks/{task_id}/execute-call")
    def execute_call(task_id: str, payload: ExecuteCallRequest) -> dict:
        try:
            call = voice_service.execute_call(
                task_id=task_id,
                outcome=payload.outcome,
                transcript=payload.transcript,
                agent_confidence=payload.agent_confidence,
                audio_uri=payload.audio_uri,
            )
            task = voice_service.get_task(task_id)
            persistence.save(store)
            return {
                "call": call.model_dump(),
                "task": task.model_dump(),
            }
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/databricks/health")
    def databricks_health() -> dict:
        return databricks.health()

    @app.post("/databricks/sync")
    def databricks_sync() -> dict:
        return databricks.sync_store(store)

    @app.post("/persistence/save")
    def persist_save() -> dict:
        persistence.save(store)
        return {"saved": True}

    @app.post("/persistence/load")
    def persist_load() -> dict:
        loaded = persistence.load(store)
        return {"loaded": loaded}

    return app


app = create_app()
