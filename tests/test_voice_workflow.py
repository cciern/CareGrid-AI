from virtue_ai.models import (
    CallOutcome,
    OrganizationType,
    RawFacilityRecord,
    ReviewerDecisionType,
    VerificationStatus,
    VoiceTaskStatus,
)
from virtue_ai.pipeline import IntelligenceEngine
from virtue_ai.storage import InMemoryStore
from virtue_ai.voice import VoiceVerificationService


def _build_system():
    store = InMemoryStore()
    engine = IntelligenceEngine(store)
    voice = VoiceVerificationService(store)

    records = [
        RawFacilityRecord(
            row_id="r1",
            source_url="https://facebook.com/facility-highrisk",
            name="High Risk Hospital",
            organization_type=OrganizationType.FACILITY,
            pk_unique_id="1",
            phone_numbers=["+233500010001"],
            address_city="Accra",
            address_country="Ghana",
            capability=["Provides emergency surgery and ICU services"],
            specialties=[],
            procedure=[],
            equipment=[],
        ),
        RawFacilityRecord(
            row_id="r2",
            source_url="https://facebook.com/facility-lowrisk",
            name="Low Risk Clinic",
            organization_type=OrganizationType.FACILITY,
            pk_unique_id="2",
            phone_numbers=["+233500010002"],
            address_city="Accra",
            address_country="Ghana",
            capability=["Phone: +233500010002, currently closed"],
            specialties=[],
            procedure=[],
            equipment=[],
        ),
    ]
    engine.ingest_records(records)
    engine.run_full_pipeline()
    return store, engine, voice


def test_task_selection_and_script_grounding_high_risk_only():
    store, _, voice = _build_system()

    run = voice.create_monthly_run(manual_trigger=True)

    assert run.task_ids
    assert len(run.task_ids) == 1

    task = store.voice_tasks[run.task_ids[0]]
    assert task.status == VoiceTaskStatus.PENDING_APPROVAL
    assert "Disclosure" in task.script
    assert "Provides emergency surgery and ICU services" in task.script
    assert all(ref.startswith("claim:") for ref in task.evidence_refs)


def test_call_outcome_retry_and_manual_followup_with_bounded_retries():
    _, _, voice = _build_system()
    run = voice.create_monthly_run(manual_trigger=True)
    task_id = run.task_ids[0]

    for attempt in range(3):
        voice.approve_task(task_id)
        voice.execute_call(
            task_id=task_id,
            outcome=CallOutcome.FAILED,
            transcript="provider unavailable",
            agent_confidence=0.2,
        )
        task = voice.get_task(task_id)
        if attempt < 2:
            assert task.status == VoiceTaskStatus.PENDING_RETRY
        else:
            assert task.status == VoiceTaskStatus.PENDING_MANUAL_FOLLOWUP


def test_conflicting_proposal_reviewer_gate_and_auditability():
    store, _, voice = _build_system()
    run = voice.create_monthly_run(manual_trigger=True)
    task_id = run.task_ids[0]
    task = voice.approve_task(task_id)

    target_claim_id = task.claim_ids[0]
    original_status = store.verifications[target_claim_id].verification_status
    assert original_status in {VerificationStatus.SUSPICIOUS, VerificationStatus.CONFLICTING}

    call = voice.execute_call(
        task_id=task_id,
        outcome=CallOutcome.COMPLETED,
        transcript="No, we do not provide emergency surgery at this site",
        agent_confidence=0.92,
    )

    proposals = [
        proposal for proposal in store.voice_proposals.values() if target_claim_id == proposal.claim_id
    ]
    assert proposals
    proposal = proposals[0]

    # Reviewer gate: status must not mutate until explicit approval
    assert store.verifications[target_claim_id].verification_status == original_status

    decision = voice.apply_reviewer_decision(
        proposal_id=proposal.proposal_id,
        reviewer_id="reviewer_1",
        decision=ReviewerDecisionType.APPROVE,
        comment="Confirmed via monthly call",
    )

    assert decision.proposal_id == proposal.proposal_id
    assert store.verifications[target_claim_id].verification_status == VerificationStatus.CONFLICTING

    history = voice.facility_history(task.facility_canonical_id)
    assert history["calls"]
    assert any(item["call_id"] == call.call_id for item in history["calls"])
    assert history["decisions"]
    assert any(item["proposal_id"] == proposal.proposal_id for item in history["decisions"])
