from __future__ import annotations

from datetime import datetime
from typing import Dict, List, Optional
from zoneinfo import ZoneInfo

from virtue_ai.models import (
    CallOutcome,
    ProposedClaimStatus,
    ProposalLifecycleStatus,
    ReviewerDecision,
    ReviewerDecisionType,
    VerificationStatus,
    VoiceCallResult,
    VoiceRun,
    VoiceTaskStatus,
    VoiceVerificationProposal,
    VoiceVerificationTask,
)
from virtue_ai.pipeline import HIGH_ACUITY_TERMS
from virtue_ai.storage import InMemoryStore


class VoiceVerificationService:
    def __init__(self, store: InMemoryStore, timezone_name: str = "Africa/Accra") -> None:
        self.store = store
        self.timezone_name = timezone_name

    def create_monthly_run(self, manual_trigger: bool = False, run_at: Optional[datetime] = None) -> VoiceRun:
        run_time = run_at or datetime.now(tz=ZoneInfo(self.timezone_name))
        if run_time.tzinfo is None:
            run_time = run_time.replace(tzinfo=ZoneInfo(self.timezone_name))

        if not manual_trigger and run_time.day > 7:
            raise ValueError("Monthly run allowed only in first week unless manual_trigger is true")

        selected_claim_ids = self._select_high_risk_claims()

        run_id = self.store.next_id("run")
        task_ids: List[str] = []
        grouped = self._group_claims_by_facility(selected_claim_ids)
        for facility_id, claim_ids in grouped.items():
            facility = self.store.canonical_facilities.get(facility_id)
            if not facility or not facility.phone_numbers:
                continue

            contact = facility.phone_numbers[0]
            script = self._build_script(facility_id, claim_ids)
            evidence_refs = [f"claim:{claim_id}" for claim_id in claim_ids]
            task = VoiceVerificationTask(
                task_id=self.store.next_id("task"),
                run_id=run_id,
                facility_canonical_id=facility_id,
                claim_ids=claim_ids,
                priority="high",
                contact_number=contact,
                script=script,
                evidence_refs=evidence_refs,
                status=VoiceTaskStatus.PENDING_APPROVAL,
                created_at=run_time,
            )
            self.store.voice_tasks[task.task_id] = task
            task_ids.append(task.task_id)

        run = VoiceRun(
            run_id=run_id,
            manual_trigger=manual_trigger,
            timezone=self.timezone_name,
            created_at=run_time,
            selected_claim_ids=selected_claim_ids,
            task_ids=task_ids,
        )
        self.store.voice_runs[run_id] = run
        return run

    def approve_task(self, task_id: str) -> VoiceVerificationTask:
        task = self._get_task(task_id)
        if task.status not in {VoiceTaskStatus.PENDING_APPROVAL, VoiceTaskStatus.PENDING_RETRY}:
            raise ValueError(f"Task {task_id} cannot be approved in status {task.status}")
        task.status = VoiceTaskStatus.APPROVED
        self.store.voice_tasks[task_id] = task
        return task

    def execute_call(
        self,
        task_id: str,
        outcome: CallOutcome,
        transcript: str,
        agent_confidence: float,
        audio_uri: Optional[str] = None,
    ) -> VoiceCallResult:
        task = self._get_task(task_id)
        if task.status != VoiceTaskStatus.APPROVED:
            raise ValueError("Task must be approved before outbound call execution")

        task.status = VoiceTaskStatus.IN_PROGRESS
        self.store.voice_tasks[task_id] = task

        started_at = datetime.now(tz=ZoneInfo(self.timezone_name))
        ended_at = datetime.now(tz=ZoneInfo(self.timezone_name))

        call = VoiceCallResult(
            call_id=self.store.next_id("call"),
            task_id=task_id,
            started_at=started_at,
            ended_at=ended_at,
            outcome=outcome,
            transcript=transcript,
            audio_uri=audio_uri,
            agent_confidence=agent_confidence,
        )
        self.store.voice_call_results[call.call_id] = call

        if outcome in {CallOutcome.NO_ANSWER, CallOutcome.FAILED}:
            task.retry_count += 1
            if task.retry_count > task.max_retries:
                task.status = VoiceTaskStatus.PENDING_MANUAL_FOLLOWUP
            else:
                task.status = VoiceTaskStatus.PENDING_RETRY
        else:
            task.status = VoiceTaskStatus.COMPLETED

        self.store.voice_tasks[task_id] = task

        proposals = self.generate_proposals(call)
        for proposal in proposals:
            self.store.voice_proposals[proposal.proposal_id] = proposal

        return call

    def generate_proposals(self, call: VoiceCallResult) -> List[VoiceVerificationProposal]:
        task = self._get_task(call.task_id)
        if call.outcome in {CallOutcome.NO_ANSWER, CallOutcome.FAILED, CallOutcome.REFUSED}:
            return []

        proposals: List[VoiceVerificationProposal] = []
        for claim_id in task.claim_ids:
            status = self._proposed_status_from_transcript(call.transcript)
            rationale = (
                "Call transcript indicates capability is confirmed by facility representative"
                if status == ProposedClaimStatus.VERIFIED
                else "Call transcript indicates capability mismatch or unresolved evidence"
            )

            proposals.append(
                VoiceVerificationProposal(
                    proposal_id=self.store.next_id("proposal"),
                    claim_id=claim_id,
                    proposed_status=status,
                    rationale=rationale,
                    supporting_call_ids=[call.call_id],
                    status=ProposalLifecycleStatus.PENDING_REVIEW,
                    created_at=datetime.now(tz=ZoneInfo(self.timezone_name)),
                )
            )
        return proposals

    def apply_reviewer_decision(
        self,
        proposal_id: str,
        reviewer_id: str,
        decision: ReviewerDecisionType,
        comment: Optional[str] = None,
    ) -> ReviewerDecision:
        proposal = self.store.voice_proposals.get(proposal_id)
        if not proposal:
            raise ValueError(f"Proposal {proposal_id} not found")
        if proposal.status != ProposalLifecycleStatus.PENDING_REVIEW:
            raise ValueError("Proposal already resolved")

        reviewer_decision = ReviewerDecision(
            decision_id=self.store.next_id("decision"),
            proposal_id=proposal_id,
            reviewer_id=reviewer_id,
            decision=decision,
            comment=comment,
            decided_at=datetime.now(tz=ZoneInfo(self.timezone_name)),
        )
        self.store.reviewer_decisions[reviewer_decision.decision_id] = reviewer_decision

        if decision == ReviewerDecisionType.APPROVE:
            verification = self.store.verifications.get(proposal.claim_id)
            if verification:
                if proposal.proposed_status == ProposedClaimStatus.VERIFIED:
                    verification.verification_status = VerificationStatus.VERIFIED
                    verification.verification_confidence = max(verification.verification_confidence, 0.8)
                elif proposal.proposed_status == ProposedClaimStatus.CONFLICTING:
                    verification.verification_status = VerificationStatus.CONFLICTING
                    verification.verification_confidence = min(verification.verification_confidence, 0.4)
                else:
                    verification.verification_status = VerificationStatus.UNVERIFIABLE
                self.store.verifications[proposal.claim_id] = verification

        proposal.status = ProposalLifecycleStatus.RESOLVED
        self.store.voice_proposals[proposal_id] = proposal
        return reviewer_decision

    def get_task(self, task_id: str) -> VoiceVerificationTask:
        return self._get_task(task_id)

    def facility_history(self, facility_id: str) -> Dict[str, object]:
        tasks = self.store.list_tasks_for_facility(facility_id)
        task_ids = [task.task_id for task in tasks]
        calls = [
            call
            for call in self.store.voice_call_results.values()
            if call.task_id in task_ids
        ]

        claim_ids: List[str] = []
        for task in tasks:
            claim_ids.extend(task.claim_ids)
        proposals = self.store.list_proposals_for_claims(claim_ids)
        proposal_ids = {proposal.proposal_id for proposal in proposals}
        decisions = [
            decision
            for decision in self.store.reviewer_decisions.values()
            if decision.proposal_id in proposal_ids
        ]

        claim_statuses = {
            claim_id: self.store.verifications[claim_id].verification_status.value
            for claim_id in claim_ids
            if claim_id in self.store.verifications
        }

        return {
            "facility_id": facility_id,
            "tasks": [task.model_dump() for task in tasks],
            "calls": [call.model_dump() for call in calls],
            "proposals": [proposal.model_dump() for proposal in proposals],
            "decisions": [decision.model_dump() for decision in decisions],
            "claim_statuses": claim_statuses,
        }

    def _select_high_risk_claims(self) -> List[str]:
        claim_ids: List[str] = []
        for claim_id, verification in self.store.verifications.items():
            if verification.verification_status not in {
                VerificationStatus.SUSPICIOUS,
                VerificationStatus.CONFLICTING,
            }:
                continue
            claim = self.store.claims.get(claim_id)
            if not claim:
                continue
            lowered = claim.claim_text.lower()
            if any(term in lowered for term in HIGH_ACUITY_TERMS):
                claim_ids.append(claim_id)
        return claim_ids

    def _group_claims_by_facility(self, claim_ids: List[str]) -> Dict[str, List[str]]:
        grouped: Dict[str, List[str]] = {}
        for claim_id in claim_ids:
            claim = self.store.claims.get(claim_id)
            if not claim:
                continue
            grouped.setdefault(claim.facility_canonical_id, []).append(claim_id)
        return grouped

    def _build_script(self, facility_id: str, claim_ids: List[str]) -> str:
        facility = self.store.canonical_facilities[facility_id]
        questions: List[str] = [
            "Disclosure: We are verifying healthcare capability data for monthly quality assurance with human review.",
            f"Can you confirm that this is {facility.name}?",
        ]
        for claim_id in claim_ids:
            claim = self.store.claims[claim_id]
            questions.append(f"Please confirm whether your facility currently provides: {claim.claim_text}")
        questions.append("Do you consent to this verification record being used for healthcare coordination?")
        return "\n".join(questions)

    def _proposed_status_from_transcript(self, transcript: str) -> ProposedClaimStatus:
        text = transcript.lower()
        if any(token in text for token in {"yes", "confirmed", "available", "we provide", "currently offer"}):
            return ProposedClaimStatus.VERIFIED
        if any(token in text for token in {"no", "not available", "discontinued", "do not provide"}):
            return ProposedClaimStatus.CONFLICTING
        return ProposedClaimStatus.UNVERIFIABLE

    def _get_task(self, task_id: str) -> VoiceVerificationTask:
        task = self.store.voice_tasks.get(task_id)
        if not task:
            raise ValueError(f"Task {task_id} not found")
        return task
