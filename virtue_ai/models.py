from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Dict, List, Optional

from pydantic import BaseModel, Field


class OrganizationType(str, Enum):
    FACILITY = "facility"
    NGO = "ngo"


class ClaimType(str, Enum):
    PROCEDURE = "procedure"
    EQUIPMENT = "equipment"
    CAPABILITY = "capability"
    SPECIALTY = "specialty"
    INFRASTRUCTURE = "infrastructure"


class VerificationStatus(str, Enum):
    VERIFIED = "verified"
    WEAK_EVIDENCE = "weak_evidence"
    SUSPICIOUS = "suspicious"
    CONFLICTING = "conflicting"
    UNVERIFIABLE = "unverifiable"


class SuspicionFlag(str, Enum):
    METADATA_LEAKAGE = "metadata_leakage"
    VAGUE_CLAIM = "vague_claim"
    OVERCLAIM = "overclaim"
    STALE_SOURCE = "stale_source"
    CONTRADICTION = "contradiction"
    SPECIALTY_PROCEDURE_MISMATCH = "specialty_procedure_mismatch"


class ClaimCitation(BaseModel):
    source_row_id: str
    source_url: str
    evidence_snippet: str


class AgentStepTrace(BaseModel):
    step_id: str
    trace_id: str
    name: str
    input_refs: List[str] = Field(default_factory=list)
    output_summary: str
    created_at: datetime


class RawFacilityRecord(BaseModel):
    row_id: str
    source_url: str
    name: str
    organization_type: OrganizationType
    pk_unique_id: Optional[str] = None
    content_table_id: Optional[str] = None
    phone_numbers: List[str] = Field(default_factory=list)
    official_website: Optional[str] = None
    websites: List[str] = Field(default_factory=list)
    description: Optional[str] = None
    address_city: Optional[str] = None
    address_state_or_region: Optional[str] = None
    address_country: Optional[str] = None
    specialties: List[str] = Field(default_factory=list)
    procedure: List[str] = Field(default_factory=list)
    equipment: List[str] = Field(default_factory=list)
    capability: List[str] = Field(default_factory=list)


class CanonicalFacility(BaseModel):
    canonical_id: str
    name: str
    organization_type: OrganizationType
    city: Optional[str] = None
    state_or_region: Optional[str] = None
    country: Optional[str] = None
    phone_numbers: List[str] = Field(default_factory=list)
    source_rows: List[str] = Field(default_factory=list)


class FacilityClaim(BaseModel):
    claim_id: str
    facility_canonical_id: str
    claim_type: ClaimType
    claim_text: str
    normalized_term: str
    value: Optional[float] = None
    unit: Optional[str] = None
    evidence_snippet: str
    source_url: str
    source_row_id: str
    extract_confidence: float


class ClaimVerification(BaseModel):
    claim_id: str
    verification_status: VerificationStatus
    verification_confidence: float
    suspicion_flags: List[SuspicionFlag] = Field(default_factory=list)
    contradicting_claim_ids: List[str] = Field(default_factory=list)
    reasoning: List[str] = Field(default_factory=list)
    risk_tags: List[str] = Field(default_factory=list)
    risk_impact_score: float = 0.0
    verified_at: datetime


class FacilityReadinessProfile(BaseModel):
    facility_canonical_id: str
    specialties_verified: List[str] = Field(default_factory=list)
    capabilities_verified: List[str] = Field(default_factory=list)
    critical_capability_score: float
    data_completeness_score: float
    risk_score: float = 0.0
    risk_level: str = "low"
    risk_reasoning: List[str] = Field(default_factory=list)
    call_to_action: List[str] = Field(default_factory=list)
    claim_reasoning: Dict[str, List[str]] = Field(default_factory=dict)
    last_verified_at: datetime


class MedicalDesertCell(BaseModel):
    geo_cell_id: str
    specialty: str
    demand_proxy_score: float
    supply_confidence_score: float
    desert_severity: float
    nearest_verified_facilities: List[str] = Field(default_factory=list)


class PlannerRecommendation(BaseModel):
    recommendation_id: str
    question: str
    actions: List[str]
    priority: str
    estimated_impact: str
    citations: List[ClaimCitation] = Field(default_factory=list)
    agent_trace_id: str


class ClaimReasoningItem(BaseModel):
    claim_id: str
    claim_text: str
    verification_status: VerificationStatus
    verification_confidence: float
    risk_impact_score: float
    risk_tags: List[str] = Field(default_factory=list)
    reasoning: List[str] = Field(default_factory=list)
    citations: List[ClaimCitation] = Field(default_factory=list)


class DashboardFacilityCard(BaseModel):
    facility_id: str
    facility_name: str
    location: str
    risk_score: float
    risk_level: str
    risk_reasoning: List[str] = Field(default_factory=list)
    call_to_action: List[str] = Field(default_factory=list)
    readiness_score: float
    claim_reasoning: List[ClaimReasoningItem] = Field(default_factory=list)


class DashboardOverview(BaseModel):
    generated_at: datetime
    summary: Dict[str, int] = Field(default_factory=dict)
    facilities: List[DashboardFacilityCard] = Field(default_factory=list)


class VoiceTaskStatus(str, Enum):
    PENDING_APPROVAL = "pending_approval"
    APPROVED = "approved"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    PENDING_RETRY = "pending_retry"
    PENDING_MANUAL_FOLLOWUP = "pending_manual_followup"


class CallOutcome(str, Enum):
    COMPLETED = "completed"
    NO_ANSWER = "no_answer"
    FAILED = "failed"
    REFUSED = "refused"


class ProposedClaimStatus(str, Enum):
    VERIFIED = "verified"
    CONFLICTING = "conflicting"
    UNVERIFIABLE = "unverifiable"


class ProposalLifecycleStatus(str, Enum):
    PENDING_REVIEW = "pending_review"
    RESOLVED = "resolved"


class ReviewerDecisionType(str, Enum):
    APPROVE = "approve"
    REJECT = "reject"


class VoiceVerificationTask(BaseModel):
    task_id: str
    run_id: str
    facility_canonical_id: str
    claim_ids: List[str]
    priority: str
    contact_number: str
    script: str
    evidence_refs: List[str]
    status: VoiceTaskStatus
    retry_count: int = 0
    max_retries: int = 2
    created_at: datetime


class VoiceCallResult(BaseModel):
    call_id: str
    task_id: str
    started_at: datetime
    ended_at: datetime
    outcome: CallOutcome
    transcript: str
    audio_uri: Optional[str] = None
    agent_confidence: float


class VoiceVerificationProposal(BaseModel):
    proposal_id: str
    claim_id: str
    proposed_status: ProposedClaimStatus
    rationale: str
    supporting_call_ids: List[str]
    status: ProposalLifecycleStatus = ProposalLifecycleStatus.PENDING_REVIEW
    created_at: datetime


class ReviewerDecision(BaseModel):
    decision_id: str
    proposal_id: str
    reviewer_id: str
    decision: ReviewerDecisionType
    comment: Optional[str] = None
    decided_at: datetime


class VoiceRun(BaseModel):
    run_id: str
    manual_trigger: bool
    timezone: str
    created_at: datetime
    selected_claim_ids: List[str]
    task_ids: List[str]
