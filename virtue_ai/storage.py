from __future__ import annotations

from dataclasses import dataclass, field
from itertools import count
import re
from typing import Any, Dict, List, Type, TypeVar

from virtue_ai.models import (
    AgentStepTrace,
    CanonicalFacility,
    ClaimVerification,
    FacilityClaim,
    FacilityReadinessProfile,
    MedicalDesertCell,
    PlannerRecommendation,
    RawFacilityRecord,
    ReviewerDecision,
    VoiceCallResult,
    VoiceRun,
    VoiceVerificationProposal,
    VoiceVerificationTask,
)

ModelT = TypeVar("ModelT")


@dataclass
class InMemoryStore:
    raw_records: Dict[str, RawFacilityRecord] = field(default_factory=dict)
    canonical_facilities: Dict[str, CanonicalFacility] = field(default_factory=dict)
    row_to_canonical: Dict[str, str] = field(default_factory=dict)
    claims: Dict[str, FacilityClaim] = field(default_factory=dict)
    verifications: Dict[str, ClaimVerification] = field(default_factory=dict)
    readiness_profiles: Dict[str, FacilityReadinessProfile] = field(default_factory=dict)
    desert_cells: Dict[str, MedicalDesertCell] = field(default_factory=dict)
    recommendations: Dict[str, PlannerRecommendation] = field(default_factory=dict)
    traces: Dict[str, List[AgentStepTrace]] = field(default_factory=dict)
    voice_runs: Dict[str, VoiceRun] = field(default_factory=dict)
    voice_tasks: Dict[str, VoiceVerificationTask] = field(default_factory=dict)
    voice_call_results: Dict[str, VoiceCallResult] = field(default_factory=dict)
    voice_proposals: Dict[str, VoiceVerificationProposal] = field(default_factory=dict)
    reviewer_decisions: Dict[str, ReviewerDecision] = field(default_factory=dict)

    _id_counters: Dict[str, count] = field(
        default_factory=lambda: {
            "facility": count(1),
            "claim": count(1),
            "recommendation": count(1),
            "trace": count(1),
            "run": count(1),
            "task": count(1),
            "call": count(1),
            "proposal": count(1),
            "decision": count(1),
            "desert": count(1),
            "row": count(1),
        }
    )

    def next_id(self, prefix: str) -> str:
        if prefix not in self._id_counters:
            self._id_counters[prefix] = count(1)
        return f"{prefix}_{next(self._id_counters[prefix]):06d}"

    def reset_intelligence_outputs(self) -> None:
        self.canonical_facilities.clear()
        self.row_to_canonical.clear()
        self.claims.clear()
        self.verifications.clear()
        self.readiness_profiles.clear()
        self.desert_cells.clear()
        self.recommendations.clear()
        self.traces.clear()

    def list_facility_claims(self, canonical_id: str) -> List[FacilityClaim]:
        return [c for c in self.claims.values() if c.facility_canonical_id == canonical_id]

    def list_claims_by_ids(self, claim_ids: List[str]) -> List[FacilityClaim]:
        return [self.claims[cid] for cid in claim_ids if cid in self.claims]

    def list_tasks_for_facility(self, facility_id: str) -> List[VoiceVerificationTask]:
        return [t for t in self.voice_tasks.values() if t.facility_canonical_id == facility_id]

    def list_calls_for_task(self, task_id: str) -> List[VoiceCallResult]:
        return [c for c in self.voice_call_results.values() if c.task_id == task_id]

    def list_proposals_for_claims(self, claim_ids: List[str]) -> List[VoiceVerificationProposal]:
        claim_set = set(claim_ids)
        return [p for p in self.voice_proposals.values() if p.claim_id in claim_set]

    def to_serializable(self) -> Dict[str, Any]:
        return {
            "raw_records": {k: v.model_dump(mode="json") for k, v in self.raw_records.items()},
            "canonical_facilities": {k: v.model_dump(mode="json") for k, v in self.canonical_facilities.items()},
            "row_to_canonical": dict(self.row_to_canonical),
            "claims": {k: v.model_dump(mode="json") for k, v in self.claims.items()},
            "verifications": {k: v.model_dump(mode="json") for k, v in self.verifications.items()},
            "readiness_profiles": {k: v.model_dump(mode="json") for k, v in self.readiness_profiles.items()},
            "desert_cells": {k: v.model_dump(mode="json") for k, v in self.desert_cells.items()},
            "recommendations": {k: v.model_dump(mode="json") for k, v in self.recommendations.items()},
            "traces": {
                k: [item.model_dump(mode="json") for item in items]
                for k, items in self.traces.items()
            },
            "voice_runs": {k: v.model_dump(mode="json") for k, v in self.voice_runs.items()},
            "voice_tasks": {k: v.model_dump(mode="json") for k, v in self.voice_tasks.items()},
            "voice_call_results": {k: v.model_dump(mode="json") for k, v in self.voice_call_results.items()},
            "voice_proposals": {k: v.model_dump(mode="json") for k, v in self.voice_proposals.items()},
            "reviewer_decisions": {k: v.model_dump(mode="json") for k, v in self.reviewer_decisions.items()},
        }

    def load_serializable(self, payload: Dict[str, Any]) -> None:
        self.raw_records = self._restore_model_dict(payload.get("raw_records", {}), RawFacilityRecord)
        self.canonical_facilities = self._restore_model_dict(payload.get("canonical_facilities", {}), CanonicalFacility)
        self.row_to_canonical = dict(payload.get("row_to_canonical", {}))
        self.claims = self._restore_model_dict(payload.get("claims", {}), FacilityClaim)
        self.verifications = self._restore_model_dict(payload.get("verifications", {}), ClaimVerification)
        self.readiness_profiles = self._restore_model_dict(payload.get("readiness_profiles", {}), FacilityReadinessProfile)
        self.desert_cells = self._restore_model_dict(payload.get("desert_cells", {}), MedicalDesertCell)
        self.recommendations = self._restore_model_dict(payload.get("recommendations", {}), PlannerRecommendation)
        self.traces = {
            key: [AgentStepTrace.model_validate(item) for item in items]
            for key, items in payload.get("traces", {}).items()
        }
        self.voice_runs = self._restore_model_dict(payload.get("voice_runs", {}), VoiceRun)
        self.voice_tasks = self._restore_model_dict(payload.get("voice_tasks", {}), VoiceVerificationTask)
        self.voice_call_results = self._restore_model_dict(payload.get("voice_call_results", {}), VoiceCallResult)
        self.voice_proposals = self._restore_model_dict(payload.get("voice_proposals", {}), VoiceVerificationProposal)
        self.reviewer_decisions = self._restore_model_dict(payload.get("reviewer_decisions", {}), ReviewerDecision)
        self._reset_counters_from_keys()

    def _restore_model_dict(self, raw: Dict[str, Any], model: Type[ModelT]) -> Dict[str, ModelT]:
        return {key: model.model_validate(value) for key, value in raw.items()}

    def _reset_counters_from_keys(self) -> None:
        mapping = {
            "facility": list(self.canonical_facilities.keys()),
            "claim": list(self.claims.keys()),
            "recommendation": list(self.recommendations.keys()),
            "trace": list(self.traces.keys()),
            "run": list(self.voice_runs.keys()),
            "task": list(self.voice_tasks.keys()),
            "call": list(self.voice_call_results.keys()),
            "proposal": list(self.voice_proposals.keys()),
            "decision": list(self.reviewer_decisions.keys()),
            "desert": list(self.desert_cells.keys()),
            "row": list(self.raw_records.keys()),
        }
        for prefix, keys in mapping.items():
            max_index = 0
            pattern = re.compile(rf"^{prefix}_(\d+)$")
            for key in keys:
                match = pattern.match(key)
                if not match:
                    continue
                max_index = max(max_index, int(match.group(1)))
            self._id_counters[prefix] = count(max_index + 1)
